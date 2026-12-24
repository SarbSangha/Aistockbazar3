"""Colour histograms for search by colour.

Images added before this have none until `python -m app.cli palettes` fills them in;
until then they are simply left out of colour matches.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("images") as batch:
        batch.add_column(sa.Column("palette", sa.LargeBinary(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("images") as batch:
        batch.drop_column("palette")
