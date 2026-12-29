"""Send a folder of images to a running AIStockBazar site (the live one on Render, or localhost).

Needs only Python 3.9+; nothing to install. Run it from any computer:

  python tools/push_images.py PHOTOS_DIR --site https://aistockbazar3.onrender.com --category travel
  python tools/push_images.py PHOTOS_DIR --site ... --category-from-folder --create-categories
  python tools/push_images.py PHOTOS_DIR --site ... --csv photos.csv

It asks for the admin token (or reads AISTOCK_ADMIN_TOKEN), checks which files the site already
has and sends only the new ones, so a stopped push can simply be run again. Every result is
written to push-results-<time>.csv next to where you run it.

CSV columns (only `file` is required; the rest fall back to the command-line options):
  file,title,category,tags,description,kind,price_inr,model_released,moods
`file` is relative to PHOTOS_DIR. `tags` and `moods` (warm, calm, bright) are comma-separated inside quotes.
"""
from __future__ import annotations

import argparse
import csv
import getpass
import hashlib
import json
import mimetypes
import os
import re
import sys
import threading
import time
import uuid
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

EXTS = {".jpg", ".jpeg", ".png", ".webp"}
TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
CHECK_BATCH = 500
RETRY_STATUS = {429, 500, 502, 503, 504}  # 502/503 also while a sleeping free Render service wakes up


class ApiError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


class Site:
    def __init__(self, base: str, token: str = "", timeout: int = 300, session: str = ""):
        """Signs in with the admin token, or with a staff member's session (the PC app, uploader/)."""
        self.base = base.rstrip("/")
        self.auth = ({"Cookie": f"aisb_session={session}", "X-Requested-With": "aisb"} if session
                     else {"X-Admin-Token": token})
        self.timeout = timeout

    def call(self, method: str, path: str, body: bytes | None = None, content_type: str | None = None, tries: int = 6):
        headers = {**self.auth, "Accept": "application/json", "User-Agent": "aistockbazar-push"}
        if content_type:
            headers["Content-Type"] = content_type
        delay = 5
        for attempt in range(1, tries + 1):
            req = urllib.request.Request(self.base + path, data=body, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as res:
                    raw = res.read()
                    return json.loads(raw) if raw else None
            except urllib.error.HTTPError as e:
                detail = _detail(e)
                if e.code in RETRY_STATUS and attempt < tries:
                    time.sleep(delay)
                    delay = min(delay * 2, 60)
                    continue
                raise ApiError(e.code, detail) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if attempt < tries:
                    time.sleep(delay)
                    delay = min(delay * 2, 60)
                    continue
                raise ApiError(0, f"Could not reach {self.base}: {getattr(e, 'reason', e)}") from None

    def json(self, method: str, path: str, payload):
        return self.call(method, path, json.dumps(payload).encode(), "application/json")

    def upload(self, path: Path, fields: dict):
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in fields.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        ctype = TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        safe_name = path.name.replace('"', "")
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n".encode()
        )
        parts.append(path.read_bytes())
        parts.append(f"\r\n--{boundary}--\r\n".encode())
        return self.call("POST", "/api/images", b"".join(parts), f"multipart/form-data; boundary={boundary}")


