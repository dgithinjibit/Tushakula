"""Agentverse wrapper: exposes Tushakula Omega Agent over the Agent Chat Protocol (ACP)."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from uuid import uuid4

import httpx
from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    EndSessionContent,
    TextContent,
    chat_protocol_spec,
)

BRAIN_URL = os.getenv("BRAIN_URL", "http://localhost:8000").rstrip("/")
AGENT_SEED = os.getenv("AGENT_SEED", "tushakula-dev-seed-CHANGE-ME")

agent = Agent(
    name="Tushakula Omega Support",
    seed=AGENT_SEED,
    port=8001,
    mailbox=True,
    publish_agent_details=True,
)

protocol = Protocol(spec=chat_protocol_spec)


@protocol.on_message(ChatMessage)
async def handle_message(ctx: Context, sender: str, msg: ChatMessage):
    # 1. Acknowledge receipt immediately (ACP requirement)
    await ctx.send(
        sender,
        ChatAcknowledgement(
            timestamp=datetime.now(timezone.utc),
            acknowledged_msg_id=msg.msg_id,
        ),
    )

    text = "".join(item.text for item in msg.content if isinstance(item, TextContent))
    if not text.strip():
        return

    # 2. Route to the Python Brain's Omega Loop
    ticket_id = f"AV-{sender[-16:]}"
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{BRAIN_URL}/api/turn",
                json={
                    "ticket_id": ticket_id,
                    "user_id": sender,
                    "transcript": text,
                    "turn_index": 0,
                },
            )
            resp.raise_for_status()
            data = resp.json()

        # 3. Format the response for ASI:One Chat
        # We append the high-level action so the user knows the policy outcome
        reply = data["reply"]
        
        # Build the message content
        content = [TextContent(type="text", text=reply)]
        
        # If the Omega loop resolved or escalated, end the session cleanly
        if data["action"] in ("resolve", "escalate"):
            content.append(EndSessionContent(type="end-session"))
            
    except Exception as e:
        ctx.logger.error(f"Brain call failed: {e}")
        content = [TextContent(
            type="text",
            text="I encountered a technical issue while checking our policies. Please try again in a moment.",
        )]

    # 4. Send the final response back through ACP
    await ctx.send(
        sender,
        ChatMessage(
            timestamp=datetime.now(timezone.utc),
            msg_id=uuid4(),
            content=content,
        ),
    )


@protocol.on_message(ChatAcknowledgement)
async def handle_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    pass


agent.include(protocol, publish_manifest=True)

@agent.server.app.get("/")
async def inspector_probe():
    return {"status": "ok", "agent": "Tushakula Omega Support"}
# -------------------------

if __name__ == "__main__":
    print("Starting Tushakula Omega Agent...")
    agent.run()

if __name__ == "__main__":
    print("Starting Tushakula Omega Agent...")
    agent.run()