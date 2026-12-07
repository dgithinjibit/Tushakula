"""Tests for the policy engine."""
import pytest
from tushakula.policy.metta_engine import MeTTaPolicyEngine


@pytest.fixture
def engine():
    """Create a policy engine with default policies."""
    eng = MeTTaPolicyEngine()
    eng.load_default_policies()
    return eng


def test_greeting_policy(engine):
    """Test that greetings are recognized."""
    result = engine.evaluate_turn("T1", "U1", "Hi there!")
    assert result["action"] == "continue"
    assert "Hello" in result["reply"]


def test_refund_request(engine):
    """Test that refund requests trigger escalation."""
    result = engine.evaluate_turn("T1", "U1", "I want a refund")
    assert result["action"] == "escalate"
    assert "refund" in result["reply"].lower()


def test_technical_issue(engine):
    """Test that technical issues are recognized."""
    result = engine.evaluate_turn("T1", "U1", "The app is not working")
    assert result["action"] == "continue"
    assert "technical" in result["reply"].lower()


def test_thanks(engine):
    """Test that thanks trigger resolution."""
    result = engine.evaluate_turn("T1", "U1", "Thank you for your help")
    assert result["action"] == "resolve"


def test_no_match(engine):
    """Test default response when no policy matches."""
    result = engine.evaluate_turn("T1", "U1", "The sky is blue")
    assert result["action"] == "continue"
    assert result["confidence"] == 0.5


def test_priority_ordering(engine):
    """Test that higher priority policies win."""
    result = engine.evaluate_turn("T1", "U1", "I want to close my account and get a refund")
    # Account closure has higher priority (15) than refund (10)
    assert result["action"] == "escalate"
    assert "account" in result["reply"].lower()