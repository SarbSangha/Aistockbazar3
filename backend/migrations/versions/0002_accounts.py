"""Accounts, plans, subscriptions, credits, payments, licences, plan requests and the admin audit log.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-23
"""
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def _fk(table: str, ondelete: str):
    return sa.ForeignKey(f"{table}.id", ondelete=ondelete)


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False, server_default=""),
        sa.Column("password_hash", sa.String(255)),
        sa.Column("google_sub", sa.String(64), unique=True),
        sa.Column("role", sa.String(16), nullable=False, server_default="customer"),
        sa.Column("status", sa.String(12), nullable=False, server_default="active"),
        sa.Column("notes", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("last_login_at", TS),
    )
    op.create_index("ix_users_role", "users", ["role", "created_at"])

    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("user_id", sa.Integer, _fk("users", "CASCADE"), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("user_agent", sa.String(200), nullable=False, server_default=""),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])

    plans = op.create_table(
        "plans",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("slug", sa.String(60), nullable=False, unique=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("price_inr", sa.Integer, nullable=False),
        sa.Column("credits", sa.Integer, nullable=False),
        sa.Column("interval_months", sa.Integer, nullable=False, server_default="1"),
        sa.Column("rollover_months", sa.Integer, nullable=False, server_default="1"),
        sa.Column("validity_days", sa.Integer, nullable=False, server_default="365"),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("featured", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", TS, nullable=False),
    )

    op.create_table(
        "subscriptions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, _fk("users", "CASCADE"), nullable=False),
        sa.Column("plan_id", sa.Integer, _fk("plans", "RESTRICT"), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="active"),
        sa.Column("started_at", TS, nullable=False),
        sa.Column("current_period_start", TS, nullable=False),
        sa.Column("current_period_end", TS, nullable=False),
        sa.Column("paid_until", TS, nullable=False),
        sa.Column("ended_at", TS),
        sa.Column("provider", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("provider_ref", sa.String(120), nullable=False, server_default=""),
        sa.Column("created_by_id", sa.Integer, _fk("users", "SET NULL")),
    )
    op.create_index("ix_subscriptions_user_id", "subscriptions", ["user_id"])
    op.create_index("ix_subscriptions_status", "subscriptions", ["status", "paid_until"])

    op.create_table(
        "credit_grants",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, _fk("users", "CASCADE"), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("plan_id", sa.Integer, _fk("plans", "SET NULL")),
        sa.Column("subscription_id", sa.Integer, _fk("subscriptions", "CASCADE")),
        sa.Column("credits", sa.Integer, nullable=False),
        sa.Column("used", sa.Integer, nullable=False, server_default="0"),
        sa.Column("starts_at", TS, nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("note", sa.String(200), nullable=False, server_default=""),
        sa.Column("created_at", TS, nullable=False),
    )
    op.create_index("ix_credit_grants_user", "credit_grants", ["user_id", "expires_at"])

    op.create_table(
        "payments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, _fk("users", "CASCADE"), nullable=False),
        sa.Column("plan_id", sa.Integer, _fk("plans", "SET NULL")),
        sa.Column("subscription_id", sa.Integer, _fk("subscriptions", "SET NULL")),
        sa.Column("amount_inr", sa.Integer, nullable=False),
        sa.Column("method", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("reference", sa.String(120), nullable=False, server_default=""),
        sa.Column("note", sa.String(300), nullable=False, server_default=""),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("recorded_by_id", sa.Integer, _fk("users", "SET NULL")),
    )
    op.create_index("ix_payments_user_id", "payments", ["user_id"])

    op.create_table(
        "licences",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, _fk("users", "CASCADE"), nullable=False),
        sa.Column("image_id", sa.Integer, _fk("images", "RESTRICT"), nullable=False),
        sa.Column("grant_id", sa.Integer, _fk("credit_grants", "SET NULL")),
        sa.Column("licence", sa.String(16), nullable=False, server_default="standard"),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("downloads", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_download_at", TS),
    )
    op.create_index("ux_licences_user_image", "licences", ["user_id", "image_id"], unique=True)
    op.create_index("ix_licences_created", "licences", ["created_at"])

    op.create_table(
        "plan_requests",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, _fk("users", "CASCADE"), nullable=False),
        sa.Column("plan_id", sa.Integer, _fk("plans", "CASCADE"), nullable=False),
        sa.Column("message", sa.String(500), nullable=False, server_default=""),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("handled_at", TS),
        sa.Column("handled_by_id", sa.Integer, _fk("users", "SET NULL")),
    )
    op.create_index("ix_plan_requests_user_id", "plan_requests", ["user_id"])
    op.create_index("ix_plan_requests_status", "plan_requests", ["status", "created_at"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("actor_id", sa.Integer, _fk("users", "SET NULL")),
        sa.Column("actor_label", sa.String(254), nullable=False),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("target", sa.String(200), nullable=False, server_default=""),
        sa.Column("detail", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", TS, nullable=False),
    )
    op.create_index("ix_audit_events_created_at", "audit_events", ["created_at"])

    # The plans the pricing page already advertised. Admins change or add plans in /admin.
    now = datetime.now(timezone.utc)
    op.bulk_insert(plans, [
        {"slug": "monthly", "name": "Subscription", "kind": "subscription", "price_inr": 9999, "credits": 25,
         "interval_months": 1, "rollover_months": 1, "validity_days": 365, "featured": True, "active": True,
         "description": "25 downloads each month. Unused credits roll over for one month.", "sort_order": 1,
         "created_at": now},
        {"slug": "pack-10", "name": "Image pack", "kind": "pack", "price_inr": 7999, "credits": 10,
         "interval_months": 1, "rollover_months": 0, "validity_days": 365, "featured": False, "active": True,
         "description": "10 images, any size. Use your downloads within 12 months.", "sort_order": 2,
         "created_at": now},
    ])


def downgrade() -> None:
    for table in ("audit_events", "plan_requests", "licences", "payments", "credit_grants",
                  "subscriptions", "plans", "auth_sessions", "users"):
        op.drop_table(table)
