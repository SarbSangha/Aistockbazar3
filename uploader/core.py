"""The PC uploader's work, without its window: read a folder, let Claude Code describe the images, send them.

Claude Code runs on this PC with the sign-in it already has. It gets small copies of the pictures in the
message itself and no tools, so it cannot open, change or run anything. The site is reached only through its
admin API, which makes the thumbnails, watermarks and search data; the app never touches the database.
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


push = _load("push_images", ROOT / "tools" / "push_images.py")
prompt = _load("ai_prompt", ROOT / "backend" / "app" / "ai_prompt.py")
ApiError = push.ApiError

APP_DIR = Path(os.getenv("AISTOCK_UPLOADER_DIR") or Path(os.getenv("LOCALAPPDATA", Path.home())) / "AIStockBazar Uploader")
KINDS, MOODS = ("photo", "vector", "illustration"), ("warm", "calm", "bright")
PER_CALL = 5  # images described in one Claude Code call
UPLOADS = 2  # the free Render plan copes with 2 at once
Image.MAX_IMAGE_PIXELS = 150_000_000  # as on the site

# What a row can be.
WAITING, TAGGING, READY, NEEDS, SENDING, SENT, DRAFT, THERE, FAILED = (
    "Waiting", "Claude is reading", "Ready to upload", "Needs a category", "Uploading", "Live on the site",
    "Saved as draft", "Already on the site", "Failed")


@dataclass
class Item:
    path: Path
    sha: str = ""
    state: str = WAITING
    note: str = ""
    code: str = ""
    details: dict | None = None  # title, description, category, tags, moods, kind, people, issues


@dataclass
class Options:
    note: str = ""
    category: str = ""  # slug; empty lets Claude choose
    price: int = 999
    publish: bool = True  # doubtful images are drafts either way
    model: str = "opus"
    upload: bool = True  # send each image as soon as it is described
    tags: list[str] = field(default_factory=list)


class Stopped(Exception):
    pass


class ClaudeProblem(Exception):
    """Claude Code can't work at all: missing, signed out."""


class LimitReached(ClaudeProblem):
    def __init__(self, resets_at: float | None):
        super().__init__("Your Claude plan's limit is reached")
        self.resets_at = resets_at


class BadAnswer(Exception):
    """This one call gave nothing usable."""


# --- things kept on this PC -----------------------------------------------------------------

class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    """Windows' own encryption, tied to this Windows user: the file is useless on another PC or account."""
    source = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    call = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(out)):
        raise OSError("Windows could not encrypt or decrypt the sign-in")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(out.data, ctypes.c_void_p))


def save_sign_in(site: str, session: str) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    (APP_DIR / "sign-in.bin").write_bytes(_dpapi(json.dumps({"site": site, "session": session}).encode(), True))


def saved_sign_in() -> dict | None:
    try:
        return json.loads(_dpapi((APP_DIR / "sign-in.bin").read_bytes(), False))
    except (OSError, ValueError):
        return None


def forget_sign_in() -> None:
    (APP_DIR / "sign-in.bin").unlink(missing_ok=True)


