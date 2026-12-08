"""Scoped tools + mock business backend.

Swap ORDERS/KB for real DB/API calls later — the agent loop won't change.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict

REFUND_WINDOW_DAYS = 30
REFUND_CAP_USD = 500.0

ORDERS: Dict[str, Dict[str, Any]] = {
    "ORD-123": {"product": "Pro plan (monthly)", "amount_usd": 49.99, "days_ago": 5, "status": "paid"},
    "ORD-999": {"product": "Team plan (annual)", "amount_usd": 120.00, "days_ago": 45, "status": "paid"},
    "ORD-777": {"product": "Enterprise add-on", "amount_usd": 899.00, "days_ago": 10, "status": "paid"},
}

KB = [
    {"title": "Refund policy",
     "text": f"Refunds are allowed within {REFUND_WINDOW_DAYS} days of purchase. "
             f"Refunds above ${REFUND_CAP_USD:.0f} require human approval."},
    {"title": "Password reset",
     "text": "Go to Settings > Security > Reset password. A reset link is emailed "
             "within 2 minutes and expires after 30 minutes."},
    {"title": "Support hours",
     "text": "Human support is available 24/7 for urgent issues. "
             "Billing specialists are available 8am-8pm EAT."},
]


def execute_tool(name: str, args: Dict[str, Any], session) -> Dict[str, Any]:
    """Execute an approved tool. Returns {ok, result, facts_added}."""
    facts_added: list[str] = []

    if name == "lookup_order":
        oid = str(args.get("order_id", "")).upper().strip()
        order = ORDERS.get(oid)
        if not order:
            return {"ok": False, "result": f"Order '{oid}' not found. Ask the customer to confirm the order ID.", "facts_added": []}
        session.order = {"order_id": oid, **order}
        facts_added.append("order_verified")
        facts_added.append("under_cap" if order["amount_usd"] <= REFUND_CAP_USD else "over_cap")
        session.facts.update(facts_added)
        return {"ok": True, "result": {"order_id": oid, **order}, "facts_added": facts_added}

    if name == "check_refund_eligibility":
        oid = str(args.get("order_id", "")).upper().strip()
        order = ORDERS.get(oid)
        if not order:
            return {"ok": False, "result": f"Order '{oid}' not found.", "facts_added": []}
        session.order = {"order_id": oid, **order}
        within = order["days_ago"] <= REFUND_WINDOW_DAYS
        facts_added = ["order_verified", "within_window" if within else "outside_window",
                       "under_cap" if order["amount_usd"] <= REFUND_CAP_USD else "over_cap"]
        session.facts.update(facts_added)
        return {"ok": True, "result": {
            "order_id": oid, "days_since_purchase": order["days_ago"],
            "window_days": REFUND_WINDOW_DAYS, "amount_usd": order["amount_usd"],
            "cap_usd": REFUND_CAP_USD,
            "eligible": within and order["amount_usd"] <= REFUND_CAP_USD,
        }, "facts_added": facts_added}

    if name == "search_kb":
        q = str(args.get("query", "")).lower()
        scored = sorted(KB, key=lambda a: sum(w in a["text"].lower() + a["title"].lower() for w in q.split()), reverse=True)
        return {"ok": True, "result": scored[:2], "facts_added": []}

    if name == "issue_refund":
        # Defense in depth: executor re-checks even though the manager already gated.
        required = {"order_verified", "within_window", "under_cap"}
        if not required.issubset(session.facts):
            return {"ok": False, "result": f"Refund blocked: missing {sorted(required - session.facts)}", "facts_added": []}
        if not session.order:
            return {"ok": False, "result": "No order in session.", "facts_added": []}
        if session.order.get("status") == "refunded":
            return {"ok": False, "result": "Order already refunded.", "facts_added": []}
        refund_id = "RF-" + uuid.uuid4().hex[:8].upper()
        ORDERS[session.order["order_id"]]["status"] = "refunded"
        session.order["status"] = "refunded"
        session.completed_action = True
        return {"ok": True, "result": {
            "refund_id": refund_id, "order_id": session.order["order_id"],
            "amount_usd": session.order["amount_usd"], "eta": "5-7 business days",
        }, "facts_added": ["refund_issued"]}

    if name == "create_ticket":
        summary = str(args.get("summary", "")).strip()
        if not summary:
            return {"ok": False, "result": "summary is required", "facts_added": []}
        tid = "TCK-" + uuid.uuid4().hex[:6].upper()
        session.completed_action = True
        return {"ok": True, "result": {"ticket_id": tid, "summary": summary}, "facts_added": ["ticket_created"]}

    if name in ("reply", "escalate_to_human"):
        return {"ok": True, "result": "terminal", "facts_added": []}

    return {"ok": False, "result": f"Unknown tool '{name}'", "facts_added": []}