from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Table,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, foreign, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


image_tags = Table(
    "image_tags",
    Base.metadata,
    Column("image_id", ForeignKey("images.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
    Index("ix_image_tags_tag", "tag_id", "image_id"),
)

collection_images = Table(
    "collection_images",
    Base.metadata,
    Column("collection_id", ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True),
    Column("image_id", ForeignKey("images.id", ondelete="CASCADE"), primary_key=True),
    Column("added_at", DateTime(timezone=True), nullable=False, default=utcnow),
    Index("ix_collection_images_image", "image_id"),
)


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    # No DB foreign key (it would be circular with images.category_id); kept tidy in code.
    cover_image_id: Mapped[int | None] = mapped_column(Integer)

    cover: Mapped["Image | None"] = relationship(
        primaryjoin=lambda: foreign(Category.cover_image_id) == Image.id, viewonly=True, lazy="selectin"
    )


class Collection(Base):
    __tablename__ = "collections"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    featured: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    cover_image_id: Mapped[int | None] = mapped_column(Integer)

    cover: Mapped["Image | None"] = relationship(
        primaryjoin=lambda: foreign(Collection.cover_image_id) == Image.id, viewonly=True, lazy="selectin"
    )
    images: Mapped[list["Image"]] = relationship(secondary=collection_images, viewonly=True)


class Tag(Base):
    __tablename__ = "tags"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)


class Image(Base):
    __tablename__ = "images"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(24), unique=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"))
    kind: Mapped[str] = mapped_column(String(20), default="photo")  # photo | vector | illustration
    status: Mapped[str] = mapped_column(String(12), default="published")  # published | draft
    price_inr: Mapped[int] = mapped_column(Integer, default=999)
    model_released: Mapped[bool] = mapped_column(Boolean, default=False)
    people: Mapped[bool] = mapped_column(Boolean, default=False)  # shows a recognisable person
    to_check: Mapped[str] = mapped_column(String(200), default="")  # comma-separated keys of ai_prompt.ISSUES
    location: Mapped[str] = mapped_column(String(120), default="")  # "Jaipur, Rajasthan"; empty when not known
    event: Mapped[str] = mapped_column(String(120), default="")  # "Diwali 2026"
    # Comma-separated moods (warm, calm, bright) used by the Mood filter and Style Match.
    moods: Mapped[str] = mapped_column(String(80), default="")

    # File facts. The original lives in private storage; renditions in public storage.
    asset_key: Mapped[str] = mapped_column(String(40), unique=True)
    asset_version: Mapped[int] = mapped_column(Integer, default=1)  # bump to regenerate renditions
    original_ext: Mapped[str] = mapped_column(String(8))
    original_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)  # stops duplicate uploads
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    orientation: Mapped[str] = mapped_column(String(10))  # landscape | portrait | square
    color: Mapped[str] = mapped_column(String(7), default="#cccccc")  # average colour, for placeholders
    # 216 colour-histogram counts for search by colour (colour.py). Empty until computed.
    palette: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)

    downloads: Mapped[int] = mapped_column(Integer, default=0)
    # What the full-text index reads, most important field first. Written by search.fill().
    search_title: Mapped[str] = mapped_column(Text, default="")
    search_tags: Mapped[str] = mapped_column(Text, default="")
    search_about: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    category: Mapped[Category] = relationship(lazy="joined", innerjoin=True)
    tags: Mapped[list[Tag]] = relationship(secondary=image_tags, lazy="selectin", order_by=Tag.name)

    __table_args__ = (
        # Every listing filters on status and sorts by date, price or popularity.
        Index("ix_images_status_created", "status", "created_at", "id"),
        Index("ix_images_category_created", "category_id", "status", "created_at"),
        Index("ix_images_status_price", "status", "price_inr"),
        Index("ix_images_status_downloads", "status", "downloads"),
        Index("ix_images_kind", "kind"),
        Index("ix_images_orientation", "orientation"),
    )


class Subscriber(Base):
    __tablename__ = "subscribers"

    email: Mapped[str] = mapped_column(String(254), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# --- Accounts, plans and licences -----------------------------------------------------
# Customers and staff share one table; `role` decides what they may do:
#   customer     buys plans and licenses images
#   contributor  staff: uploads and edits the catalogue
#   owner        staff: everything, including plans, customers and other staff


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)  # always lower case
    name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str | None] = mapped_column(String(255))  # None: Google sign-in only
    google_sub: Mapped[str | None] = mapped_column(String(64), unique=True)
    role: Mapped[str] = mapped_column(String(16), default="customer")
    status: Mapped[str] = mapped_column(String(12), default="active")  # active | disabled
    notes: Mapped[str] = mapped_column(Text, default="")  # staff-only remarks about a customer
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_users_role", "role", "created_at"),)


class AuthSession(Base):
    """A signed-in browser. Only a hash of the cookie's token is stored."""

    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str] = mapped_column(String(200), default="")

    user: Mapped[User] = relationship(lazy="joined", innerjoin=True)


