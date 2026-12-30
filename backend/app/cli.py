"""Command-line tools for running the catalogue at scale.

  python -m app.cli import PHOTOS_DIR --category festivals
  python -m app.cli import PHOTOS_DIR --csv photos.csv --create-categories
  python -m app.cli import PHOTOS_DIR --category-from-folder --workers 8
  python -m app.cli reprocess            # rebuild every rendition (e.g. new watermark)
  python -m app.cli palettes             # colour histograms for images that have none
  python -m app.cli clean-originals      # take GPS and camera data out of files uploaded before this was automatic
  python -m app.cli stats
  python -m app.cli set-password EMAIL   # when someone is locked out; asks for the new password

The importer resizes on every CPU core, skips files already in the catalogue (by content
hash, so a stopped import can simply be run again) and commits in batches.

CSV columns (only `file` is required; others fall back to the command-line options):
  file,title,category,tags,description,kind,price_inr,model_released,moods
`file` is relative to PHOTOS_DIR. `tags` and `moods` (warm, calm, bright) are comma-separated inside quotes.
"""
import argparse
import csv
import getpass
import logging
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from sqlalchemy import func, select

from . import file_info, imaging, services
from .auth import end_all_sessions, hash_password, password_problem
from .db import migrate, session_scope
from .models import AuditEvent, Category, Image, User
from .routers.images import title_from_filename
from .routers.catalog import slugify

log = logging.getLogger("cli")
EXTS = {".jpg", ".jpeg", ".png", ".webp"}
BATCH = 25


def _work(path: str) -> tuple[str, imaging.Processed | None, str | None]:
    """Runs in a worker process: decode and resize one file."""
    try:
        return path, imaging.process(Path(path).read_bytes()), None
    except imaging.InvalidImage as e:
        return path, None, str(e)
    except Exception as e:  # keep the import going; report the file
        return path, None, f"{type(e).__name__}: {e}"


def _truthy(v: str | None) -> bool:
    return (v or "").strip().lower() in ("1", "true", "yes", "y")


def cmd_import(args) -> int:
    root = Path(args.folder).resolve()
    if not root.is_dir():
        log.error("%s is not a folder", root)
        return 2

    rows: dict[Path, dict] = {}
    if args.csv:
        with open(args.csv, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if row.get("file"):
                    rows[(root / row["file"]).resolve()] = row
        files = [p for p in rows if p.is_file()]
        missing = len(rows) - len(files)
        if missing:
            log.warning("%d files listed in the CSV were not found", missing)
    else:
        files = sorted(p for p in root.rglob("*") if p.suffix.lower() in EXTS and p.is_file())

    with session_scope() as db:
        known = set(db.scalars(select(Image.sha256)))
        categories = {c.slug: c for c in db.scalars(select(Category))}
        by_name = {c.name.lower(): c for c in categories.values()}

    def category_for(path: Path, row: dict) -> str | None:
        raw = row.get("category") or (path.parent.name if args.category_from_folder and path.parent != root else None) or args.category
        if not raw:
            return None
        slug = slugify(raw)
        if slug in categories:
            return slug
        if raw.lower() in by_name:
            return by_name[raw.lower()].slug
        if not args.create_categories:
            return None
        with session_scope() as db:
            cat = Category(slug=slug, name=raw.strip().title(), sort_order=len(categories))
            db.add(cat)
        categories[slug] = cat
        by_name[cat.name.lower()] = cat
        log.info("Created category %s", cat.name)
        return slug

    # Skip duplicates before spending CPU on them.
    todo = []
    for p in files:
        if imaging.sha256(p.read_bytes()) in known:
            continue
        todo.append(p)
    log.info("%d files found, %d already imported, %d to import", len(files), len(files) - len(todo), len(todo))
    if not todo:
        return 0

    created = failed = 0
    started = time.monotonic()
    workers = args.workers or max(1, (os.cpu_count() or 2) - 1)
    pending: list[tuple[Path, imaging.Processed, str]] = []

    def flush() -> None:
        nonlocal created, failed
        if not pending:
            return
        with session_scope() as db:
            for path, processed, cat in pending:
                row = rows.get(path, {})
                meta = services.ImageMeta(
                    title=(row.get("title") or title_from_filename(path.name))[:200],
                    category=cat,
                    description=row.get("description") or "",
                    tags=services.clean_tags(row.get("tags") or args.tags or ""),
                    kind=row.get("kind") or args.kind,
                    price_inr=int(row.get("price_inr") or args.price),
                    model_released=_truthy(row.get("model_released")) or args.model_released,
                    moods=(row.get("moods") or "").split(","),  # checked in create_image, per file
                    status="draft" if args.draft else "published",
                )
                try:
                    services.create_image(db, path.read_bytes(), meta, processed)
                    created += 1
                except services.CatalogError as e:
                    log.warning("SKIP %s: %s", path.name, e.detail)
                    failed += 1
        pending.clear()
        rate = created / max(time.monotonic() - started, 0.001)
        log.info("%d imported, %d skipped (%.1f images/s)", created, failed, rate)

    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_work, str(p)) for p in todo]
        for fut in as_completed(futures):
            path, processed, error = fut.result()
            if error:
                log.warning("SKIP %s: %s", Path(path).name, error)
                failed += 1
                continue
            path = Path(path)
            cat = category_for(path, rows.get(path, {}))  # outside any open write transaction
            if cat is None:
                log.warning("SKIP %s: no category (use --category, --category-from-folder or the CSV)", path.name)
                failed += 1
                continue
            pending.append((path, processed, cat))
            if len(pending) >= BATCH:
                flush()
    flush()
    log.info("Done: %d imported, %d skipped in %.0fs", created, failed, time.monotonic() - started)
    return 0 if not failed else 1


