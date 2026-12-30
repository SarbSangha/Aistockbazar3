import logging
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse, RedirectResponse, Response as RawResponse
from sqlalchemy import func, literal, or_, select, update
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import colour, imaging, search, services
from ..auth import Staff, audit, optional_staff, require_admin
from ..config import MAX_UPLOAD_BYTES
from ..db import get_db
from ..models import Category, Image, Licence, Tag, collection_images, image_tags
from ..models import Collection as CollectionModel
from ..schemas import BulkResult, ImagePage, ImageUpdate, Kind, Mood
from ..schemas import Image as ImageOut
from ..storage import get_storage

router = APIRouter(prefix="/api/images", tags=["images"])
log = logging.getLogger("images")

LIST_CACHE = "public, max-age=30, stale-while-revalidate=300"
Sort = Literal["relevance", "newest", "oldest", "popular", "price_asc", "price_desc", "random"]


@router.get("", response_model=ImagePage)
def list_images(
    response: Response,
    q: str | None = Query(default=None, max_length=200, description="Words to search title, tags, category, code"),
    category: str | None = Query(default=None, description="Category slug"),
    collection: str | None = Query(default=None, description="Collection slug"),
    tag: str | None = Query(default=None, description="Exact tag"),
    kind: Kind | None = None,
    mood: Mood | None = Query(default=None, description="Mood: warm, calm or bright"),
    orientation: Literal["landscape", "portrait", "square"] | None = None,
    model_released: bool | None = None,
    min_price: int | None = Query(default=None, ge=0),
    max_price: int | None = Query(default=None, ge=0),
    location: str | None = Query(default=None, max_length=120, description="Place, or part of it: Jaipur finds Jaipur, Rajasthan"),
    event: str | None = Query(default=None, max_length=120, description="Event, or part of it: Diwali finds Diwali 2026"),
    review: bool = Query(default=False, description="Only images a person should look at (team only)"),
    codes: str | None = Query(default=None, description="Comma-separated image codes, e.g. a cart"),
    sort: Sort | None = Query(default=None, description="Defaults to relevance when searching, else newest"),
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=24, ge=1, le=100),
    status: Literal["published", "draft", "all"] = Query(default="published", description="Other than published needs an admin"),
    staff: Staff | None = Depends(optional_staff),
    db: Session = Depends(get_db),
):
    if status == "published":
        stmt = services.published()
        if review:
            require_admin(staff)
    else:
        require_admin(staff)
        stmt = select(Image) if status == "all" else select(Image).where(Image.status == status)
    words, implied_kind = search.parse(q)
    rank, asked = None, None
    if q and q.strip() and not search.terms(q):
        stmt = stmt.where(False)  # only punctuation: nothing can match
    if words:
        asked = search.plan(db, words, status)
        stmt, rank = search.apply(stmt, asked)
    if implied_kind:  # "holi photos" means photos only
        stmt = stmt.where(Image.kind == implied_kind)
    if mood:
        stmt = stmt.where((literal(",") + Image.moods + literal(",")).like(f"%,{mood},%"))
    if category:
        stmt = stmt.join(Category, Category.id == Image.category_id).where(Category.slug == category)
    if collection:
        stmt = stmt.where(
            Image.id.in_(
                select(collection_images.c.image_id)
                .join(CollectionModel, CollectionModel.id == collection_images.c.collection_id)
                .where(CollectionModel.slug == collection)
            )
        )
    if tag:
        stmt = stmt.where(
            Image.id.in_(
                select(image_tags.c.image_id).join(Tag, Tag.id == image_tags.c.tag_id).where(Tag.name == tag.lower())
            )
        )
    if kind:
        stmt = stmt.where(Image.kind == kind)
    if orientation:
        stmt = stmt.where(Image.orientation == orientation)
    if model_released is not None:
        stmt = stmt.where(Image.model_released == model_released)
    for column, wanted in ((Image.location, location), (Image.event, event)):
        if wanted and wanted.strip():
            stmt = stmt.where(func.lower(column).contains(wanted.strip().lower(), autoescape=True))
    if review:
        stmt = stmt.where(or_(Image.to_check != "", Image.people.is_(True) & Image.model_released.is_(False)))
    if min_price is not None:
        stmt = stmt.where(Image.price_inr >= min_price)
    if max_price is not None:
        stmt = stmt.where(Image.price_inr <= max_price)
    if codes is not None:
        wanted = [c.strip() for c in codes.split(",") if c.strip()][:200]
        stmt = stmt.where(Image.code.in_(wanted))

    sort = sort or ("relevance" if rank is not None else "newest")
    order = {
        "relevance": rank if rank is not None else [Image.created_at.desc()],
        "newest": [Image.created_at.desc()],
        "oldest": [Image.created_at.asc()],
        "popular": [Image.downloads.desc(), Image.created_at.desc()],
        "price_asc": [Image.price_inr.asc()],
        "price_desc": [Image.price_inr.desc()],
        "random": [func.random()],
    }[sort]

    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = db.scalars(
        stmt.order_by(*order, Image.id.desc()).limit(page_size).offset((page - 1) * page_size)
    ).unique().all()

    for_team = status != "published" or review
    cacheable = not for_team and sort != "random"
    response.headers["Cache-Control"] = LIST_CACHE if cacheable else "private, no-store"
    return {
        "items": [services.image_out(i, staff=for_team) for i in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "has_more": page * page_size < total,
        "match": asked.match if asked else "all",
        "corrected": asked.corrected if asked and total else None,
    }


def _get(db: Session, code: str, published_only: bool = True) -> Image:
    stmt = select(Image).where(Image.code == code)
    if published_only:
        stmt = stmt.where(Image.status == "published")
    image = db.scalars(stmt).first()
    if image is None:
        raise HTTPException(status_code=404, detail="Image not found")
    return image


@router.get("/places")
def places(response: Response, db: Session = Depends(get_db)) -> dict[str, list[dict]]:
    """The places and events that published images have, commonest first, for the site's filters."""
    response.headers["Cache-Control"] = LIST_CACHE

    def used(column):
        n = func.count()
        return [{"name": name, "count": c} for name, c in db.execute(
            select(column, n).where(Image.status == "published", column != "").group_by(column).order_by(n.desc(), column).limit(40))]
    return {"locations": used(Image.location), "events": used(Image.event)}


@router.get("/recommend", response_model=list[ImageOut])
def recommend(
    response: Response,
    codes: str = Query(description="Comma-separated codes the visitor likes, e.g. their saved images"),
    limit: int = Query(default=24, ge=1, le=48),
    db: Session = Depends(get_db),
):
    """Style Match and "based on my saves": images most like all of the given ones together."""
    wanted = [c.strip() for c in codes.split(",") if c.strip()][:50]
    seeds = list(db.scalars(services.published().where(Image.code.in_(wanted))).unique()) if wanted else []
    response.headers["Cache-Control"] = LIST_CACHE
    return [services.image_out(i) for i in services.similar_to_many(db, seeds, limit)]


class ColourQuery(BaseModel):
    bins: list[Annotated[float, Field(ge=0, le=1e9)]] = Field(min_length=colour.BINS, max_length=colour.BINS,
                                                             description="216 RGB histogram counts (6x6x6), as the site computes them")
    exclude: str | None = Field(default=None, max_length=24, description="Leave out this image code (the reference itself)")
    limit: int = Field(default=12, ge=1, le=48)


@router.post("/colour-match", response_model=list[ImageOut])
def colour_match(body: ColourQuery, db: Session = Depends(get_db)):
    """Search by colour: images whose colours are closest to a reference picture.

    The browser measures the reference file and sends only its histogram, never the file."""
    exclude = db.scalar(select(Image.id).where(Image.code == body.exclude)) if body.exclude else None
    ids = colour.match(db, body.bins, body.limit, exclude)
    found = {i.id: i for i in db.scalars(select(Image).where(Image.id.in_(ids))).unique()} if ids else {}
    return [services.image_out(found[i]) for i in ids if i in found]


@router.get("/{code}", response_model=ImageOut)
def get_image(code: str, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = LIST_CACHE
    return services.image_out(_get(db, code))


@router.get("/{code}/similar", response_model=list[ImageOut])
def similar_images(code: str, response: Response, limit: int = Query(default=12, ge=1, le=48), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = LIST_CACHE
    return [services.image_out(i) for i in services.similar(db, _get(db, code), limit)]


@router.get("/{code}/preview", response_class=RawResponse,
            responses={200: {"content": {"image/jpeg": {}}, "description": "Watermarked JPEG"}})
def download_preview(code: str, db: Session = Depends(get_db)):
    """Free watermarked JPEG (1600 px) for layouts and drafts. Counts as a download."""
    image = _get(db, code)
    try:
        original = get_storage().get_private(imaging.original_key(image.asset_key, image.original_ext))
    except Exception:  # missing on disk (FileNotFoundError) or in the bucket (botocore ClientError)
        log.exception("Original missing for %s", image.code)
        raise HTTPException(status_code=404, detail="The image file is missing")
    try:
        with services.processing_slot():
            data = imaging.preview_jpeg(original)
    except imaging.InvalidImage:
        raise HTTPException(status_code=422, detail="The image file could not be read")
    db.execute(update(Image).where(Image.id == image.id).values(downloads=Image.downloads + 1))
    return RawResponse(data, media_type="image/jpeg", headers={
        "Content-Disposition": f'attachment; filename="AIStockBazar-{image.code}-preview.jpg"',
        "Cache-Control": "private, no-store",
    })


# --- admin --------------------------------------------------------------------------

def _read_upload(file: UploadFile) -> bytes:
    chunks, size = [], 0
    while chunk := file.file.read(1024 * 1024):
        size += len(chunk)
        if size > MAX_UPLOAD_BYTES:
            raise services.CatalogError(413, f"Image is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
        chunks.append(chunk)
    if not size:
        raise services.CatalogError(422, "The file is empty")
    return b"".join(chunks)


def _raise(e: services.CatalogError):
    raise HTTPException(status_code=e.status, detail=e.detail) from e


# Plain `def` endpoints run in FastAPI's thread pool, so resizing never blocks other requests.
@router.post("", response_model=ImageOut, status_code=201)
def upload_image(
    file: UploadFile = File(...),
    title: str = Form(..., min_length=3, max_length=200),
    category: str = Form(..., description="Category slug"),
    description: str = Form(default=""),
    tags: str = Form(default="", description="Comma-separated"),
    kind: Kind = Form(default="photo"),
    price_inr: int = Form(default=999, ge=0),
    model_released: bool = Form(default=False),
    moods: str = Form(default="", description="Comma-separated: warm, calm, bright"),
    status: Literal["published", "draft"] = Form(default="published"),
    people: bool = Form(default=False, description="Shows a recognisable person: saved as a draft without a signed release"),
    to_check: str = Form(default="", max_length=600, description="Things to look at before publishing, separated by |"),
    location: str = Form(default="", max_length=120),
    event: str = Form(default="", max_length=120),
    publish_anyway: bool = Form(default=False, description="Publish a recognisable person without a signed release"),
    staff: Staff = Depends(require_admin),
    db: Session = Depends(get_db),
):
    try:
        data = _read_upload(file)
        meta = services.ImageMeta(
            title=title, category=category, description=description, tags=services.clean_tags(tags),
            kind=kind, price_inr=price_inr, model_released=model_released, status=status,
            moods=services.clean_moods(moods), people=people, to_check=services.clean_issues(to_check),
            location=location, event=event, publish_anyway=publish_anyway,
        )
        image = services.create_image(db, data, meta)
        audit(db, staff, "image.upload", image.code, image.title)
        return services.image_out(image, staff=True)
    except services.CatalogError as e:
        _raise(e)


@router.post("/bulk", response_model=BulkResult, status_code=201)
def bulk_upload(
    files: list[UploadFile] = File(..., description="Up to 50 images; titles come from the file names"),
    category: str = Form(...),
    tags: str = Form(default=""),
    kind: Kind = Form(default="photo"),
    price_inr: int = Form(default=999, ge=0),
    model_released: bool = Form(default=False),
    moods: str = Form(default=""),
    status: Literal["published", "draft"] = Form(default="published"),
    staff: Staff = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Upload many images with shared details. For thousands, use the importer: python -m app.cli import."""
    if len(files) > 50:
        raise HTTPException(status_code=422, detail="Send at most 50 files per request")
    created, errors = [], []
    for f in files:
        try:
            meta = services.ImageMeta(
                title=title_from_filename(f.filename or "Untitled image"), category=category,
                tags=services.clean_tags(tags), kind=kind, price_inr=price_inr,
                model_released=model_released, status=status, moods=services.clean_moods(moods),
            )
            created.append(services.image_out(services.create_image(db, _read_upload(f), meta)))
        except services.CatalogError as e:
            errors.append({"file": f.filename, "status": e.status, "detail": e.detail})
    if created:
        audit(db, staff, "image.upload", ", ".join(c["code"] for c in created[:20]), f"{len(created)} images")
    return {"created": created, "errors": errors}


def title_from_filename(name: str) -> str:
    stem = Path(name).stem.replace("_", " ").replace("-", " ")
    title = " ".join(stem.split()).strip()
    title = title[:1].upper() + title[1:]
    return title if len(title) >= 3 else f"Image {title}".strip()


@router.patch("/{code}", response_model=ImageOut)
def edit_image(code: str, body: ImageUpdate, staff: Staff = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        changes = body.model_dump(exclude_unset=True)
        image = services.update_image(db, _get(db, code, published_only=False), dict(changes))
        audit(db, staff, "image.edit", image.code, ", ".join(sorted(k for k, v in changes.items() if v is not None)))
        return services.image_out(image, staff=True)
    except services.CatalogError as e:
        _raise(e)


@router.delete("/{code}", status_code=204)
def delete_image(code: str, staff: Staff = Depends(require_admin), db: Session = Depends(get_db)):
    image = _get(db, code, published_only=False)
    licensed = db.scalar(select(func.count()).select_from(Licence).where(Licence.image_id == image.id))
    if licensed:
        raise HTTPException(status_code=409, detail=(
            f"{licensed} customer{'s have' if licensed > 1 else ' has'} licensed this image, so it can't be deleted. "
            "Make it a draft to hide it instead."))
    services.delete_image(db, image)
    audit(db, staff, "image.delete", image.code, image.title)


@router.get("/{code}/download", dependencies=[Depends(require_admin)])
def download_original(code: str, db: Session = Depends(get_db)):
    """The full-resolution original. Admin-only until checkout and licences exist."""
    image = _get(db, code, published_only=False)
    db.execute(update(Image).where(Image.id == image.id).values(downloads=Image.downloads + 1))
    filename = f"{image.code}{image.original_ext}"
    target = get_storage().private_download(imaging.original_key(image.asset_key, image.original_ext), filename)
    if isinstance(target, Path):
        if not target.is_file():
            raise HTTPException(status_code=404, detail="Original file is missing")
        return FileResponse(target, filename=filename)
    return RedirectResponse(target, status_code=302)
