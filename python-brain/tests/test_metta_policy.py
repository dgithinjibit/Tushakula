"""Tests for MeTTa-based policy reasoning engine."""
import pytest
from unittest.mock import patch, MagicMock

from tushakula.policy.metta_engine import (
    MeTTaPolicyEngine,
    PolicyDecision,
    PolicyResult as PolicyTrace, 
)


@pytest.fixture
def engine():
    """Create a fresh MeTTa policy engine."""
    return MeTTaPolicyEngine()


class TestMeTTaPolicyEngineInit:
    """Test engine initialization."""

    def test_engine_creates_successfully(self, engine):
        assert engine is not None

    def test_engine_has_empty_knowledge_base(self, engine):
        # A new engine should have no atoms
        atoms = engine.get_all_atoms()
        assert isinstance(atoms, list)

    def test_engine_loads_default_policies(self, engine):
        engine.load_default_policies()
        # Should have loaded some policy rules
        policies = engine.get_loaded_policies()
        assert len(policies) > 0


class TestPolicyDecision:
    """Test policy decision logic."""

    def test_simple_query_returns_continue(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("How do I reset my password?")
        assert result.decision == PolicyDecision.CONTINUE
        assert result.reply  # Should have some reply text

    def test_human_request_returns_escalate(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("I want to speak to a human agent")
        assert result.decision == PolicyDecision.ESCALATE

    def test_human_request_variants(self, engine):
        engine.load_default_policies()
        test_phrases = [
            "Let me talk to a person",
            "I need a real human",
            "Connect me to an agent",
            "I want to speak to a representative",
        ]
        for phrase in test_phrases:
            result = engine.evaluate(phrase)
            assert result.decision == PolicyDecision.ESCALATE, f"Failed for: {phrase}"

    def test_refund_request_without_context(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("I want a refund")
        # Without order context, should continue to gather info
        assert result.decision == PolicyDecision.CONTINUE

    def test_refund_request_with_context(self, engine):
        engine.load_default_policies()
        engine.set_context(order_id="ORD-12345", amount=49.99, days_since_purchase=5)
        result = engine.evaluate("I want a refund for my order")
        # With valid context and within refund window, should be resolvable
        assert result.decision in [PolicyDecision.RESOLVE, PolicyDecision.CONTINUE]

    def test_refund_outside_window_escalates(self, engine):
        engine.load_default_policies()
        engine.set_context(order_id="ORD-12345", amount=49.99, days_since_purchase=45)
        result = engine.evaluate("I want a refund")
        # Outside refund window (typically 30 days), should escalate
        assert result.decision == PolicyDecision.ESCALATE


class TestPolicyTrace:
    """Test that traces are generated correctly."""

    def test_trace_is_generated(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("I want a refund")
        assert result.trace is not None
        assert isinstance(result.trace, list)

    def test_trace_contains_rules(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("I want to speak to a human")
        assert result.trace is not None
        # Trace should mention the human-escalation rule
        trace_str = " ".join(result.trace)
        assert "human" in trace_str.lower() or "escalate" in trace_str.lower()

    def test_trace_explains_escalation(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("Connect me to an agent please")
        assert result.decision == PolicyDecision.ESCALATE
        # The reply should explain why escalating
        assert result.reply
        assert len(result.reply) > 10


class TestContextHandling:
    """Test context management."""

    def test_set_context_stores_data(self, engine):
        engine.set_context(order_id="ORD-001", amount=100.00)
        ctx = engine.get_context()
        assert ctx["order_id"] == "ORD-001"
        assert ctx["amount"] == 100.00

    def test_clear_context(self, engine):
        engine.set_context(order_id="ORD-001")
        engine.clear_context()
        ctx = engine.get_context()
        assert ctx == {} or ctx is None

    def test_multiple_context_updates(self, engine):
        engine.set_context(order_id="ORD-001")
        engine.set_context(amount=50.00)
        ctx = engine.get_context()
        assert ctx["order_id"] == "ORD-001"
        assert ctx["amount"] == 50.00


class TestEdgeCases:
    """Test edge cases and error handling."""

    def test_empty_query(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("")
        assert result.decision == PolicyDecision.CONTINUE

    def test_none_query(self, engine):
        engine.load_default_policies()
        result = engine.evaluate(None)
        assert result.decision == PolicyDecision.CONTINUE

    def test_very_long_query(self, engine):
        engine.load_default_policies()
        long_query = "I want a refund " * 100
        result = engine.evaluate(long_query)
        assert result.decision is not None

    def test_special_characters(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("I want a refund! #$%^&*()")
        assert result.decision is not None

    def test_unicode_query(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("मैं रिफंड चाहता हूं")
        assert result.decision is not None


class TestPolicyRules:
    """Test specific policy rule behaviors."""

    def test_accessibility_mention_escalates(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("I have a disability and need accessibility help")
        assert result.decision == PolicyDecision.ESCALATE

    def test_legal_threat_escalates(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("I will sue you if this is not fixed")
        assert result.decision == PolicyDecision.ESCALATE

    def test_account_deletion_escalates(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("Delete my account permanently")
        assert result.decision == PolicyDecision.ESCALATE

    def test_simple_greeting_continues(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("Hello, I have a question")
        assert result.decision == PolicyDecision.CONTINUE

    def test_thanks_continues(self, engine):
        engine.load_default_policies()
        result = engine.evaluate("Thank you for your help")
        assert result.decision in [PolicyDecision.CONTINUE, PolicyDecision.RESOLVE]


class TestPolicyDecisionEnum:
    """Test the PolicyDecision enum."""

    def test_enum_values(self):
        assert PolicyDecision.CONTINUE.value == "continue"
        assert PolicyDecision.ESCALATE.value == "escalate"
        assert PolicyDecision.RESOLVE.value == "resolve"
        assert PolicyDecision.BLOCK.value == "block"

    def test_enum_from_string(self):
        assert PolicyDecision("continue") == PolicyDecision.CONTINUE
        assert PolicyDecision("escalate") == PolicyDecision.ESCALATE
        assert PolicyDecision("resolve") == PolicyDecision.RESOLVE


class TestIntegrationWithMockLLM:
    """Test policy engine with mocked LLM calls."""

    @patch("tushakula.policy.metta_engine.call_llm")
    def test_llm_fallback_on_unknown_query(self, mock_llm, engine):
        mock_llm.return_value = "I can help you with that. What do you need?"
        engine.load_default_policies()
        result = engine.evaluate("What is the meaning of life?")
        assert result.decision == PolicyDecision.CONTINUE
        assert result.reply == "I can help you with that. What do you need?"

    @patch("tushakula.policy.metta_engine.call_llm")
    def test_llm_error_graceful_handling(self, mock_llm, engine):
        mock_llm.side_effect = Exception("LLM API down")
        engine.load_default_policies()
        result = engine.evaluate("Some random query")
        # Should not crash, should fall back to a default response
        assert result.decision is not None
        assert result.reply is not None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])