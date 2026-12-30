"""Catalogue operations shared by the API, the bulk importer and the seed script."""
import logging
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import Select, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import file_info, imaging, search
from .ai_prompt import ISSUES
from .config import IS_SQLITE, PROCESS_CONCURRENCY
from .models import Category, Collection, Image, Tag, collection_images, image_tags
from .storage import get_storage

log = logging.getLogger("catalog")

# New codes start here so they never collide with the hand-made seed codes (AB-holi, AB-2, ...).
CODE_BASE = 2_500_000
CODE_PREFIX = "AB"
KINDS = ("photo", "vector", "illustration")
# The design's Mood filter.
MOODS = ("warm", "calm", "bright")

_processing = threading.BoundedSemaphore(PROCESS_CONCURRENCY)


def processing_slot() -> threading.BoundedSemaphore:
    """Hold one of the few image-decoding slots (caps memory under load)."""
    return _processing


class CatalogError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


@dataclass
class ImageMeta:
    title: str
    category: str  # slug
    description: str = ""
    tags: list[str] = field(default_factory=list)
    kind: str = "photo"
    price_inr: int = 999
    model_released: bool = False
    moods: list[str] = field(default_factory=list)
    status: str = "published"
    people: bool = False  # shows a recognisable person
    to_check: list[str] = field(default_factory=list)  # keys of ai_prompt.ISSUES
    location: str = ""
    event: str = ""
    publish_anyway: bool = False  # publish although a recognisable person has no signed release
    code: str | None = None  # normally assigned automatically
    created_at: datetime | None = None


# --- tags -------------------------------------------------------------------------

def clean_tags(raw: str | list[str]) -> list[str]:
    items = raw.split(",") if isinstance(raw, str) else raw
    seen: dict[str, None] = {}
    for t in items:
        t = " ".join(t.strip().lower().split())[:60]
        if t:
            seen[t] = None
    return list(seen)[:50]


def get_or_create_tags(db: Session, names: list[str]) -> list[Tag]:
    if not names:
        return []
    existing = {t.name: t for t in db.scalars(select(Tag).where(Tag.name.in_(names)))}
    for name in names:
        if name not in existing:
            try:
                with db.begin_nested():  # another upload may create the same tag at the same moment
                    tag = Tag(name=name)
                    db.add(tag)
                existing[name] = tag
            except IntegrityError:
                existing[name] = db.scalars(select(Tag).where(Tag.name == name)).one()
    return [existing[n] for n in names]


def clean_moods(raw: str | list[str] | None) -> list[str]:
    items = (raw.split(",") if isinstance(raw, str) else raw) or []
    wanted = {m.strip().lower() for m in items}
    unknown = wanted - set(MOODS) - {""}
    if unknown:
        raise CatalogError(422, f"Unknown mood: {', '.join(sorted(unknown))}. Use {', '.join(MOODS)}")
    return [m for m in MOODS if m in wanted]


def clean_issues(raw: str | list[str] | None) -> list[str]:
    """Keys of ISSUES, from keys or from the sentences people see (separated by "|" in a string)."""
    items = {str(i).strip() for i in ((raw.split("|") if isinstance(raw, str) else raw) or [])}
    return [k for k, label in ISSUES.items() if k in items or label in items]


NEEDS_RELEASE = "Shows a recognisable person and has no signed release"


def mood_list(image: Image) -> list[str]:
    return [m for m in (image.moods or "").split(",") if m]


# --- create / store ---------------------------------------------------------------

def store_files(asset_key: str, version: int, processed: imaging.Processed, original: bytes | None) -> list[str]:
    """Upload renditions (and the original). Returns the public keys written."""
    storage = get_storage()
    keys = []
    if original is not None:
        storage.put_private(imaging.original_key(asset_key, processed.ext), original, processed.mime)
    for name, data in processed.renditions.items():
        key = imaging.rendition_key(asset_key, version, name)
        storage.put_public(key, data, "image/webp")
        keys.append(key)
    return keys


def remove_files(image: Image, versions: list[int] | None = None, original: bool = True) -> None:
    versions = versions or [image.asset_version]
    public = [imaging.rendition_key(image.asset_key, v, n) for v in versions for n, _, _ in imaging.RENDITIONS]
    private = [imaging.original_key(image.asset_key, image.original_ext)] if original else []
    try:
        get_storage().delete(public, private)
    except Exception:  # a leftover file is harmless; a failed request is not
        log.exception("Could not delete files for %s", image.code)


_PG_LOCKS = {"accounts": 7_203_001, "catalogue": 7_203_002}  # arbitrary, but fixed: every server must agree


def write_lock(db: Session, scope: str = "accounts") -> None:
    """Make read-then-write steps take turns, until this transaction ends.

    Without it, two requests can read the same state and both act on it: credits issued twice,
    two subscriptions, two first owners. Call it before reading what you are about to change, and
    db.refresh() anything read earlier; never hold it around slow work like resizing.
    SQLite has one lock for the whole database. Postgres has one per scope (an advisory lock), so
    uploads don't hold up sign-ups and payments; never take both in one transaction.
    """
    if not IS_SQLITE:
        db.execute(select(func.pg_advisory_xact_lock(_PG_LOCKS[scope])))
        return
    raw = db.connection().connection.driver_connection
    if not raw.in_transaction:
        raw.execute("BEGIN IMMEDIATE")  # waits up to busy_timeout (15 s)


