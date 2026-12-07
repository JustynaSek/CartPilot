"""add store_format column to offers and price_benchmarks for multi-format chains

Supports chains with physically distinct formats and promotions (e.g. Stokrotka
Express / Market / Supermarket, Auchan Supermarket / Hipermarket). Uses NOT NULL
DEFAULT '' (chain-wide) so PostgreSQL UNIQUE + ON CONFLICT stay deterministic.

Revision ID: 0005_store_format
Revises: 0004_price_benchmarks
Create Date: 2026-12-04 12:35:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005_store_format"
down_revision: str | Sequence[str] | None = "0004_price_benchmarks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "offers",
        sa.Column(
            "store_format",
            sa.String(length=40),
            server_default=sa.text("''"),
            nullable=False,
        ),
    )
    op.add_column(
        "price_benchmarks",
        sa.Column(
            "store_format",
            sa.String(length=40),
            server_default=sa.text("''"),
            nullable=False,
        ),
    )
    op.drop_constraint("uq_price_benchmarks_key", "price_benchmarks", type_="unique")
    op.create_unique_constraint(
        "uq_price_benchmarks_key",
        "price_benchmarks",
        ["normalized_name", "store_name", "store_format", "source_type", "unit"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_price_benchmarks_key", "price_benchmarks", type_="unique")
    # Remove format-specific rows before restoring the narrower unique constraint.
    op.execute("DELETE FROM price_benchmarks WHERE store_format <> ''")
    op.create_unique_constraint(
        "uq_price_benchmarks_key",
        "price_benchmarks",
        ["normalized_name", "store_name", "source_type", "unit"],
    )
    op.drop_column("price_benchmarks", "store_format")
    op.drop_column("offers", "store_format")
