"""Initial schema: catalogue, tags, collections, full-text search.

Revision ID: 0001
Revises:
Create Date: 2026-12-21
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "categories",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("slug", sa.String(80), nullable=False, unique=True),
        sa.Column("name", sa.String(80), nullable=False, unique=True),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("cover_image_id", sa.Integer),
    )
    op.create_table(
        "collections",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("slug", sa.String(80), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("featured", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("cover_image_id", sa.Integer),
    )
    op.create_table(
        "tags",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(60), nullable=False, unique=True),
    )
    op.create_table(
        "images",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("code", sa.String(24), nullable=False, unique=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("category_id", sa.Integer, sa.ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="photo"),
        sa.Column("status", sa.String(12), nullable=False, server_default="published"),
        sa.Column("price_inr", sa.Integer, nullable=False, server_default="999"),
        sa.Column("model_released", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("moods", sa.String(80), nullable=False, server_default=""),
        sa.Column("asset_key", sa.String(40), nullable=False, unique=True),
        sa.Column("asset_version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("original_ext", sa.String(8), nullable=False),
        sa.Column("original_bytes", sa.BigInteger, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("width", sa.Integer, nullable=False),
        sa.Column("height", sa.Integer, nullable=False),
        sa.Column("orientation", sa.String(10), nullable=False),
        sa.Column("color", sa.String(7), nullable=False, server_default="#cccccc"),
        sa.Column("downloads", sa.Integer, nullable=False, server_default="0"),
        sa.Column("search_text", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
    )
    op.create_index("ix_images_status_created", "images", ["status", "created_at", "id"])
    op.create_index("ix_images_category_created", "images", ["category_id", "status", "created_at"])
    op.create_index("ix_images_status_price", "images", ["status", "price_inr"])
    op.create_index("ix_images_status_downloads", "images", ["status", "downloads"])
    op.create_index("ix_images_kind", "images", ["kind"])
    op.create_index("ix_images_orientation", "images", ["orientation"])

    op.create_table(
        "image_tags",
        sa.Column("image_id", sa.Integer, sa.ForeignKey("images.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("tag_id", sa.Integer, sa.ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_index("ix_image_tags_tag", "image_tags", ["tag_id", "image_id"])

    op.create_table(
        "collection_images",
        sa.Column("collection_id", sa.Integer, sa.ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("image_id", sa.Integer, sa.ForeignKey("images.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("added_at", TS, nullable=False),
    )
    op.create_index("ix_collection_images_image", "collection_images", ["image_id"])

    op.create_table(
        "subscribers",
        sa.Column("email", sa.String(254), primary_key=True),
        sa.Column("created_at", TS, nullable=False),
    )

    # Full-text search over images.search_text.
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "ALTER TABLE images ADD COLUMN search_vector tsvector "
            "GENERATED ALWAYS AS (to_tsvector('simple', search_text)) STORED"
        )
        op.execute("CREATE INDEX ix_images_search ON images USING GIN (search_vector)")
    else:
        # SQLite FTS5 index, kept in step with the images table by triggers.
        op.execute(
            "CREATE VIRTUAL TABLE images_fts USING fts5("
            "search_text, content='images', content_rowid='id', "
            "tokenize='unicode61 remove_diacritics 2', prefix='2 3')"
        )
        op.execute(
            "CREATE TRIGGER images_fts_ai AFTER INSERT ON images BEGIN "
            "INSERT INTO images_fts(rowid, search_text) VALUES (new.id, new.search_text); END"
        )
        op.execute(
            "CREATE TRIGGER images_fts_ad AFTER DELETE ON images BEGIN "
            "INSERT INTO images_fts(images_fts, rowid, search_text) VALUES ('delete', old.id, old.search_text); END"
        )
        op.execute(
            "CREATE TRIGGER images_fts_au AFTER UPDATE OF search_text ON images BEGIN "
            "INSERT INTO images_fts(images_fts, rowid, search_text) VALUES ('delete', old.id, old.search_text); "
            "INSERT INTO images_fts(rowid, search_text) VALUES (new.id, new.search_text); END"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        op.execute("DROP TABLE IF EXISTS images_fts")
    for table in ("subscribers", "collection_images", "image_tags", "images", "tags", "collections", "categories"):
        op.drop_table(table)
