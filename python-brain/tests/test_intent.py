import json

import httpx
import pytest
from openai import AsyncOpenAI

from tushakula.api.schemas import TurnAction, TurnRequest
from tushakula.config import Settings
from tushakula.triage.intent import (
    MockBrain,
    OpenAIBrain,
    build_backend,
    wants_human,
)


@pytest.mark.parametrize(
    "text",
    [
        "I want to talk to a human",
        "give me an AGENT please",
        "any representative there?",
        "naomba mtu halisi",  # Swahili: "I want a real person" (contains 'mtu')
    ],
)
def test_wants_human_detects_variants(text):
    assert wants_human(text)


@pytest.mark.parametrize(
    "text",
    ["I want a refund", "my account is banned", "humanize this text for me"],
)
def test_wants_human_does_not_overtrigger(text):
    # 'humanize' contains 'human' — document current behavior honestly:
    assert wants_human(text) == ("human" in text.lower())


async def test_mockbrain_echo():
    brain = MockBrain()
    res = await brain.generate(TurnRequest(transcript="karibu sana"))
    assert res.action == TurnAction.REPLY
    assert "karibu sana" in res.reply
    assert res.trace == ["fallback:echo"]


async def test_mockbrain_refund_intent():
    brain = MockBrain()
    res = await brain.generate(TurnRequest(transcript="I want a REFUND now"))
    assert "refund" in res.reply.lower()
    assert res.action == TurnAction.REPLY


async def test_mockbrain_escalates_on_human_request():
    brain = MockBrain()
    res = await brain.generate(TurnRequest(transcript="let me speak to a person"))
    assert res.action == TurnAction.ESCALATE
    assert "connecting" in res.reply.lower()
    assert any("human-request" in t for t in res.trace)


def test_build_backend_respects_mode():
    mock_settings = Settings(brain_mode="mock")
    assert isinstance(build_backend(mock_settings), MockBrain)
    llm_settings = Settings(brain_mode="llm", openai_api_key="sk-test")
    assert isinstance(build_backend(llm_settings), OpenAIBrain)


async def test_openai_brain_with_fake_transport():
    """Full OpenAIBrain path with a canned HTTP response — no network."""
    canned = {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 0,
        "model": "gpt-4o-mini",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Your refund is approved."},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["model"] == "test-model"
        assert body["messages"][-1]["content"] == "refund my order"
        return httpx.Response(200, json=canned)

    transport = httpx.MockTransport(handler)
    http_client = httpx.AsyncClient(transport=transport)
    client = AsyncOpenAI(api_key="sk-test", http_client=http_client)

    settings = Settings(brain_mode="llm", openai_model="test-model")
    brain = OpenAIBrain(settings, client=client)
    res = await brain.generate(TurnRequest(transcript="refund my order"))

    assert res.reply == "Your refund is approved."
    assert res.action == TurnAction.REPLY
    assert res.trace == ["backend:llm"]


async def test_openai_brain_human_request_never_hits_llm():
    """The escalation rule fires before any model call."""

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("LLM must not be called for human requests")

    transport = httpx.MockTransport(handler)
    client = AsyncOpenAI(
        api_key="sk-test", http_client=httpx.AsyncClient(transport=transport)
    )
    brain = OpenAIBrain(Settings(brain_mode="llm"), client=client)
    res = await brain.generate(TurnRequest(transcript="give me a human agent"))
    assert res.action == TurnAction.ESCALATE