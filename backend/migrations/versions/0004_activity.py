"""What customers and visitors do on the site: searches, image views, saves, plans, sign-ins.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-29
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "activity_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE")),
        sa.Column("visit_id", sa.String(40), nullable=False, server_default=""),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False, server_default=""),
        sa.Column("value", sa.Integer),
        sa.Column("detail", sa.String(300), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_activity_user", "activity_events", ["user_id", "created_at"])
    op.create_index("ix_activity_kind", "activity_events", ["kind", "created_at"])
    op.create_index("ix_activity_created", "activity_events", ["created_at"])


def downgrade() -> None:
    op.drop_table("activity_events")
