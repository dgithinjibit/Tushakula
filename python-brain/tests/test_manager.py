"""Prove the Hyperon manager rejects policy-violating actions."""
from tushakula.agent.loop import PolicyManager, Session
from tushakula.agent.tools import execute_tool


class TestManagerGate:
    def setup_method(self):
        self.manager = PolicyManager()

    def test_unknown_tool_rejected(self):
        v = self.manager.check("wire_money", set())
        assert v["approved"] is False

    def test_refund_rejected_with_no_facts(self):
        v = self.manager.check("issue_refund", set())
        assert v["approved"] is False
        assert "REJECT" in " ".join(v["trace"])
        for req in ("order_verified", "within_window", "under_cap"):
            assert req in v["reason"]

    def test_refund_rejected_with_partial_facts(self):
        # Verified and within window, but amount never checked -> must reject.
        v = self.manager.check("issue_refund", {"order_verified", "within_window"})
        assert v["approved"] is False
        assert "under_cap" in v["reason"]

    def test_refund_rejected_outside_window(self):
        v = self.manager.check("issue_refund", {"order_verified", "outside_window", "under_cap"})
        assert v["approved"] is False

    def test_refund_approved_with_all_facts(self):
        v = self.manager.check("issue_refund", {"order_verified", "within_window", "under_cap"})
        assert v["approved"] is True
        assert "APPROVE" in " ".join(v["trace"])

    def test_read_tools_need_no_facts(self):
        for tool in ("lookup_order", "check_refund_eligibility", "search_kb"):
            assert self.manager.check(tool, set())["approved"] is True

    def test_terminal_tools_need_no_facts(self):
        for tool in ("reply", "escalate_to_human"):
            assert self.manager.check(tool, set())["approved"] is True


class TestExecutorDefenseInDepth:
    def test_executor_blocks_refund_even_if_manager_bypassed(self):
        # Second layer: the tool itself refuses without facts.
        session = Session()
        result = execute_tool("issue_refund", {}, session)
        assert result["ok"] is False
        assert "blocked" in result["result"].lower()