def find_duplicate(db: Session, digest: str) -> Image | None:
    return db.scalars(select(Image).where(Image.sha256 == digest)).first()


def create_image(db: Session, data: bytes, meta: ImageMeta, processed: imaging.Processed | None = None) -> Image:
    """Validate, process, store and record one image. `processed` lets a caller do the CPU work elsewhere."""
    validate_meta(meta)
    category = db.scalars(select(Category).where(Category.slug == meta.category)).first()
    if category is None:
        raise CatalogError(422, f"Unknown category '{meta.category}'")

    digest = processed.sha256 if processed else imaging.sha256(data)
    if dup := find_duplicate(db, digest):
        raise CatalogError(409, f"This file is already in the catalogue as {dup.code}")

    if processed is None:
        with _processing:  # cap memory: only a few big images are decoded at once
            try:
                processed = imaging.process(data)
            except imaging.InvalidImage as e:
                raise CatalogError(415, str(e)) from e

    try:
        data = file_info.clean(data)  # customers download this file: no GPS place or camera details in it
    except file_info.CannotClean as e:
        raise CatalogError(415, f"The hidden data in this file could not be removed. Save it again as JPEG. {e}") from e
    status = meta.status
    if status == "published" and meta.people and not meta.model_released and not meta.publish_anyway:
        status = "draft"  # a person decides, in the Library

    asset_key = secrets.token_hex(16)
    store_files(asset_key, 1, processed, data)

    write_lock(db, "catalogue")
    image = Image(
        code=meta.code or f"tmp-{asset_key[:16]}",
        title=meta.title.strip(),
        description=meta.description.strip(),
        category=category,
        kind=meta.kind,
        status=status,
        people=meta.people,
        to_check=",".join(clean_issues(meta.to_check)),
        location=" ".join(meta.location.split())[:120],
        event=" ".join(meta.event.split())[:120],
        price_inr=meta.price_inr,
        model_released=meta.model_released,
        moods=",".join(clean_moods(meta.moods)),
        asset_key=asset_key,
        asset_version=1,
        original_ext=processed.ext,
        original_bytes=len(data),
        sha256=processed.sha256,
        width=processed.width,
        height=processed.height,
        orientation=processed.orientation,
        color=processed.color,
        palette=processed.palette,
        tags=get_or_create_tags(db, clean_tags(meta.tags)),
    )
    if meta.created_at:
        image.created_at = meta.created_at
    try:
        with db.begin_nested():
            db.add(image)
            db.flush()  # assigns image.id
            if not meta.code:
                image.code = f"{CODE_PREFIX}-{CODE_BASE + image.id}"
            search.fill(image)
            db.flush()
    except IntegrityError as e:
        remove_files(image)
        raise CatalogError(409, "This file or code is already in the catalogue") from e
    return image


def validate_meta(meta: ImageMeta) -> None:
    if not 3 <= len(meta.title.strip()) <= 200:
        raise CatalogError(422, "Title must be 3 to 200 characters")
    if meta.kind not in KINDS:
        raise CatalogError(422, f"kind must be one of {', '.join(KINDS)}")
    if meta.status not in ("published", "draft"):
        raise CatalogError(422, "status must be published or draft")
    if meta.price_inr < 0:
        raise CatalogError(422, "price_inr cannot be negative")


def update_image(db: Session, image: Image, changes: dict) -> Image:
    write_lock(db, "catalogue")
    anyway = changes.pop("publish_anyway", False)
    changes = {k: v for k, v in changes.items() if v is not None}

    def exposed(status, people, released):
        return status == "published" and people and not released

    was = exposed(image.status, image.people, image.model_released)
    if not (was or anyway) and exposed(*(changes.get(k, getattr(image, k)) for k in ("status", "people", "model_released"))):
        raise CatalogError(409, NEEDS_RELEASE)
    if changes.get("status") == "published" and image.status == "draft":
        image.to_check = ""  # someone has looked at it now
    if "to_check" in changes:
        image.to_check = ",".join(clean_issues(changes.pop("to_check")))
    for key in ("location", "event"):
        if key in changes:
            setattr(image, key, " ".join(changes.pop(key).split())[:120])
    if "category" in changes:
        cat = db.scalars(select(Category).where(Category.slug == changes.pop("category"))).first()
        if cat is None:
            raise CatalogError(422, "Unknown category")
        image.category = cat
    if "tags" in changes:
        image.tags = get_or_create_tags(db, clean_tags(changes.pop("tags")))
    if "moods" in changes:
        image.moods = ",".join(clean_moods(changes.pop("moods")))
    for key in ("title", "description", "kind", "status", "price_inr", "model_released", "people"):
        if key in changes:
            setattr(image, key, changes[key].strip() if isinstance(changes[key], str) else changes[key])
    validate_meta(ImageMeta(title=image.title, category="", kind=image.kind, status=image.status, price_inr=image.price_inr))
    search.fill(image)
    db.flush()
    return image


