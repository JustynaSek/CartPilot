"""add ingested_flyers table for deduplicating automated flyer syncs

Revision ID: 0003_ingested_flyers
Revises: 0002_nullable_offer_promo_price
Create Date: 2026-12-02 12:50:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_ingested_flyers"
down_revision: str | Sequence[str] | None = "0002_nullable_offer_promo_price"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ingested_flyers",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("store_name", sa.String(length=80), nullable=False),
        sa.Column("flyer_hash", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("pages_processed", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("offers_saved", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("ingested_flyers_pkey")),
        sa.UniqueConstraint("flyer_hash", name=op.f("ingested_flyers_flyer_hash_key")),
    )
    op.create_index(
        "idx_ingested_flyers_store_date",
        "ingested_flyers",
        ["store_name", sa.text("ingested_at DESC")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_ingested_flyers_store_date", table_name="ingested_flyers")
    op.drop_table("ingested_flyers")
