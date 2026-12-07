"""add email column to users and staple_products array to user_profiles

Supports personalized post-flyer email digests (without requiring Telegram for
non-technical family members later) and explicit staple product lists for users
who rarely upload receipts.

Revision ID: 0006_email_and_staples
Revises: 0005_store_format
Create Date: 2026-12-07 11:45:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0006_email_and_staples"
down_revision: str | Sequence[str] | None = "0005_store_format"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("email", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "user_profiles",
        sa.Column(
            "staple_products",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("user_profiles", "staple_products")
    op.drop_column("users", "email")
