"""make users.telegram_id nullable, index users.email, and add auth_codes table

Enables web-only users (authenticated via email magic code + ALLOWED_EMAILS whitelist)
without requiring a Telegram account, while seamlessly linking Telegram users who
already saved their email.

Revision ID: 0007_web_auth
Revises: 0006_email_and_staples
Create Date: 2026-12-07 12:50:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0007_web_auth"
down_revision: str | Sequence[str] | None = "0006_email_and_staples"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "users",
        "telegram_id",
        existing_type=sa.BigInteger(),
        nullable=True,
    )
    op.create_index(
        "uq_users_email_nonempty",
        "users",
        ["email"],
        unique=True,
        postgresql_where=sa.text("email IS NOT NULL AND email <> ''"),
    )
    op.create_table(
        "auth_codes",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("code_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_auth_codes"),
    )
    op.create_index(
        "idx_auth_codes_email_created",
        "auth_codes",
        ["email", sa.text("created_at DESC")],
    )


def downgrade() -> None:
    op.drop_index("idx_auth_codes_email_created", table_name="auth_codes")
    op.drop_table("auth_codes")
    op.drop_index("uq_users_email_nonempty", table_name="users")
    op.alter_column(
        "users",
        "telegram_id",
        existing_type=sa.BigInteger(),
        nullable=False,
    )
