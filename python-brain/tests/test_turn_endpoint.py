import pytest


async def test_health(client):
    res = await client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


async def test_turn_reply_flow(client):
    res = await client.post(
        "/turn",
        json={
            "call_sid": "CA1",
            "from_number": "+254700111222",
            "transcript": "I want a refund",
            "turn_index": 1,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["action"] == "reply"
    assert "refund" in body["reply"].lower()
    assert isinstance(body["trace"], list)


async def test_turn_escalation_flow(client):
    res = await client.post("/turn", json={"transcript": "I want to speak to a human"})
    assert res.status_code == 200
    assert res.json()["action"] == "escalate"


async def test_turn_echo_flow(client):
    res = await client.post("/turn", json={"transcript": "habari yako"})
    assert res.status_code == 200
    assert "habari yako" in res.json()["reply"]


async def test_empty_transcript_rejected(client):
    res = await client.post("/turn", json={"transcript": "   "})
    assert res.status_code == 422


async def test_missing_transcript_rejected(client):
    res = await client.post("/turn", json={"call_sid": "CA1"})
    assert res.status_code == 422


async def test_unicode_transcript(client):
    res = await client.post("/turn", json={"transcript": "নাকা রিফান্ড দিন 🙏"})
    assert res.status_code == 200
    assert res.json()["action"] == "reply"


async def test_negative_turn_index_rejected(client):
    res = await client.post(
        "/turn", json={"transcript": "hi", "turn_index": -3}
    )
    assert res.status_code == 422