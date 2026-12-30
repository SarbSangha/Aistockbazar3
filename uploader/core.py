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
WAITING, TAGGING, READY, NEEDS, SENDING, SENT, DRAFT, THERE, COPY, FAILED = (
    "Waiting", "Claude is reading", "Ready to upload", "Needs a category", "Uploading", "Live on the site",
    "Saved as draft", "Already on the site", "Copy in this folder", "Failed")
FORMATS = ("JPEG", "PNG", "WEBP", "MPO")  # what the site takes; MPO is how many phones save a JPEG
OTHER_PICTURES = {".heic", ".heif", ".avif", ".tif", ".tiff", ".bmp", ".gif", ".psd", ".dng", ".cr2", ".cr3", ".nef", ".arw", ".raf"}
MAX_PRICE = 10_000_000
PERSON = "Shows a recognisable person: publish it in the site's Library once you have a signed release"
GIVE_UP_AFTER = 10  # images in a row without details: something is wrong with the setup, not with the images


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


class Unreachable(ClaudeProblem):
    """No internet, or Claude is overloaded: worth waiting for."""

    def __init__(self, why: str = ""):
        super().__init__("Claude can't be reached" + (f": {why}" if why else ""))


class BadAnswer(Exception):
    """This one call gave nothing usable."""


class Answers(dict):
    """{position: details}. `paid_until` is set when the plan is used up and extra usage is being charged."""
    paid_until: float | None = None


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

    def forget(self, sha: str) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM details WHERE sha=?", (sha,))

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
    push.Site(site).call("GET", "/api/health", tries=3)  # wakes a sleeping free Render service first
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
    if not push.Site(site, session=session).call("GET", "/api/admin/session", tries=3).get("ok"):
        raise ApiError(403, "This account is a customer. Use an owner or contributor account")
    return session


# --- Claude Code ----------------------------------------------------------------------------

def find_claude() -> str:
    found = shutil.which("claude")
    if found and found.lower().endswith(".exe"):
        return found
    places = [Path.home() / ".local/bin/claude.exe",  # looked for by place too: PATH is old until the next sign-in to Windows
              Path(os.getenv("APPDATA", Path.home())) / "npm/node_modules/@anthropic-ai/claude-code/bin/claude.exe",
              Path(os.getenv("LOCALAPPDATA", Path.home())) / "Microsoft/WinGet/Links/claude.exe"]
    if found:  # npm's claude.cmd starts this program; calling it directly keeps the arguments intact
        places.insert(0, Path(found).parent / "node_modules/@anthropic-ai/claude-code/bin/claude.exe")
    for p in places:
        if p.is_file():
            return str(p)
    raise ClaudeProblem("Claude Code was not found. Install it, open it once and sign in")


NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
UPDATE = "Claude Code on this PC is too old or damaged. Open a terminal and run: claude update"


def _claude_env() -> dict:
    """Without API keys, so the work runs on the Claude Code sign-in and never bills a key by surprise."""
    keep = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_GIT_BASH_PATH"}
    return {k: v for k, v in os.environ.items() if k in keep or not k.upper().startswith(("ANTHROPIC_", "CLAUDE"))}


@dataclass
class Account:
    """How Claude Code stands on this PC, checked without using any of the plan."""
    ok: bool
    text: str
    installed: bool = True


def claude_account() -> Account:
    try:
        exe = find_claude()
    except ClaudeProblem:
        return Account(False, "Claude Code is not installed on this PC", installed=False)
    try:
        done = subprocess.run([exe, "auth", "status"], stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
                              env=_claude_env(), creationflags=NO_WINDOW)
        info = json.loads(done.stdout)
        signed_in = info["loggedIn"]
    except subprocess.TimeoutExpired:
        return Account(False, "Claude Code did not answer. Check again")
    except (OSError, ValueError, KeyError, TypeError):
        return Account(False, UPDATE)
    if not signed_in:
        return Account(False, "Claude Code is not signed in")
    if info.get("authMethod") != "claude.ai":
        return Account(False, "Claude Code is set to pay per use, not to a Claude plan. Sign in with your Claude plan")
    plan = str(info.get("subscriptionType") or "").title()
    return Account(True, " · ".join(x for x in ("Claude Code is signed in", info.get("email"), plan and f"{plan} plan") if x))


def sign_in_claude(stop: threading.Event) -> Account:
    """Claude Code's own sign-in, in its own window and the browser. This app never sees the password or the sign-in."""
    proc = subprocess.Popen([find_claude(), "auth", "login", "--claudeai"], env=_claude_env(),
                            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    while proc.poll() is None:
        if stop.wait(0.3):
            proc.kill()
            raise Stopped
    return claude_account()


def small_jpeg(path: Path, size: int = 1024) -> bytes:
    """Upright, on white, without EXIF or location."""
    with Image.open(path) as im:
        if im.format not in FORMATS:  # by content: the site would refuse it after Claude had read it
            raise ValueError(f"This is really a {im.format} file. Save it as JPEG, PNG or WebP")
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
        "people": {"type": "boolean"}, "location": {"type": "string"}, "event": {"type": "string"}, "issues": words(prompt.ISSUES),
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
                            env=_claude_env(), creationflags=NO_WINDOW)
    return read_answer(*_talk(proc, message.encode(), stop), len(pictures), slugs)


