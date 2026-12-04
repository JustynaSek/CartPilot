"""add anonymized price_benchmarks rollup table and backfill from receipts + offers

Revision ID: 0004_price_benchmarks
Revises: 0003_ingested_flyers
Create Date: 2026-12-04 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004_price_benchmarks"
down_revision: str | Sequence[str] | None = "0003_ingested_flyers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "price_benchmarks",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("normalized_name", sa.String(length=160), nullable=False),
        sa.Column("store_name", sa.String(length=80), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("unit", sa.String(length=20), server_default=sa.text("'szt'"), nullable=False),
        sa.Column("min_price", sa.Numeric(10, 2), nullable=False),
        sa.Column("max_price", sa.Numeric(10, 2), nullable=False),
        sa.Column("price_sum", sa.Numeric(14, 2), nullable=False),
        sa.Column("sample_count", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("last_price", sa.Numeric(10, 2), nullable=False),
        sa.Column("last_seen_at", sa.Date(), nullable=False),
        sa.Column("embedding", Vector(768), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source_type IN ('receipt', 'flyer')",
            name=op.f("price_benchmarks_source_type_check"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("price_benchmarks_pkey")),
        sa.UniqueConstraint(
            "normalized_name",
            "store_name",
            "source_type",
            "unit",
            name="uq_price_benchmarks_key",
        ),
    )
    op.create_index(
        "idx_price_benchmarks_embedding",
        "price_benchmarks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_index(
        "idx_price_benchmarks_name_store",
        "price_benchmarks",
        ["normalized_name", "store_name"],
        unique=False,
    )

    # Backfill anonymized receipt price stats from existing confirmed receipts.
    op.execute(
        """
        WITH receipt_obs AS (
            SELECT
                LOWER(TRIM(ri.normalized_name)) AS normalized_name,
                LOWER(TRIM(r.store_normalized)) AS store_name,
                'receipt'::varchar AS source_type,
                LOWER(TRIM(ri.unit)) AS unit,
                ROUND(
                    COALESCE(
                        NULLIF(ri.unit_price, 0),
                        ri.total_price / NULLIF(ri.quantity, 0),
                        ri.total_price
                    )::numeric,
                    2
                ) AS eff_price,
                r.purchased_at::date AS seen_at,
                ri.embedding
            FROM receipt_items ri
            JOIN receipts r ON r.id = ri.receipt_id
            WHERE r.status = 'confirmed'
              AND TRIM(ri.normalized_name) <> ''
              AND ri.total_price > 0
        ),
        receipt_agg AS (
            SELECT
                normalized_name,
                store_name,
                source_type,
                unit,
                MIN(eff_price) AS min_price,
                MAX(eff_price) AS max_price,
                SUM(eff_price) AS price_sum,
                COUNT(*)::int AS sample_count,
                (ARRAY_AGG(eff_price ORDER BY seen_at DESC))[1] AS last_price,
                MAX(seen_at) AS last_seen_at,
                (ARRAY_AGG(embedding ORDER BY seen_at DESC)
                    FILTER (WHERE embedding IS NOT NULL))[1] AS embedding
            FROM receipt_obs
            WHERE eff_price > 0
            GROUP BY normalized_name, store_name, source_type, unit
        )
        INSERT INTO price_benchmarks (
            normalized_name, store_name, source_type, unit,
            min_price, max_price, price_sum, sample_count,
            last_price, last_seen_at, embedding
        )
        SELECT
            normalized_name, store_name, source_type, unit,
            min_price, max_price, price_sum, sample_count,
            last_price, last_seen_at, embedding
        FROM receipt_agg
        ON CONFLICT (normalized_name, store_name, source_type, unit) DO NOTHING
        """
    )

    # Backfill flyer price stats from existing promotional offers.
    op.execute(
        """
        WITH flyer_obs AS (
            SELECT
                LOWER(TRIM(o.normalized_name)) AS normalized_name,
                LOWER(TRIM(o.store_name)) AS store_name,
                'flyer'::varchar AS source_type,
                CASE
                    WHEN o.unit_price_normalized IS NOT NULL AND o.unit_price_normalized > 0
                        THEN LOWER(TRIM(o.unit))
                    ELSE 'szt'
                END AS unit,
                ROUND(
                    COALESCE(
                        NULLIF(o.unit_price_normalized, 0),
                        o.promo_price
                    )::numeric,
                    2
                ) AS eff_price,
                o.valid_from AS seen_at,
                o.embedding
            FROM offers o
            WHERE TRIM(o.normalized_name) <> ''
              AND (
                  (o.unit_price_normalized IS NOT NULL AND o.unit_price_normalized > 0)
                  OR (o.promo_price IS NOT NULL AND o.promo_price > 0)
              )
        ),
        flyer_agg AS (
            SELECT
                normalized_name,
                store_name,
                source_type,
                unit,
                MIN(eff_price) AS min_price,
                MAX(eff_price) AS max_price,
                SUM(eff_price) AS price_sum,
                COUNT(*)::int AS sample_count,
                (ARRAY_AGG(eff_price ORDER BY seen_at DESC))[1] AS last_price,
                MAX(seen_at) AS last_seen_at,
                (ARRAY_AGG(embedding ORDER BY seen_at DESC)
                    FILTER (WHERE embedding IS NOT NULL))[1] AS embedding
            FROM flyer_obs
            WHERE eff_price > 0
            GROUP BY normalized_name, store_name, source_type, unit
        )
        INSERT INTO price_benchmarks (
            normalized_name, store_name, source_type, unit,
            min_price, max_price, price_sum, sample_count,
            last_price, last_seen_at, embedding
        )
        SELECT
            normalized_name, store_name, source_type, unit,
            min_price, max_price, price_sum, sample_count,
            last_price, last_seen_at, embedding
        FROM flyer_agg
        ON CONFLICT (normalized_name, store_name, source_type, unit) DO NOTHING
        """
    )


def downgrade() -> None:
    op.drop_index("idx_price_benchmarks_name_store", table_name="price_benchmarks")
    op.drop_index("idx_price_benchmarks_embedding", table_name="price_benchmarks")
    op.drop_table("price_benchmarks")
