from typing import Annotated, Literal

from pydantic import BaseModel, Field

Kind = Literal["photo", "vector", "illustration"]
Mood = Literal["warm", "calm", "bright"]


class Image(BaseModel):
    id: int
    code: str
    title: str
    description: str
    category: str
    category_slug: str
    kind: str
    status: str
    tags: list[str]
    price_inr: int
    model_released: bool
    moods: list[str]
    width: int
    height: int
    orientation: str
    color: str = Field(description="Average colour, for a placeholder while the image loads")
    downloads: int
    url: str = Field(description="960 px rendition")
    thumb_url: str = Field(description="480 px rendition")
    preview_url: str = Field(description="1600 px rendition with a watermark")
    created_at: str
    location: str = ""
    event: str = ""
    people: bool | None = Field(default=None, description="Shows a recognisable person (team only)")
    to_check: list[str] | None = Field(default=None, description="What a person should look at (team only)")


class ImagePage(BaseModel):
    items: list[Image]
    total: int
    page: int
    page_size: int
    has_more: bool
    match: Literal["all", "closest"] = "all"  # closest: no image matches every word of the search
    corrected: str | None = None  # the search as understood, when a spelling slip was fixed


class ImageUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = None
    category: str | None = None
    tags: list[str] | None = None
    kind: Kind | None = None
    status: Literal["published", "draft"] | None = None
    price_inr: int | None = Field(default=None, ge=0)
    model_released: bool | None = None
    moods: list[Mood] | None = None
    people: bool | None = None
    to_check: list[str] | None = None
    location: str | None = Field(default=None, max_length=120)
    event: str | None = Field(default=None, max_length=120)
    publish_anyway: bool = False


class BulkResult(BaseModel):
    created: list[Image]
    errors: list[dict]


class Category(BaseModel):
    slug: str
    name: str
    cover_url: str | None
    count: int


class CategoryIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    slug: str | None = Field(default=None, max_length=80)
    sort_order: int = 0
    cover_code: str | None = None


class Collection(BaseModel):
    slug: str
    name: str
    description: str
    cover_url: str | None
    featured: bool
    count: int
    preview_urls: list[str] = []  # first images, for the homepage mosaics


class CollectionIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    slug: str | None = Field(default=None, max_length=80)
    description: str = ""
    featured: bool = False
    sort_order: int = 0
    cover_code: str | None = None
    codes: list[str] = Field(default_factory=list, description="Image codes to put in the collection")


class CollectionImages(BaseModel):
    add: list[str] = Field(default_factory=list)
    remove: list[str] = Field(default_factory=list)


class KnownFiles(BaseModel):
    sha256: list[Annotated[str, Field(pattern=r"^[0-9a-fA-F]{64}$")]] = Field(max_length=1000)


class Subscribe(BaseModel):
    email: str


class Message(BaseModel):
    ok: bool
    message: str
