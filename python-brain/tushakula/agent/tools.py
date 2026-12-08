"""Tool execution layer (mock commerce backend).

Contract: execute_tool(tool, args, session) ->
  {"ok": bool, "result": Any, "facts_added": [str]}
"""
from __future__ import annotations

import uuid
from typing import Any, Dict

REFUND_WINDOW_DAYS = 30
REFUND_CAP_USD = 500.0

ORDERS: Dict[str, Dict[str, Any]] = {
    "ORD-123": {"product": "Pro Plan (Monthly)", "amount": 49.99, "days_ago": 12,
                "status": "delivered", "customer_email": "skwar3@example.com",
                "phone_last4": "5792"},
    "ORD-456": {"product": "Annual Enterprise", "amount": 899.00, "days_ago": 5,
                "status": "delivered", "customer_email": "bigcorp@example.com",
                "phone_last4": "0000"},
    "ORD-777": {"product": "Starter Plan", "amount": 19.99, "days_ago": 45,
                "status": "delivered", "customer_email": "late@example.com",
                "phone_last4": "1111"},
}

SUBSCRIPTIONS: Dict[str, Dict[str, Any]] = {
    "SUB-001": {"plan": "Pro Monthly", "price": 49.99, "status": "active", "phone_last4": "5792"},
    "SUB-002": {"plan": "Starter", "price": 19.99, "status": "cancelled", "phone_last4": "2222"},
}

KB = [
    {"title": "Refund policy", "body": "Refunds are available within 30 days of purchase, up to $500. "
     "Refunds return to the original payment method in 5-7 business days."},
    {"title": "Cancel a subscription", "body": "Subscriptions can be cancelled anytime; access continues "
     "until the end of the current billing cycle. No partial-cycle refunds."},
    {"title": "Invoices", "body": "Invoices are emailed after each payment and can be re-sent on request "
     "to the email on the order."},
    {"title": "Delivery & tracking", "body": "Digital plans activate instantly. Order status can be "
     "checked with the order ID."},
]


def _ok(result: Any, facts: list[str] | None = None) -> Dict[str, Any]:
    return {"ok": True, "result": result, "facts_added": facts or []}


def _fail(result: Any) -> Dict[str, Any]:
    return {"ok": False, "result": result, "facts_added": []}


def execute_tool(tool: str, args: Dict[str, Any], session) -> Dict[str, Any]:
    if tool == "lookup_order":
        oid = str(args.get("order_id", "")).strip().upper()
        rec = ORDERS.get(oid)
        if not rec:
            return _fail({"error": f"order {oid} not found"})
        session.order = {"order_id": oid, **rec}
        return _ok(session.order, ["order_verified"])

    if tool == "verify_identity":
        last4 = str(args.get("phone_last4", "")).strip()[-4:]
        oid = str(args.get("order_id", "")).strip().upper()
        sid = str(args.get("sub_id", "")).strip().upper()
        rec = ORDERS.get(oid) or SUBSCRIPTIONS.get(sid)
        if not rec:
            return _fail({"error": "no such order/subscription to verify against"})
        if last4 and last4 == rec["phone_last4"]:
            return _ok({"verified": True}, ["identity_verified"])
        return _fail({"verified": False,
                      "hint": "digits do not match our records; ask the customer to re-check"})

    if tool == "check_refund_eligibility":
        oid = str(args.get("order_id", "")).strip().upper()
        rec = session.order if (session.order and session.order.get("order_id") == oid) else None
        rec = rec or ({"order_id": oid, **ORDERS[oid]} if oid in ORDERS else None)
        if not rec:
            return _fail({"error": f"order {oid} not found"})
        facts = []
        within = rec["days_ago"] <= REFUND_WINDOW_DAYS
        under = rec["amount"] <= REFUND_CAP_USD
        facts.append("within_window" if within else "outside_window")
        facts.append("under_cap" if under else "over_cap")
        return _ok({"order_id": oid, "days_ago": rec["days_ago"], "amount": rec["amount"],
                    "within_window": within, "under_cap": under,
                    "eligible": within and under}, facts)

    if tool == "issue_refund":
        if not session.order:
            return _fail({"error": "no verified order in session"})
        oid = session.order["order_id"]
        refund_id = f"RF-{uuid.uuid4().hex[:8].upper()}"
        ORDERS[oid]["status"] = "refund_processing"
        ORDERS[oid]["refund_id"] = refund_id
        session.order["status"] = "refund_processing"
        session.completed_action = True
        return _ok({"refund_id": refund_id, "order_id": oid,
                    "amount": session.order["amount"], "eta": "5-7 business days"})

    if tool == "lookup_subscription":
        sid = str(args.get("sub_id", "")).strip().upper()
        rec = SUBSCRIPTIONS.get(sid)
        if not rec:
            return _fail({"error": f"subscription {sid} not found"})
        facts = ["sub_verified"] + (["sub_active"] if rec["status"] == "active" else [])
        return _ok({"sub_id": sid, **rec}, facts)

    if tool == "cancel_subscription":
        sid = str(args.get("sub_id", "")).strip().upper()
        rec = SUBSCRIPTIONS.get(sid)
        if not rec:
            return _fail({"error": f"subscription {sid} not found"})
        if rec["status"] != "active":
            return _fail({"error": "subscription is not active"})
        rec["status"] = "cancelled"
        session.completed_action = True
        return _ok({"sub_id": sid, "status": "cancelled",
                    "access_until": "end of current billing cycle"})

    if tool == "track_order":
        oid = str(args.get("order_id", "")).strip().upper()
        rec = ORDERS.get(oid)
        if not rec:
            return _fail({"error": f"order {oid} not found"})
        out = {"order_id": oid, "status": rec["status"], "product": rec["product"]}
        if rec.get("refund_id"):
            out["refund_id"] = rec["refund_id"]
        return _ok(out)

    if tool == "resend_invoice":
        oid = str(args.get("order_id", "")).strip().upper()
        rec = ORDERS.get(oid)
        if not rec:
            return _fail({"error": f"order {oid} not found"})
        email = rec["customer_email"]
        masked = email[:2] + "***@" + email.split("@")[-1]
        session.completed_action = True
        return _ok({"order_id": oid, "invoice_sent_to": masked})

    if tool == "search_kb":
        q = str(args.get("query", "")).lower()
        hits = [a for a in KB if any(w in (a["title"] + a["body"]).lower()
                                     for w in q.split() if len(w) > 3)]
        return _ok(hits[:2] or KB[:1])

    if tool == "create_ticket":
        return _ok({"logged": True, "summary": str(args.get("summary", ""))[:200]})

    return _fail({"error": f"tool {tool} is not executable (terminal or unknown)"})