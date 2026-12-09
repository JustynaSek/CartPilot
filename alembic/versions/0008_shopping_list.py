"""add shopping_list array column to user_profiles

Stores user-maintained 'running low / shopping list' items that receive highest
priority in both post-flyer email digests and Shopping Advisor recommendations.

Revision ID: 0008_shopping_list
Revises: 0007_web_auth
Create Date: 2026-12-08 14:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0008_shopping_list"
down_revision: str | Sequence[str] | None = "0007_web_auth"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_profiles",
        sa.Column(
            "shopping_list",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("user_profiles", "shopping_list")
