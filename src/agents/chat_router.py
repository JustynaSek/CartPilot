"""Lightweight LLM intent router for plain-text Telegram messages (`advice` vs `profile_update`).

Runs on `MODEL_FLYER` (e.g. `gemini-3.5-flash-lite`) for sub-second, near-zero-cost routing.
"""

from pydantic_ai import Agent
from pydantic_ai.agent import AgentRunResult

from src.core.models_registry import ModelRef, resolve_model
from src.domain.schemas import ChatIntent

CHAT_ROUTER_INSTRUCTIONS = """\
Jesteś lekkim routerem intencji wiadomości w polskim asystencie zakupowym CartPilot.
Zaklasyfikuj wiadomość użytkownika do jednej z DWÓCH intencji:

1. `"profile_update"` — użytkownik deklaruje stałą preferencję, zasadę lub zmianę nawyków, \
którą należy zapisać w profilu, np.:
   - „unikam Biedronki”, „lubię Lidla i Aldi”, „nie mam Kauflandu w okolicy”,
   - „nie jem słodyczy”, „kupuję mleko bez laktozy”, „nie lubię wielopaków”.

2. `"advice"` — użytkownik pyta, gdzie coś kupić, co jest w promocji, co się kończy, \
po ile coś ostatnio kupował albo planuje dzisiejsze zakupy, np.:
   - „kończy mi się czekolada i łosoś, gdzie dziś pojechać?”,
   - „gdzie kupię tanio masło?”, „czy w Lidlu są jakieś promocje na owoce?”,
   - „co powinienem dzisiaj kupić?”, „kiedy ostatnio kupowałem mleko?”.

Jeśli wiadomość zawiera jednocześnie brak produktu i pytanie zakupowe, wybierz `"advice"`.
Zwróć `intent` oraz krótkie (1 zdanie) uzasadnienie w `reason`.
"""

chat_router_agent: Agent[None, ChatIntent] = Agent(
    output_type=ChatIntent,
    instructions=CHAT_ROUTER_INSTRUCTIONS,
)


async def route_chat_message(
    user_message: str,
    *,
    model: ModelRef | None = None,
) -> AgentRunResult[ChatIntent]:
    """Classify a plain-text user message into `advice` or `profile_update`."""
    return await chat_router_agent.run(
        user_message,
        model=resolve_model(model, tier="flyer"),
    )