def delete_image(db: Session, image: Image) -> None:
    write_lock(db, "catalogue")
    db.execute(update(Category).where(Category.cover_image_id == image.id).values(cover_image_id=None))
    db.execute(update(Collection).where(Collection.cover_image_id == image.id).values(cover_image_id=None))
    db.delete(image)
    db.flush()
    remove_files(image)


def reprocess(db: Session, image: Image) -> None:
    """Rebuild the renditions from the original (after a watermark or size change)."""
    original = get_storage().get_private(imaging.original_key(image.asset_key, image.original_ext))
    processed = imaging.process(original)
    old = image.asset_version
    store_files(image.asset_key, old + 1, processed, None)
    image.asset_version = old + 1
    image.color = processed.color
    image.palette = processed.palette
    db.flush()
    remove_files(image, versions=[old], original=False)


# --- reading ----------------------------------------------------------------------

def published() -> Select:
    return select(Image).where(Image.status == "published")


def image_out(image: Image, staff: bool = False) -> dict:
    storage = get_storage()
    url = lambda name: storage.public_url(imaging.rendition_key(image.asset_key, image.asset_version, name))  # noqa: E731
    created = image.created_at
    if created.tzinfo is None:  # SQLite hands back naive datetimes; they are stored as UTC
        created = created.replace(tzinfo=timezone.utc)
    return {
        "id": image.id,
        "code": image.code,
        "title": image.title,
        "description": image.description,
        "category": image.category.name,
        "category_slug": image.category.slug,
        "kind": image.kind,
        "status": image.status,
        "tags": sorted(t.name for t in image.tags),
        "price_inr": image.price_inr,
        "model_released": image.model_released,
        "moods": mood_list(image),
        "width": image.width,
        "height": image.height,
        "orientation": image.orientation,
        "color": image.color,
        "downloads": image.downloads,
        "url": url("small"),
        "thumb_url": url("thumb"),
        "preview_url": url("preview"),
        "created_at": created.isoformat(),
        "location": image.location,
        "event": image.event,
        # For the team only:
        "people": image.people if staff else None,
        "to_check": [ISSUES[k] for k in image.to_check.split(",") if k in ISSUES] if staff else None,
    }


def cover_url(image: Image | None) -> str | None:
    if image is None:
        return None
    return get_storage().public_url(imaging.rendition_key(image.asset_key, image.asset_version, "small"))


def category_counts(db: Session) -> dict[int, int]:
    rows = db.execute(
        select(Image.category_id, func.count()).where(Image.status == "published").group_by(Image.category_id)
    )
    return dict(rows.all())


def collection_counts(db: Session) -> dict[int, int]:
    rows = db.execute(
        select(collection_images.c.collection_id, func.count())
        .join(Image, Image.id == collection_images.c.image_id)
        .where(Image.status == "published")
        .group_by(collection_images.c.collection_id)
    )
    return dict(rows.all())


def similar(db: Session, image: Image, limit: int) -> list[Image]:
    """Images sharing the most tags with this one; topped up from the same category."""
    return similar_to_many(db, [image], limit)


def similar_to_many(db: Session, seeds: list[Image], limit: int) -> list[Image]:
    """Images most like a set of images (for example a visitor's saved ones).

    Score: shared tags x2, same category +6, shared moods +1, summed over every seed.
    The catalogue is scored in the database by tags first, so this stays cheap at scale.
    """
    if not seeds:
        return []
    seed_ids = [s.id for s in seeds]
    tag_ids = [t.id for s in seeds for t in s.tags]
    cat_ids = [s.category_id for s in seeds]
    candidates: dict[int, Image] = {}
    if tag_ids:
        shared = (
            select(image_tags.c.image_id, func.count().label("n"))
            .where(image_tags.c.tag_id.in_(tag_ids), image_tags.c.image_id.not_in(seed_ids))
            .group_by(image_tags.c.image_id)
            .subquery()
        )
        for img in db.scalars(published().join(shared, shared.c.image_id == Image.id)
                              .order_by(shared.c.n.desc()).limit(limit * 4)).unique():
            candidates[img.id] = img
    for img in db.scalars(published().where(Image.category_id.in_(cat_ids), Image.id.not_in(seed_ids))
                          .order_by(Image.created_at.desc()).limit(limit * 4)).unique():
        candidates.setdefault(img.id, img)

    def score(x: Image) -> int:
        tags = {t.id for t in x.tags}
        moods = set(mood_list(x))
        return sum(
            2 * len(tags & {t.id for t in s.tags})
            + (6 if x.category_id == s.category_id else 0)
            + len(moods & set(mood_list(s)))
            for s in seeds
        )

    ranked = sorted(candidates.values(), key=lambda x: (-score(x), -x.downloads, -x.id))
    return [x for x in ranked if score(x) > 0][:limit]