class Memory:
    """What Claude already said about each file, so stopping, a restart or a limit never costs a second reading."""

    def __init__(self, path: Path | None = None):
        path = path or APP_DIR / "details.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS details (sha TEXT PRIMARY KEY, json TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, stamp TEXT NOT NULL, sha TEXT NOT NULL)")

    def details(self, sha: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT json FROM details WHERE sha=?", (sha,)).fetchone()
        return json.loads(row[0]) if row else None

    def keep(self, sha: str, details: dict) -> None:
        with self.lock, self.db:
            self.db.execute("REPLACE INTO details VALUES (?,?)", (sha, json.dumps(details)))

    def fingerprint(self, path: Path) -> str:
        st = path.stat()
        stamp = f"{st.st_size}:{st.st_mtime_ns}"
        with self.lock:
            row = self.db.execute("SELECT sha FROM files WHERE path=? AND stamp=?", (str(path), stamp)).fetchone()
        if row:
            return row[0]
        sha = push.sha256_file(path)
        with self.lock, self.db:
            self.db.execute("REPLACE INTO files VALUES (?,?,?)", (str(path), stamp, sha))
        return sha


# --- the site -------------------------------------------------------------------------------

def clean_site(url: str) -> str:
    url = url.strip().rstrip("/")
    if "://" not in url:
        url = "https://" + url
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" and parts.hostname not in ("localhost", "127.0.0.1"):
        raise ApiError(0, "Use the https:// address, so your password is sent encrypted")
    return f"{parts.scheme}://{parts.netloc}"


def sign_in(site: str, email: str, password: str) -> str:
    """Sign in as a team member. Returns the session; the password is not kept anywhere."""
    push.Site(site).call("GET", "/api/health")  # wakes a sleeping free Render service first
    req = urllib.request.Request(site + "/api/auth/login", method="POST",
                                 data=json.dumps({"email": email, "password": password}).encode(),
                                 headers={"Content-Type": "application/json", "X-Requested-With": "aisb",
                                          "User-Agent": "aistockbazar-uploader"})
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            cookies = res.headers.get_all("Set-Cookie") or []
    except urllib.error.HTTPError as e:
        raise ApiError(e.code, push._detail(e)) from None
    except OSError as e:
        raise ApiError(0, f"Could not reach {site}: {getattr(e, 'reason', e)}") from None
    session = next((c.split(";")[0].partition("=")[2] for c in cookies if c.startswith("aisb_session=")), "")
    if not session:
        raise ApiError(0, "The site did not sign you in")
    if not push.Site(site, session=session).call("GET", "/api/admin/session").get("ok"):
        raise ApiError(403, "This account is a customer. Use an owner or contributor account")
    return session


# --- Claude Code ----------------------------------------------------------------------------

def find_claude() -> str:
    found = shutil.which("claude")
    if found and found.lower().endswith(".exe"):
        return found
    places = [Path.home() / ".local/bin/claude.exe"]
    if found:  # npm's claude.cmd starts this program; calling it directly keeps the arguments intact
        places.insert(0, Path(found).parent / "node_modules/@anthropic-ai/claude-code/bin/claude.exe")
    for p in places:
        if p.is_file():
            return str(p)
    raise ClaudeProblem("Claude Code was not found. Install it, open it once and sign in")


def _claude_env() -> dict:
    """Without API keys, so the work runs on the Claude Code sign-in and never bills a key by surprise."""
    keep = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_GIT_BASH_PATH"}
    return {k: v for k, v in os.environ.items() if k in keep or not k.upper().startswith(("ANTHROPIC_", "CLAUDE"))}


def small_jpeg(path: Path, size: int = 1024) -> bytes:
    """Upright, on white, without EXIF or location."""
    with Image.open(path) as im:
        im.draft("RGB", (size * 2, size * 2))
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            white = Image.new("RGBA", im.size, (255, 255, 255, 255))
            white.alpha_composite(im)
            im = white
        im = im.convert("RGB")
        im.thumbnail((size, size))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        return buf.getvalue()


def _schema(slugs: list[str]) -> dict:
    def words(allowed):
        return {"type": "array", "items": {"type": "string", "enum": list(allowed)}}

    one = {
        "number": {"type": "integer"}, "title": {"type": "string"}, "description": {"type": "string"},
        "category": {"type": ["string", "null"], "enum": [*slugs, None]},
        "tags": {"type": "array", "items": {"type": "string"}},
        "moods": words(MOODS), "kind": {"type": "string", "enum": list(KINDS)},
        "people": {"type": "boolean"}, "issues": words(prompt.ISSUES),
    }
    image = {"type": "object", "properties": one, "required": list(one), "additionalProperties": False}
    return {"type": "object", "properties": {"images": {"type": "array", "items": image}},
            "required": ["images"], "additionalProperties": False}


def clean_tags(tags: list[str]) -> list[str]:
    seen = {}
    for t in ",".join(tags).split(","):
        t = " ".join(t.lower().split())[:60]
        if t:
            seen[t] = None
    return list(seen)


def ask_claude(pictures: list[bytes], categories: list[dict], opts: Options, stop: threading.Event) -> dict[int, dict]:
    """Describe a few pictures in one call. Returns {position: details}; a position may be missing."""
    content = []
    for n, data in enumerate(pictures, 1):
        content += [{"type": "text", "text": f"Image {n}:"},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                 "data": base64.b64encode(data).decode()}}]
    text = ["Write the details for each image above, on its own, with its number.", "", "Categories (slug: name):"]
    text += [f"{c['slug']}: {c['name']}" for c in categories]
    if opts.note.strip():
        text += ["", "The uploader's note about this batch (it may not fit every picture):", opts.note.strip()[:500]]
    content.append({"type": "text", "text": "\n".join(text)})
    message = json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"
    slugs = [c["slug"] for c in categories]
    empty = APP_DIR / "empty"  # an empty folder to run in: no project files or settings around
    empty.mkdir(parents=True, exist_ok=True)
    args = [find_claude(), "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--tools", "", "--safe-mode", "--strict-mcp-config", "--no-session-persistence", "--effort", "low",
            "--model", opts.model, "--system-prompt", prompt.INSTRUCTIONS, "--json-schema", json.dumps(_schema(slugs))]
    proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=empty,
                            env=_claude_env(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    box = {}
    reader = threading.Thread(target=lambda: box.update(out=proc.communicate(message.encode())), daemon=True)
    reader.start()
    deadline = time.monotonic() + 300
    while reader.is_alive():
        reader.join(0.2)
        if reader.is_alive() and (stop.is_set() or time.monotonic() > deadline):
            proc.kill()
            reader.join()
            if stop.is_set():
                raise Stopped
            raise BadAnswer("Claude took too long")
    out, err = (b.decode("utf-8", "replace") for b in box.get("out", (b"", b"")))
    return read_answer(out, err, len(pictures), slugs)


def read_answer(out: str, err: str, count: int, slugs: list[str]) -> dict[int, dict]:
    result, limit, signed_out = None, None, False
    for line in out.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "result":
            result = event
        elif event.get("type") == "rate_limit_event":
            info = event.get("rate_limit_info") or {}
            limit = info if info.get("status") == "rejected" else None
        elif event.get("error") == "authentication_failed":
            signed_out = True
    said = str((result or {}).get("result") or err or "").strip()
    if result is None or result.get("is_error"):
        if limit or "limit" in said.lower() and ("reset" in said.lower() or "reached" in said.lower()):
            raise LimitReached((limit or {}).get("resetsAt"))
        if signed_out or "/login" in said or "authenticate" in said.lower():
            raise ClaudeProblem("Claude Code is signed out. Open a terminal, run claude, sign in, then press Start again")
        raise BadAnswer(said[:200] or "Claude Code gave no answer")
    answers = (result.get("structured_output") or {}).get("images")
    if not isinstance(answers, list):
        raise BadAnswer("Claude gave no usable answer")
    found = {}
    for a in answers:
        n, title = a.get("number"), " ".join(str(a.get("title") or "").split())[:200].rstrip()
        if not isinstance(n, int) or not 1 <= n <= count or n in found or len(title) < 3:
            continue
        found[n] = {
            "title": title, "description": " ".join(str(a.get("description") or "").split()),
            "category": a.get("category") if a.get("category") in slugs else "",
            "tags": clean_tags([str(t) for t in a.get("tags") or []])[:prompt.MAX_TAGS],
            "moods": [m for m in MOODS if m in (a.get("moods") or [])],
            "kind": a.get("kind") if a.get("kind") in KINDS else "photo", "people": bool(a.get("people")),
            "issues": [prompt.ISSUES[i] for i in dict.fromkeys(a.get("issues") or []) if i in prompt.ISSUES],
        }
    return found


# --- the run --------------------------------------------------------------------------------

class Runner:
    """One pass over a list of images. Calls `changed(item)` and `say(text)` from worker threads."""

    def __init__(self, site, categories, memory: Memory, opts: Options, changed, say, stop: threading.Event,
                 ask=ask_claude):
        self.site, self.categories, self.memory, self.opts = site, categories, memory, opts
        self.changed, self.say, self.stop, self.ask = changed, say, stop, ask

    def _set(self, item: Item, state: str, note: str = "") -> None:
        item.state, item.note = state, note
        self.changed(item)

    def scan(self, folder: Path, found) -> list[Item]:
        """Every image under `folder`, marked when the site already has it."""
        paths = sorted(p for p in folder.rglob("*") if p.suffix.lower() in push.EXTS and p.is_file())
        limit = self.site.call("GET", "/api/admin/session").get("max_upload_mb", 60)
        items, seen = [], {}
        for n, p in enumerate(paths, 1):
            if self.stop.is_set():
                raise Stopped
            if n % 20 == 1:
                self.say(f"Looking at file {n} of {len(paths)}")
            item = Item(p)
            try:
                if p.stat().st_size > limit * 1024 * 1024:
                    item.state, item.note = FAILED, f"Larger than {limit} MB"
                else:
                    item.sha = self.memory.fingerprint(p)
                    if item.sha in seen:
                        item.state, item.note = FAILED, f"Same picture as {seen[item.sha]}"
                    seen.setdefault(item.sha, p.name)
            except OSError as e:
                item.state, item.note = FAILED, f"Could not be read: {e.strerror}"
            items.append(item)
        fresh = [i for i in items if i.state == WAITING]
        for at in range(0, len(fresh), push.CHECK_BATCH):
            part = fresh[at:at + push.CHECK_BATCH]
            known = self.site.json("POST", "/api/admin/known", {"sha256": [i.sha for i in part]})["known"]
            for i in part:
                if i.sha in known:
                    i.state, i.code = THERE, known[i.sha]
                elif details := self.memory.details(i.sha):
                    i.details = details
                    i.state = READY if self.category(i) else NEEDS
        found(items)
        return items

    def category(self, item: Item) -> str:
        chosen = (item.details or {}).get("category") or ""
        if (item.details or {}).get("edited"):
            return chosen
        return self.opts.category or chosen

    def run(self, items: list[Item]) -> None:
        """Describe what needs describing; upload when asked to. Stops cleanly at any point."""
        self.failure: Exception | None = None
        with ThreadPoolExecutor(UPLOADS) as pool:
            if self.opts.upload:
                for i in items:
                    if i.state == READY or (i.state == FAILED and i.details and i.sha):
                        pool.submit(self._send, i)
            todo = [i for i in items if i.sha and not i.details and i.state in (WAITING, FAILED)
                    and not i.note.startswith("Same picture")]
            try:
                for at in range(0, len(todo), PER_CALL):
                    for item in self._describe(todo[at:at + PER_CALL]):
                        if self.opts.upload and item.state == READY:
                            pool.submit(self._send, item)
            finally:
                for i in todo:
                    if i.state == TAGGING:
                        self._set(i, WAITING)
        if self.failure:
            raise self.failure

    def _describe(self, batch: list[Item]) -> list[Item]:
        pictures, ok = [], []
        for item in batch:
            try:
                pictures.append(small_jpeg(item.path))
                ok.append(item)
                self._set(item, TAGGING)
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                self._set(item, FAILED, "The file is not a readable image")
        if not ok:
            return []
        problem = "Claude gave no details for this image"
        try:
            answers = self._ask(pictures)
        except BadAnswer as e:
            answers, problem = {}, str(e)
        for n, item in enumerate(ok, 1):
            if n not in answers and len(ok) > 1:  # one odd picture must not spoil the other four
                try:
                    alone = self._ask([pictures[n - 1]])
                    if 1 in alone:
                        answers[n] = alone[1]
                except BadAnswer as e:
                    problem = str(e)
            if n in answers:
                item.details = answers[n]
                self.memory.keep(item.sha, item.details)
                self._set(item, READY if self.category(item) else NEEDS, ". ".join(item.details["issues"]))
            else:
                self._set(item, FAILED, problem)
        return ok

    def _ask(self, pictures: list[bytes]) -> dict[int, dict]:
        while True:
            if self.stop.is_set() or self.failure:
                raise Stopped
            try:
                return self.ask(pictures, self.categories, self.opts, self.stop)
            except LimitReached as e:
                # Wait for the plan's limit to reset and carry on by itself.
                until = e.resets_at if e.resets_at and e.resets_at > time.time() else time.time() + 1800
                self.say(f"Your Claude plan's limit is reached. Carrying on by itself at {time.strftime('%H:%M on %d %b', time.localtime(until + 60))}")
                if self.stop.wait(until + 60 - time.time()):
                    raise Stopped from None
                self.say("Carrying on")

    def _send(self, item: Item) -> None:
        if self.stop.is_set() or self.failure:
            return
        d, status = item.details, "published"
        if d["issues"] and not d.get("edited") or not self.opts.publish:
            status = "draft"
        self._set(item, SENDING)
        try:
            made = self.site.upload(item.path, {
                "title": d["title"], "description": d["description"], "category": self.category(item),
                "tags": ",".join(clean_tags(self.opts.tags + d["tags"])[:50]), "moods": ",".join(d["moods"]),
                "kind": d["kind"], "price_inr": str(self.opts.price), "model_released": "false", "status": status})
            item.code = made["code"]
            self._set(item, SENT if status == "published" else DRAFT, ". ".join(d["issues"]))
        except ApiError as e:
            if e.status == 409:
                self._set(item, THERE)
                return
            self._set(item, FAILED, str(e))
            if e.status in (0, 401, 403):  # signed out or offline: the rest would fail the same way
                self.failure = e
        except Exception as e:  # noqa: BLE001 - a file moved mid-run must not end the batch silently
            self._set(item, FAILED, f"Could not upload: {e}")


def keep_awake(on: bool) -> None:
    """Stop Windows from sleeping during a run (the screen may still turn off)."""
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)
