"""Place, event, recognisable people and things to check; search in weighted fields.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-30
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

FIELDS = ("search_title", "search_tags", "search_about")


def _fill() -> None:
    from app.search import index_text

    db = op.get_bind()
    tags: dict[int, list[str]] = {}
    for image_id, name in db.execute(sa.text("SELECT x.image_id, t.name FROM image_tags x JOIN tags t ON t.id = x.tag_id")):
        tags.setdefault(image_id, []).append(name)
    rows = db.execute(sa.text("SELECT i.id, i.title, i.description, i.code, i.kind, i.moods, c.name "
                              "FROM images i JOIN categories c ON c.id = i.category_id")).all()
    values = [{"i": i, "t": index_text(title), "g": index_text(*tags.get(i, []), cat, code, kind),
               "a": index_text(about, moods)} for i, title, about, code, kind, moods, cat in rows]
    if values:
        db.execute(sa.text("UPDATE images SET search_title=:t, search_tags=:g, search_about=:a WHERE id=:i"), values)


def upgrade() -> None:
    postgres = op.get_bind().dialect.name == "postgresql"
    for name, kind, default in (("people", sa.Boolean, sa.false()), ("to_check", sa.String(200), ""),
                                ("location", sa.String(120), ""), ("event", sa.String(120), ""),
                                *((f, sa.Text, "") for f in FIELDS)):
        op.add_column("images", sa.Column(name, kind, nullable=False, server_default=default))
    if postgres:
        op.execute("DROP INDEX ix_images_search")
        op.execute("ALTER TABLE images DROP COLUMN search_vector")
    else:
        for t in ("ai", "ad", "au"):
            op.execute(f"DROP TRIGGER images_fts_{t}")
        op.execute("DROP TABLE images_fts")
    op.execute("ALTER TABLE images DROP COLUMN search_text")
    _fill()
    if postgres:
        parts = " || ".join(f"setweight(to_tsvector('simple', {f}), '{w}')" for f, w in zip(FIELDS, "ABC"))
        op.execute(f"ALTER TABLE images ADD COLUMN search_vector tsvector GENERATED ALWAYS AS ({parts}) STORED")
        op.execute("CREATE INDEX ix_images_search ON images USING GIN (search_vector)")
        return
    cols, new, old = ", ".join(FIELDS), ", ".join(f"new.{f}" for f in FIELDS), ", ".join(f"old.{f}" for f in FIELDS)
    add = f"INSERT INTO images_fts(rowid, {cols}) VALUES (new.id, {new}); "
    drop = f"INSERT INTO images_fts(images_fts, rowid, {cols}) VALUES ('delete', old.id, {old}); "
    op.execute(f"CREATE VIRTUAL TABLE images_fts USING fts5({cols}, content='images', content_rowid='id', "
               "tokenize='unicode61 remove_diacritics 2', prefix='2 3')")
    op.execute("INSERT INTO images_fts(images_fts) VALUES ('rebuild')")
    op.execute(f"CREATE TRIGGER images_fts_ai AFTER INSERT ON images BEGIN {add}END")
    op.execute(f"CREATE TRIGGER images_fts_ad AFTER DELETE ON images BEGIN {drop}END")
    op.execute(f"CREATE TRIGGER images_fts_au AFTER UPDATE OF {cols} ON images BEGIN {drop}{add}END")


def downgrade() -> None:
    raise NotImplementedError("Restore the backup made before the update instead")