def _talk(proc: subprocess.Popen, message: bytes, stop: threading.Event, seconds: float = 300) -> tuple[str, str]:
    """Send the message and collect the output. Gives up early when Claude Code keeps retrying a dead connection."""
    out, err, retry = [], [], {}

    def write():
        try:
            proc.stdin.write(message)
            proc.stdin.close()
        except OSError:  # it ended before reading everything: its output says why
            pass

    def read():
        for line in proc.stdout:
            out.append(line)
            if b'"api_retry"' in line:
                try:
                    retry.update(json.loads(line))
                except ValueError:
                    pass
            elif b'"assistant"' in line or b'"stream_event"' in line:
                retry.clear()

    threads = [threading.Thread(target=t, daemon=True) for t in (write, read, lambda: err.append(proc.stderr.read()))]
    for t in threads:
        t.start()
    deadline = time.monotonic() + seconds
    while threads[1].is_alive():
        threads[1].join(0.2)
        late, retries = time.monotonic() > deadline, retry.get("attempt") or 0
        if not threads[1].is_alive() or not (stop.is_set() or late or retries >= 4):
            continue
        proc.kill()
        if stop.is_set():
            raise Stopped
        if retries:
            raise Unreachable("Claude is busy" if retry.get("error_status") else "check the internet connection")
        raise BadAnswer("Claude took too long")
    proc.wait()
    threads[2].join(5)
    return b"".join(out).decode("utf-8", "replace"), b"".join(err).decode("utf-8", "replace")


