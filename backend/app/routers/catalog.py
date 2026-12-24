import re

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import services
from ..auth import require_admin
from ..config import IS_SQLITE
from ..db import get_db
from ..models import Category as CategoryModel
from ..models import Collection as CollectionModel
from ..models import Image, Subscriber, collection_images, utcnow
from ..schemas import Category, CategoryIn, Collection, CollectionImages, CollectionIn, KnownFiles, Message, Subscribe

router = APIRouter(prefix="/api", tags=["catalog"])

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CATALOG_CACHE = "public, max-age=60, stale-while-revalidate=600"


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _cover_id(db: Session, code: str | None) -> int | None:
    if not code:
        return None
    image_id = db.scalar(select(Image.id).where(Image.code == code))
    if image_id is None:
        raise HTTPException(status_code=422, detail=f"No image with code {code}")
    return image_id


@router.get("/categories", response_model=list[Category])
def list_categories(response: Response, db: Session = Depends(get_db)):
    counts = services.category_counts(db)
    cats = db.scalars(select(CategoryModel).order_by(CategoryModel.sort_order, CategoryModel.name)).all()
    response.headers["Cache-Control"] = CATALOG_CACHE
    return [
        {"slug": c.slug, "name": c.name, "cover_url": services.cover_url(c.cover), "count": counts.get(c.id, 0)}
        for c in cats
    ]


@router.post("/categories", response_model=Category, status_code=201, dependencies=[Depends(require_admin)])
def create_category(body: CategoryIn, db: Session = Depends(get_db)):
    cat = CategoryModel(
        name=body.name.strip(), slug=body.slug or slugify(body.name), sort_order=body.sort_order,
        cover_image_id=_cover_id(db, body.cover_code),
    )
    try:
        with db.begin_nested():
            db.add(cat)
    except IntegrityError:
        raise HTTPException(status_code=409, detail="A category with that name or slug exists")
    db.refresh(cat)
    return {"slug": cat.slug, "name": cat.name, "cover_url": services.cover_url(cat.cover), "count": 0}


def _collection_out(c: CollectionModel, counts: dict[int, int], previews: dict[int, list[str]] | None = None) -> dict:
    return {
        "slug": c.slug, "name": c.name, "description": c.description, "featured": c.featured,
        "cover_url": services.cover_url(c.cover), "count": counts.get(c.id, 0),
        "preview_urls": (previews or {}).get(c.id, []),
    }


def _collection_previews(db: Session, ids: list[int], per: int = 3) -> dict[int, list[str]]:
    """The first few published images of each collection, in collection order (for mosaics)."""
    rank = func.row_number().over(partition_by=collection_images.c.collection_id,
                                  order_by=(collection_images.c.added_at.desc(), collection_images.c.image_id)).label("rank")
    ranked = (
        select(collection_images.c.collection_id, collection_images.c.image_id, rank)
        .join(Image, Image.id == collection_images.c.image_id)
        .where(Image.status == "published", collection_images.c.collection_id.in_(ids))
        .subquery()
    )
    rows = db.execute(select(ranked.c.collection_id, ranked.c.image_id).where(ranked.c.rank <= per)
                      .order_by(ranked.c.collection_id, ranked.c.rank)).all()
    images = {i.id: i for i in db.scalars(select(Image).where(Image.id.in_({r.image_id for r in rows}))).unique()} if rows else {}
    out: dict[int, list[str]] = {}
    for r in rows:
        out.setdefault(r.collection_id, []).append(services.cover_url(images[r.image_id]))
    return out


@router.get("/collections", response_model=list[Collection])
def list_collections(response: Response, db: Session = Depends(get_db)):
    counts = services.collection_counts(db)
    cols = db.scalars(select(CollectionModel).order_by(CollectionModel.sort_order, CollectionModel.name)).all()
    response.headers["Cache-Control"] = CATALOG_CACHE
    previews = _collection_previews(db, [c.id for c in cols])
    return [_collection_out(c, counts, previews) for c in cols]


def _add_to_collection(db: Session, collection_id: int, codes: list[str]) -> None:
    ids = db.scalars(select(Image.id).where(Image.code.in_(codes[:1000]))).all()
    if not ids:
        return
    ins = (sqlite_insert if IS_SQLITE else pg_insert)(collection_images)
    db.execute(
        ins.on_conflict_do_nothing(),
        [{"collection_id": collection_id, "image_id": i, "added_at": utcnow()} for i in ids],
    )


@router.post("/collections", response_model=Collection, status_code=201, dependencies=[Depends(require_admin)])
def create_collection(body: CollectionIn, db: Session = Depends(get_db)):
    col = CollectionModel(
        name=body.name.strip(), slug=body.slug or slugify(body.name), description=body.description,
        featured=body.featured, sort_order=body.sort_order, cover_image_id=_cover_id(db, body.cover_code),
    )
    try:
        with db.begin_nested():
            db.add(col)
    except IntegrityError:
        raise HTTPException(status_code=409, detail="A collection with that slug exists")
    _add_to_collection(db, col.id, body.codes)
    db.refresh(col)
    return _collection_out(col, services.collection_counts(db))


@router.post("/collections/{slug}/images", response_model=Collection, dependencies=[Depends(require_admin)])
def change_collection_images(slug: str, body: CollectionImages, db: Session = Depends(get_db)):
    col = db.scalars(select(CollectionModel).where(CollectionModel.slug == slug)).first()
    if col is None:
        raise HTTPException(status_code=404, detail="Collection not found")
    _add_to_collection(db, col.id, body.add)
    if body.remove:
        db.execute(
            delete(collection_images).where(
                collection_images.c.collection_id == col.id,
                collection_images.c.image_id.in_(select(Image.id).where(Image.code.in_(body.remove))),
            )
        )
    return _collection_out(col, services.collection_counts(db))


@router.post("/admin/known", tags=["admin"], dependencies=[Depends(require_admin)])
def known_files(body: KnownFiles, db: Session = Depends(get_db)):
    """Which of these file hashes (SHA-256 of the original) are already in the catalogue.

    Bulk uploaders ask before sending, so a stopped upload of thousands can simply be run again.
    """
    wanted = {h.lower() for h in body.sha256}
    rows = db.execute(select(Image.sha256, Image.code).where(Image.sha256.in_(wanted))).all()
    return {"known": {sha: code for sha, code in rows}}


@router.post("/newsletter", response_model=Message)
def subscribe(body: Subscribe, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise HTTPException(status_code=422, detail="Enter a valid email address")
    if db.get(Subscriber, email):
        return {"ok": True, "message": "You're already subscribed."}
    try:
        with db.begin_nested():
            db.add(Subscriber(email=email))
    except IntegrityError:
        return {"ok": True, "message": "You're already subscribed."}
    return {"ok": True, "message": "Subscribed. New shoots arrive every Friday."}
