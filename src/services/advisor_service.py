"""Shopping Advisor & chat-intent routing service (orchestrates agents + telemetry)."""

import uuid
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from src.agents.advisor import AdvisorDeps, advise_shopping
from src.agents.chat_router import route_chat_message
from src.core.config import Settings, get_settings
from src.core.models_registry import ModelRef, resolve_model
from src.db.repositories import AgentRunRepository, ProfileRepository
from src.domain.schemas import ChatIntent, ShoppingAdviceOutput, UserProfileOutput
from src.services.embeddings import EmbeddingService
from src.services.telemetry import run_tracked_agent


class AdvisorService:
    """Routes natural-language chat messages and invokes the Tool-Use Shopping Advisor."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        settings: Settings | None = None,
        embedding_service: EmbeddingService | None = None,
        router_model: ModelRef | None = None,
        advisor_model: ModelRef | None = None,
    ) -> None:
        self._session = session
        self._settings = settings or get_settings()
        self._agent_runs = AgentRunRepository(session)
        self._embeddings = embedding_service or EmbeddingService(self._settings)
        self._router_model = router_model
        self._advisor_model = advisor_model

    async def classify_intent(
        self,
        user_id: uuid.UUID,
        user_message: str,
        *,
        trigger_type: str = "telegram_chat",
    ) -> ChatIntent:
        """Decide whether a plain-text message is a shopping question or a profile update."""
        model = resolve_model(self._router_model, tier="flyer", settings=self._settings)
        result = await run_tracked_agent(
            repo=self._agent_runs,
            user_id=user_id,
            trigger_type=trigger_type,
            agent_name="chat_router",
            model=model,
            call=lambda: route_chat_message(user_message, model=model),
        )
        return result.output

    async def get_advice(
        self,
        user_id: uuid.UUID,
        question: str,
        *,
        today: date | None = None,
        trigger_type: str = "telegram_chat",
        preload_profile: bool = True,
    ) -> ShoppingAdviceOutput:
        """Run the Tool-Use Shopping Advisor against the user's 3-layer memory and active offers."""
        deps = AdvisorDeps(
            user_id=user_id,
            session=self._session,
            embedding_service=self._embeddings,
            today=today or date.today(),
        )
        preloaded_profile: UserProfileOutput | None = None
        if preload_profile:
            profile_row = await ProfileRepository(self._session).get_or_create(user_id)
            preloaded_profile = UserProfileOutput(
                profile_markdown=profile_row.profile_markdown,
                preferred_stores=list(profile_row.preferred_stores),
                avoided_stores=list(profile_row.avoided_stores),
                staple_products=list(profile_row.staple_products),
                shopping_list=list(profile_row.shopping_list),
                custom_rules=[str(r) for r in profile_row.custom_rules],
            )

        model = resolve_model(self._advisor_model, tier="reasoning", settings=self._settings)
        result = await run_tracked_agent(
            repo=self._agent_runs,
            user_id=user_id,
            trigger_type=trigger_type,
            agent_name="advisor",
            model=model,
            call=lambda: advise_shopping(
                question,
                deps=deps,
                model=model,
                preloaded_profile=preloaded_profile,
            ),
        )
        return result.output