def _detail(e: urllib.error.HTTPError) -> str:
    try:
        body = json.loads(e.read() or b"{}")
        d = body.get("detail")
        if isinstance(d, list):
            return "; ".join(x.get("msg", str(x)) for x in d)
        return str(d or e.reason)
    except Exception:
        return str(e.reason)


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def title_from_filename(name: str) -> str:
    stem = Path(name).stem.replace("_", " ").replace("-", " ")
    title = " ".join(stem.split()).strip()
    title = title[:1].upper() + title[1:]
    return title if len(title) >= 3 else f"Image {title}".strip()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def truthy(v) -> bool:
    return str(v or "").strip().lower() in ("1", "true", "yes", "y")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Send a folder of images to an AIStockBazar site.")
    ap.add_argument("folder", help="Folder of JPEG, PNG or WebP images (sub-folders included)")
    ap.add_argument("--site", required=True, help="e.g. https://aistockbazar3.onrender.com or http://localhost:8020")
    ap.add_argument("--token", help="Admin token. Safer: leave it out and type it when asked, or set AISTOCK_ADMIN_TOKEN")
    ap.add_argument("--csv", help="CSV with a row per file (see the top of this file)")
    ap.add_argument("--category", help="Category slug or name for every file")
    ap.add_argument("--category-from-folder", action="store_true", help="Use each file's folder name as its category")
    ap.add_argument("--create-categories", action="store_true", help="Create categories the site does not have yet")
    ap.add_argument("--tags", default="", help="Comma-separated tags added to every file")
    ap.add_argument("--moods", default="", help="Comma-separated moods: warm, calm, bright")
    ap.add_argument("--kind", default="photo", choices=["photo", "illustration", "vector"])
    ap.add_argument("--price", type=int, default=999, help="Price in rupees (default 999)")
    ap.add_argument("--model-released", action="store_true")
    ap.add_argument("--draft", action="store_true", help="Upload as drafts, to publish later from /admin")
    ap.add_argument("--workers", type=int, default=2, help="Uploads at once (default 2; the free Render plan copes with 2)")
    ap.add_argument("--dry-run", action="store_true", help="Only report what would be sent")
    args = ap.parse_args(argv)

    root = Path(args.folder).resolve()
    if not root.is_dir():
        print(f"{root} is not a folder", file=sys.stderr)
        return 2
    token = args.token or os.getenv("AISTOCK_ADMIN_TOKEN") or getpass.getpass("Admin token: ")
    site = Site(args.site, token.strip())

    # 1. Check the token (this also wakes a sleeping free Render service).
    print(f"Connecting to {site.base} ...")
    try:
        session = site.call("GET", "/api/admin/session", tries=10)
    except ApiError as e:
        print("The admin token was not accepted." if e.status == 401 else f"Could not connect: {e.detail}", file=sys.stderr)
        return 1
    max_bytes = session.get("max_upload_mb", 60) * 1024 * 1024

    # 2. Which files, with which details.
    rows: dict[Path, dict] = {}
    if args.csv:
        with open(args.csv, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if row.get("file"):
                    rows[(root / row["file"]).resolve()] = row
        files = [p for p in rows if p.is_file()]
        if len(files) < len(rows):
            print(f"Warning: {len(rows) - len(files)} files listed in the CSV were not found")
    else:
        files = sorted(p for p in root.rglob("*") if p.suffix.lower() in EXTS and p.is_file())
    if not files:
        print("No JPEG, PNG or WebP files found.")
        return 0

    categories = {c["slug"]: c for c in site.call("GET", "/api/categories")}
    by_name = {c["name"].lower(): c["slug"] for c in categories.values()}
    cat_lock = threading.Lock()

    def category_for(path: Path, row: dict) -> str | None:
        raw = row.get("category") or (path.parent.name if args.category_from_folder and path.parent != root else None) or args.category
        if not raw:
            return None
        raw = raw.strip()
        slug = slugify(raw)
        with cat_lock:
            if slug in categories:
                return slug
            if raw.lower() in by_name:
                return by_name[raw.lower()]
            if not args.create_categories or args.dry_run:
                return None
            try:
                cat = site.json("POST", "/api/categories", {"name": raw.replace("-", " ").replace("_", " ").title()})
            except ApiError as e:
                print(f"Could not create category {raw}: {e.detail}")
                return None
            categories[cat["slug"]] = cat
            by_name[cat["name"].lower()] = cat["slug"]
            print(f"Created category {cat['name']}")
            return cat["slug"]

    # 3. Skip what the site already has.
    print(f"Checking {len(files)} files ...")
    hashes = {}
    for p in files:
        hashes[p] = sha256_file(p)
    known: dict[str, str] = {}
    unique = list(dict.fromkeys(hashes.values()))
    for i in range(0, len(unique), CHECK_BATCH):
        known.update(site.json("POST", "/api/admin/known", {"sha256": unique[i:i + CHECK_BATCH]})["known"])

    results = []  # file, result, code, detail
    todo, seen = [], set()
    for p in files:
        h = hashes[p]
        rel = p.relative_to(root).as_posix() if p.is_relative_to(root) else str(p)
        if h in known:
            results.append((rel, "already there", known[h], ""))
        elif h in seen:
            results.append((rel, "skipped", "", "Same file as another one in this folder"))
        elif p.stat().st_size > max_bytes:
            results.append((rel, "failed", "", f"Larger than {max_bytes // (1024 * 1024)} MB"))
        else:
            seen.add(h)
            todo.append(p)
    print(f"{len(files)} files: {len(files) - len(todo)} already on the site or skipped, {len(todo)} to send")
    if args.dry_run or not todo:
        return _finish(results, 0)

    # 4. Send.
    lock = threading.Lock()
    counts = {"sent": 0, "failed": 0}
    started = time.monotonic()

    def send(p: Path):
        rel = p.relative_to(root).as_posix() if p.is_relative_to(root) else str(p)
        row = rows.get(p, {})
        cat = category_for(p, row)
        if not cat:
            return rel, "failed", "", "No category (use --category, --category-from-folder or the CSV; add --create-categories for new ones)"
        fields = {
            "title": (row.get("title") or title_from_filename(p.name)).strip()[:200],
            "category": cat,
            "description": row.get("description") or "",
            "tags": ",".join(t for t in [row.get("tags") or "", args.tags] if t),
            "kind": row.get("kind") or args.kind,
            "price_inr": str(int(row.get("price_inr") or args.price)),
            "model_released": "true" if (truthy(row.get("model_released")) or args.model_released) else "false",
            "moods": row.get("moods") or args.moods,
            "status": "draft" if args.draft else "published",
        }
        try:
            img = site.upload(p, fields)
            return rel, "sent", img["code"], ""
        except ApiError as e:
            if e.status == 409:
                return rel, "already there", "", e.detail
            return rel, "failed", "", f"{e.status or ''} {e.detail}".strip()

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(send, p) for p in todo]
        try:
            for fut in as_completed(futures):
                rel, result, code, detail = fut.result()
                with lock:
                    results.append((rel, result, code, detail))
                    counts["sent" if result in ("sent", "already there") else "failed"] += 1
                    done = counts["sent"] + counts["failed"]
                    rate = done / max(time.monotonic() - started, 0.001) * 60
                    left = (len(todo) - done) / max(rate, 0.001)
                    mark = f"{code}" if result == "sent" else result.upper() + (f": {detail}" if detail else "")
                    print(f"[{done}/{len(todo)}] {rel}  {mark}   ({rate:.0f}/min, ~{left:.0f} min left)", flush=True)
        except KeyboardInterrupt:
            print("\nStopping after the uploads in progress. Run the same command again to carry on.")
            for f in futures:
                f.cancel()
            pool.shutdown(wait=True, cancel_futures=True)
            return _finish(results, 130)
    return _finish(results, 1 if counts["failed"] else 0)


def _finish(results, code: int) -> int:
    out = Path(f"push-results-{time.strftime('%Y%m%d-%H%M%S')}.csv").resolve()
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["file", "result", "code", "detail"])
        w.writerows(sorted(results))
    tally = {}
    for r in results:
        tally[r[1]] = tally.get(r[1], 0) + 1
    print(", ".join(f"{n} {k}" for k, n in sorted(tally.items())) or "Nothing to do")
    print(f"Details: {out}")
    return code


if __name__ == "__main__":
    sys.exit(main())