def read_answer(out: str, err: str, count: int, slugs: list[str]) -> dict[int, dict]:
    result, limit, paid, signed_out = None, None, None, False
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
            paid = info if info.get("isUsingOverage") else None
        elif event.get("error") == "authentication_failed":
            signed_out = True
    said = str((result or {}).get("result") or err or "").strip()
    if result is None or result.get("is_error"):
        status = (result or {}).get("api_error_status") or 0
        if limit or status == 429 or "limit" in said.lower() and ("reset" in said.lower() or "reached" in said.lower()):
            raise LimitReached((limit or {}).get("resetsAt"))
        if signed_out or status == 401 or "/login" in said or "authenticate" in said.lower():
            raise ClaudeProblem("Claude Code is signed out. Press Sign in to Claude, then Start again")
        if result is None and "unknown option" in said:
            raise ClaudeProblem(UPDATE)
        if status >= 500 or "connection error" in said.lower() or "unable to connect" in said.lower():
            raise Unreachable(said[:120])
        if status in (403, 404):
            raise ClaudeProblem(f"Claude refused this model or account. Choose another Claude model. ({said[:160]})")
        raise BadAnswer(said[:200] or "Claude Code gave no answer")
    answers = (result.get("structured_output") or {}).get("images")
    if not isinstance(answers, list):
        raise BadAnswer("Claude gave no usable answer")
    found = Answers()
    if paid:
        found.paid_until = paid.get("resetsAt") or time.time() + 1800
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
            "location": " ".join(str(a.get("location") or "").split())[:120], "event": " ".join(str(a.get("event") or "").split())[:120],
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
        self.failure: Exception | None = None
        self.hold: float | None = None  # do not ask Claude again before this time
        self.misses = 0
        self.skipped = 0  # pictures of a type the site does not take

    def _set(self, item: Item, state: str, note: str = "") -> None:
        item.state, item.note = state, note
        self.changed(item)

    def scan(self, folder: Path, found) -> list[Item]:
        """Every image under `folder`, marked when the site already has it."""
        files = [p for p in folder.rglob("*") if not p.name.startswith("._")]  # "._" files are Mac leftovers
        paths = sorted(p for p in files if p.suffix.lower() in push.EXTS and p.is_file())
        self.skipped = sum(p.suffix.lower() in OTHER_PICTURES for p in files)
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
                        item.state, item.note = COPY, f"Same picture as {seen[item.sha]}"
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
        self.failure, self.misses = None, 0
        try:
            self._run(items)
        except Stopped:
            if not self.failure:  # otherwise an upload problem stopped it: say which
                raise
        if self.failure:
            raise self.failure

    def _run(self, items: list[Item]) -> None:
        with ThreadPoolExecutor(UPLOADS) as pool:
            if self.opts.upload:
                for i in items:
                    if i.state == READY or (i.state == FAILED and i.details and i.sha):
                        pool.submit(self._send, i)
            todo = [i for i in items if i.sha and not i.details and i.state in (WAITING, FAILED)]
            try:
                for at in range(0, len(todo), PER_CALL):
                    for item in self._describe(todo[at:at + PER_CALL]):
                        if self.opts.upload and item.state == READY:
                            pool.submit(self._send, item)
            finally:
                for i in todo:
                    if i.state == TAGGING:
                        self._set(i, WAITING)

    def _describe(self, batch: list[Item]) -> list[Item]:
        pictures, ok = [], []
        for item in batch:
            try:
                pictures.append(small_jpeg(item.path))
                ok.append(item)
                self._set(item, TAGGING)
            except ValueError as e:
                self._set(item, FAILED, str(e))
            except (OSError, SyntaxError, Image.DecompressionBombError):
                self._set(item, FAILED, "The file is not a readable image")
        if not ok:
            return []
        problem = "Claude gave no details for this image"
        try:
            answers = self._ask(pictures)
        except BadAnswer as e:
            answers, problem = {}, str(e)
        for n in sorted(range(1, len(ok) + 1), key=lambda n: n not in answers):  # keep what came back before asking again
            item = ok[n - 1]
            if n not in answers and len(ok) > 1:  # one odd picture must not spoil the other four
                try:
                    alone = self._ask([pictures[n - 1]])
                    if 1 in alone:
                        answers[n] = alone[1]
                except BadAnswer as e:
                    problem = str(e)
            if n in answers:
                self.misses = 0
                item.details = answers[n]
                self.memory.keep(item.sha, item.details)
                self._set(item, READY if self.category(item) else NEEDS, ". ".join(item.details["issues"]))
            else:
                self._set(item, FAILED, problem)
                self.misses += 1
                if self.misses >= GIVE_UP_AFTER:
                    raise ClaudeProblem(f"Stopped, because Claude could not describe {self.misses} images in a row: {problem}")
        return ok

    def _ask(self, pictures: list[bytes]) -> dict[int, dict]:
        offline = 0
        while True:
            if self.stop.is_set() or self.failure:
                raise Stopped
            if self.hold:
                self._wait(self.hold, "Your Claude plan's limit is reached")
                self.hold = None
            try:
                answers = self.ask(pictures, self.categories, self.opts, self.stop)
                self.hold = getattr(answers, "paid_until", None)  # extra usage costs money: wait for the plan instead
                return answers
            except LimitReached as e:
                now = time.time()
                self.hold = (e.resets_at if e.resets_at and e.resets_at > now else now + 1800) + 60
            except Unreachable as e:
                offline += 1
                self._wait(time.time() + min(60 * offline, 600), str(e))

    def _wait(self, until: float, why: str) -> None:
        """Wait and carry on by itself, unless Stop is pressed or the uploads fail meanwhile."""
        if until <= time.time():
            return
        self.say(f"{why}. Trying again by itself at {time.strftime('%H:%M on %d %b', time.localtime(until))}")
        while (left := until - time.time()) > 0:
            if self.stop.wait(min(left, 2)) or self.failure:
                raise Stopped
        self.say("Carrying on")

    def _send(self, item: Item) -> None:
        if self.stop.is_set() or self.failure:
            return
        if not self.category(item):
            return self._set(item, NEEDS)
        d, status = item.details, "published"
        if d["issues"] and not d.get("edited") or not self.opts.publish:
            status = "draft"
        self._set(item, SENDING)
        try:
            made = self.site.upload(item.path, {
                "title": d["title"], "description": d["description"], "category": self.category(item),
                "tags": ",".join(clean_tags(self.opts.tags + d["tags"])[:50]), "moods": ",".join(d["moods"]),
                "kind": d["kind"], "price_inr": str(self.opts.price), "model_released": "false", "status": status,
                # The site saves a recognisable person as a draft: it has no signed release for them yet.
                "people": "true" if d.get("people") else "false", "to_check": "" if d.get("edited") else "|".join(d["issues"]),
                "location": d.get("location", ""), "event": d.get("event", "")})
            item.code = made["code"]
            live = made.get("status", status) == "published"
            why = [*d["issues"], *([PERSON] if d.get("people") and not live else [])]
            self._set(item, SENT if live else DRAFT, ". ".join(why))
        except ApiError as e:
            if e.status == 409:
                self._set(item, THERE)
                return
            self._set(item, FAILED, str(e))
            if e.status in (0, 401, 403):  # signed out or offline: the rest would fail the same way
                self.failure = e
        except Exception as e:  # noqa: BLE001 - a file moved mid-run must not end the batch silently
            self._set(item, FAILED, f"Could not upload: {e}")


def only_one() -> bool:
    """False when the app is already open: two would read the same images twice."""
    if sys.platform != "win32":
        return True
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW(None, False, "AIStockBazarUploader")  # held until the app ends
    return ctypes.get_last_error() != 183  # already exists


def keep_awake(on: bool) -> None:
    """Stop Windows from sleeping during a run (the screen may still turn off)."""
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)