def cmd_reprocess(args) -> int:
    with session_scope() as db:
        stmt = select(Image.id).order_by(Image.id)
        if args.codes:
            stmt = stmt.where(Image.code.in_(args.codes))
        ids = db.scalars(stmt).all()
    for n, image_id in enumerate(ids, 1):
        with session_scope() as db:
            services.reprocess(db, db.get(Image, image_id))
        if n % 50 == 0 or n == len(ids):
            log.info("%d / %d", n, len(ids))
    return 0


def cmd_palettes(_args) -> int:
    """Fill in colour histograms (search by colour) for images added before it existed."""
    from .storage import get_storage
    with session_scope() as db:
        todo = db.execute(select(Image.id, Image.asset_key, Image.original_ext).where(Image.palette.is_(None))).all()
    storage = get_storage()
    for n, (image_id, key, ext) in enumerate(todo, 1):
        palette = imaging.palette_from_file(storage.get_private(imaging.original_key(key, ext)))
        with session_scope() as db:
            db.get(Image, image_id).palette = palette
        if n % 100 == 0 or n == len(todo):
            log.info("%d / %d", n, len(todo))
    return 0


def cmd_clean_originals(_args) -> int:
    """Safe to run again: a clean file stays as it is."""
    from .storage import get_storage
    with session_scope() as db:
        todo = db.execute(select(Image.id, Image.code, Image.asset_key, Image.original_ext).order_by(Image.id)).all()
    storage, changed, failed = get_storage(), 0, 0
    for image_id, code, key, ext in todo:
        name = imaging.original_key(key, ext)
        try:
            data = storage.get_private(name)
            new = file_info.clean(data)
        except Exception as e:  # noqa: BLE001 - go on with the others, and say which failed
            log.warning("%s was not cleaned: %s", code, e)
            failed += 1
            continue
        if new != data:
            storage.put_private(name, new, imaging.MIMES[ext])
            with session_scope() as db:
                db.get(Image, image_id).original_bytes = len(new)
            changed += 1
    log.info("%d files cleaned, %d already clean, %d failed", changed, len(todo) - changed - failed, failed)
    return 1 if failed else 0


def cmd_stats(_args) -> int:
    with session_scope() as db:
        total = db.scalar(select(func.count()).select_from(Image))
        size = db.scalar(select(func.coalesce(func.sum(Image.original_bytes), 0)))
        print(f"{total} images, {size / 1024**3:.2f} GB of originals")
        for name, n in db.execute(
            select(Category.name, func.count(Image.id)).outerjoin(Image).group_by(Category.id).order_by(Category.sort_order)
        ):
            print(f"  {name:<20} {n}")
    return 0


def cmd_set_password(args) -> int:
    with session_scope() as db:
        user = db.scalars(select(User).where(User.email == args.email.strip().lower())).first()
        if user is None:
            print("No account has that email")
            return 1
        print(f"{user.email} ({user.role}). Nothing shows while you type.")
        password = getpass.getpass("New password: ")
        if problem := password_problem(password):
            print(problem)
            return 1
        if getpass.getpass("Type it again: ") != password:
            print("The two passwords are different. Nothing was changed")
            return 1
        user.password_hash = hash_password(password)
        end_all_sessions(db, user.id)
        db.add(AuditEvent(actor_id=None, actor_label="server command line", action="password.reset", target=user.email, detail=""))
    print("Password changed. Every device was signed out; sign in with the new password")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("import", help="Import a folder of images")
    p.add_argument("folder")
    p.add_argument("--csv", help="Metadata CSV (see above)")
    p.add_argument("--category", help="Category slug or name for every file")
    p.add_argument("--category-from-folder", action="store_true", help="Use each file's folder name as its category")
    p.add_argument("--create-categories", action="store_true", help="Create categories that don't exist yet")
    p.add_argument("--tags", default="", help="Comma-separated tags for every file")
    p.add_argument("--kind", default="photo", choices=services.KINDS)
    p.add_argument("--price", type=int, default=999)
    p.add_argument("--model-released", action="store_true")
    p.add_argument("--draft", action="store_true", help="Import as drafts (hidden from the site)")
    p.add_argument("--workers", type=int, help="Resizing processes (default: CPU cores - 1)")
    p.set_defaults(fn=cmd_import)

    p = sub.add_parser("reprocess", help="Rebuild renditions from the originals")
    p.add_argument("codes", nargs="*", help="Only these image codes")
    p.set_defaults(fn=cmd_reprocess)

    sub.add_parser("palettes", help="Colour histograms for images that have none").set_defaults(fn=cmd_palettes)
    sub.add_parser("clean-originals", help="Remove GPS and camera data from stored files").set_defaults(fn=cmd_clean_originals)
    sub.add_parser("stats", help="Catalogue size").set_defaults(fn=cmd_stats)

    p = sub.add_parser("set-password", help="Set a new password for an account")
    p.add_argument("email")
    p.set_defaults(fn=cmd_set_password)

    args = parser.parse_args(argv)
    migrate()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
