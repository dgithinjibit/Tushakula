import pytest
from pydantic import ValidationError

from tushakula.api.schemas import TurnAction, TurnRequest, TurnResponse


def test_turn_request_defaults():
    req = TurnRequest(transcript="hello")
    assert req.call_sid == ""
    assert req.from_number == ""
    assert req.turn_index == 0
    assert req.lang is None


def test_turn_request_full_payload():
    req = TurnRequest(
        call_sid="CA123",
        from_number="+254700111222",
        transcript="nataka refund",
        lang="sw-KE",
        turn_index=3,
    )
    assert req.turn_index == 3
    assert req.lang == "sw-KE"


def test_turn_request_rejects_negative_turn():
    with pytest.raises(ValidationError):
        TurnRequest(transcript="hi", turn_index=-1)


def test_turn_response_defaults():
    res = TurnResponse(reply="ok")
    assert res.action == TurnAction.REPLY
    assert res.trace == []


def test_turn_response_escalation():
    res = TurnResponse(reply="transferring", action=TurnAction.ESCALATE)
    assert res.action == "escalate"


def test_wire_contract_field_names_match_rust():
    """Rust's SessionSnapshot serializes snake_case; guard against drift."""
    payload = {
        "call_sid": "CA1",
        "from_number": "+1",
        "transcript": "hi",
        "lang": None,
        "turn_index": 1,
    }
    req = TurnRequest.model_validate(payload)
    assert req.transcript == "hi"