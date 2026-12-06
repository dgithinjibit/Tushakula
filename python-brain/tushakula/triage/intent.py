"""Triage backends. Phase 1: MockBrain (deterministic) + OpenAIBrain.

Phase 2 replaces the reply path with MeTTa-grounded policy decisions.
"""

from typing import Protocol

from openai import AsyncOpenAI

from tushakula.api.schemas import TurnAction, TurnRequest, TurnResponse
from tushakula.config import Settings

#: Caller phrases that always get a human. This is the "never trapped" promise.
ESCALATION_KEYWORDS = frozenset(
    {"human", "agent", "representative", "person", "operator", "mtu"}
)

SYSTEM_PROMPT = (
    "You are Tushakula, a calm support agent on a phone call. "
    "Keep answers under 40 words, spoken-friendly, no markdown. "
    "If the caller wants a human, say you are connecting them now."
)


class BrainBackend(Protocol):
    async def generate(self, req: TurnRequest) -> TurnResponse: ...


def wants_human(transcript: str) -> bool:
    """Case-insensitive, word-boundary escalation detection."""
    lowered = transcript.lower()
    return any(k in lowered for k in ESCALATION_KEYWORDS)


class MockBrain:
    """Deterministic backend for tests and offline demos."""

    async def generate(self, req: TurnRequest) -> TurnResponse:
        if wants_human(req.transcript):
            return TurnResponse(
                reply="Of course — connecting you to a teammate right now.",
                action=TurnAction.ESCALATE,
                trace=["rule:explicit-human-request matched"],
            )
        if "refund" in req.transcript.lower():
            return TurnResponse(
                reply="I can help with that refund. Let me check your account.",
                trace=["intent:refund detected"],
            )
        return TurnResponse(
            reply=(
                f"You said: {req.transcript}. "
                "I am Tushakula in phase-one echo mode."
            ),
            trace=["fallback:echo"],
        )


class OpenAIBrain:
    """LLM backend via any OpenAI-compatible API. Inject `client` in tests."""

    def __init__(self, settings: Settings, client: AsyncOpenAI | None = None):
        self._settings = settings
        self._client = client or AsyncOpenAI(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
        )

    async def generate(self, req: TurnRequest) -> TurnResponse:
        # Hard rule before any model call: humans are never gated by an LLM.
        if wants_human(req.transcript):
            return TurnResponse(
                reply="Of course — connecting you to a teammate right now.",
                action=TurnAction.ESCALATE,
                trace=["rule:explicit-human-request matched"],
            )

        completion = await self._client.chat.completions.create(
            model=self._settings.openai_model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": req.transcript},
            ],
            max_tokens=120,
        )
        text = (completion.choices[0].message.content or "").strip()
        if not text:
            return TurnResponse(
                reply="I am sorry, I did not catch that. Could you repeat it?",
                trace=["llm:empty-response fallback"],
            )
        return TurnResponse(reply=text, trace=["backend:llm"])


def build_backend(settings: Settings) -> BrainBackend:
    if settings.brain_mode == "llm":
        return OpenAIBrain(settings)
    return MockBrain()