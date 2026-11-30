"""allow nullable offers.promo_price for brand/group promotions without a single price

Enables storing offers like "Wszystkie słodycze Kinder — 2+1 za grosz" where no single
PLN price is printed on the flyer.

Revision ID: 0002_nullable_offer_promo_price
Revises: 0001_initial
Create Date: 2026-11-30 13:31:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002_nullable_offer_promo_price"
down_revision: str | Sequence[str] | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "offers",
        "promo_price",
        existing_type=sa.Numeric(10, 2),
        nullable=True,
    )


def downgrade() -> None:
    op.execute("DELETE FROM offers WHERE promo_price IS NULL")
    op.alter_column(
        "offers",
        "promo_price",
        existing_type=sa.Numeric(10, 2),
        nullable=False,
    )
