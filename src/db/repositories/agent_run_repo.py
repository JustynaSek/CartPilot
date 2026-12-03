"""Agent run telemetry repository (`agent_runs` table)."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import AgentRun, User


class UserCostRow(BaseModel):
    """Aggregated API usage and estimated USD cost for a user (or system/flyer jobs)."""

    model_config = ConfigDict(frozen=True)

    label: str
    calls: int
    tokens_in: int
    tokens_out: int
    cost_usd: Decimal


class AgentRunRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        user_id: uuid.UUID | None,
        trigger_type: str,
        agent_name: str,
        model_name: str,
        tokens_in: int,
        tokens_out: int,
        estimated_cost_usd: Decimal,
        latency_ms: int,
        status: str = "success",
        error_message: str | None = None,
    ) -> AgentRun:
        run = AgentRun(
            user_id=user_id,
            trigger_type=trigger_type,
            agent_name=agent_name,
            model_name=model_name[:80],
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            estimated_cost_usd=estimated_cost_usd,
            latency_ms=latency_ms,
            status=status,
            error_message=error_message,
        )
        self._session.add(run)
        await self._session.flush()
        return run

    async def sum_cost_last_days(
        self,
        user_id: uuid.UUID,
        *,
        days: int = 30,
        now: datetime | None = None,
    ) -> Decimal:
        """Total estimated API spend (USD) for a user in the last `days` days."""
        since = (now or datetime.now(UTC)) - timedelta(days=days)
        stmt = select(func.coalesce(func.sum(AgentRun.estimated_cost_usd), 0)).where(
            AgentRun.user_id == user_id,
            AgentRun.created_at >= since,
        )
        total = await self._session.scalar(stmt)
        return Decimal(str(total))

    async def cost_breakdown_by_user(
        self,
        *,
        days: int = 30,
        now: datetime | None = None,
    ) -> list[UserCostRow]:
        """Return per-user (and background/flyer) API call counts and USD cost."""
        since = (now or datetime.now(UTC)) - timedelta(days=days)
        label_expr = func.coalesce(User.display_name, "Automat (gazetki)").label("label")
        stmt = (
            select(
                label_expr,
                func.count(AgentRun.id).label("calls"),
                func.coalesce(func.sum(AgentRun.tokens_in), 0).label("tokens_in"),
                func.coalesce(func.sum(AgentRun.tokens_out), 0).label("tokens_out"),
                func.coalesce(func.sum(AgentRun.estimated_cost_usd), 0).label("cost_usd"),
            )
            .outerjoin(User, AgentRun.user_id == User.id)
            .where(AgentRun.created_at >= since)
            .group_by(label_expr)
            .order_by(func.coalesce(func.sum(AgentRun.estimated_cost_usd), 0).desc())
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            UserCostRow(
                label=str(row.label),
                calls=int(row.calls),
                tokens_in=int(row.tokens_in),
                tokens_out=int(row.tokens_out),
                cost_usd=Decimal(str(row.cost_usd)),
            )
            for row in rows
        ]