class Plan(Base):
    """What customers can buy: a recurring subscription or a one-off image pack."""

    __tablename__ = "plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(16))  # subscription | pack
    price_inr: Mapped[int] = mapped_column(Integer)  # per period (subscription) or per pack, before GST
    credits: Mapped[int] = mapped_column(Integer)  # downloads per period, or in the pack
    interval_months: Mapped[int] = mapped_column(Integer, default=1)  # subscription period: 1 or 12
    rollover_months: Mapped[int] = mapped_column(Integer, default=1)  # unused subscription credits stay this long
    validity_days: Mapped[int] = mapped_column(Integer, default=365)  # pack credits expire after this
    description: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)  # offered to customers
    featured: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Subscription(Base):
    """A customer's subscription. Credits for each period are issued as CreditGrants.

    `paid_until` is how far it has been paid: by an admin today, by the payment provider later.
    The current period advances (and issues credits) whenever the account is looked at.
    """

    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(12), default="active")  # active | cancelled | expired
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    current_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    paid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider: Mapped[str] = mapped_column(String(20), default="manual")  # manual | razorpay | ...
    provider_ref: Mapped[str] = mapped_column(String(120), default="")  # the provider's subscription id
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    plan: Mapped[Plan] = relationship(lazy="joined", innerjoin=True)

    __table_args__ = (Index("ix_subscriptions_status", "status", "paid_until"),)


class CreditGrant(Base):
    """A batch of download credits with a validity window. Spending uses the soonest-expiring first."""

    __tablename__ = "credit_grants"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(16))  # subscription | pack | adjustment
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"))
    subscription_id: Mapped[int | None] = mapped_column(ForeignKey("subscriptions.id", ondelete="CASCADE"))
    credits: Mapped[int] = mapped_column(Integer)
    used: Mapped[int] = mapped_column(Integer, default=0)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    plan: Mapped["Plan | None"] = relationship(lazy="joined")

    __table_args__ = (Index("ix_credit_grants_user", "user_id", "expires_at"),)


class Payment(Base):
    """Money received. Admins record offline payments now; the payment provider will add its own."""

    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"))
    subscription_id: Mapped[int | None] = mapped_column(ForeignKey("subscriptions.id", ondelete="SET NULL"))
    amount_inr: Mapped[int] = mapped_column(Integer)
    method: Mapped[str] = mapped_column(String(20), default="manual")  # upi | bank | invoice | cash | razorpay ...
    reference: Mapped[str] = mapped_column(String(120), default="")  # UTR, invoice or provider payment id
    note: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    recorded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    plan: Mapped["Plan | None"] = relationship(lazy="joined")


class Licence(Base):
    """A customer's licence for one image. Downloading it again never costs another credit."""

    __tablename__ = "licences"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    image_id: Mapped[int] = mapped_column(ForeignKey("images.id", ondelete="RESTRICT"))
    grant_id: Mapped[int | None] = mapped_column(ForeignKey("credit_grants.id", ondelete="SET NULL"))
    licence: Mapped[str] = mapped_column(String(16), default="standard")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    downloads: Mapped[int] = mapped_column(Integer, default=0)
    last_download_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    image: Mapped[Image] = relationship(lazy="joined", innerjoin=True)
    user: Mapped[User] = relationship(lazy="joined", innerjoin=True)

    __table_args__ = (
        Index("ux_licences_user_image", "user_id", "image_id", unique=True),
        Index("ix_licences_created", "created_at"),
    )


class PlanRequest(Base):
    """A customer asking for a plan; an admin activates it once paid."""

    __tablename__ = "plan_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"))
    message: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | done | declined | withdrawn
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handled_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    plan: Mapped[Plan] = relationship(lazy="joined", innerjoin=True)
    user: Mapped[User] = relationship(lazy="joined", innerjoin=True, foreign_keys=[user_id])

    __table_args__ = (Index("ix_plan_requests_status", "status", "created_at"),)


class AuditEvent(Base):
    """Who did what in admin. Never edited or deleted by the app."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    actor_label: Mapped[str] = mapped_column(String(254))  # email, or "API token"
    action: Mapped[str] = mapped_column(String(60))
    target: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class ActivityEvent(Base):
    """One thing a customer (or a signed-out visitor: no user_id) did on the site. See activity.py."""

    __tablename__ = "activity_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    visit_id: Mapped[str] = mapped_column(String(40), default="")  # random, one per browser tab
    kind: Mapped[str] = mapped_column(String(24))
    subject: Mapped[str] = mapped_column(String(200), default="")  # image code, search words, plan slug, page...
    value: Mapped[int | None] = mapped_column(Integer)  # search: how many images it found
    detail: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped["User | None"] = relationship(lazy="joined")

    __table_args__ = (
        Index("ix_activity_user", "user_id", "created_at"),
        Index("ix_activity_kind", "kind", "created_at"),
        Index("ix_activity_created", "created_at"),
    )
