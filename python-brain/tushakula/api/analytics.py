"""Analytics endpoints for monitoring agent performance."""
from fastapi import APIRouter, Request
from tushakula.db import DB_PATH
import sqlite3
import json
from datetime import datetime, timedelta

router = APIRouter()


@router.get("/analytics/summary")
async def get_analytics_summary(request: Request):
    """Get summary statistics for agent performance."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # Total conversations
    cursor.execute("SELECT COUNT(*) FROM conversations")
    total_conversations = cursor.fetchone()[0]
    
    # Total messages
    cursor.execute("SELECT COUNT(*) FROM messages")
    total_messages = cursor.fetchone()[0]
    
    # Total actions
    cursor.execute("SELECT COUNT(*) FROM actions")
    total_actions = cursor.fetchone()[0]
    
    # Approved vs rejected actions
    cursor.execute("SELECT approved, COUNT(*) FROM actions GROUP BY approved")
    action_stats = {row[0]: row[1] for row in cursor.fetchall()}
    approved = action_stats.get(1, 0)
    rejected = action_stats.get(0, 0)
    
    # Tickets created
    cursor.execute("SELECT COUNT(*) FROM tickets")
    total_tickets = cursor.fetchone()[0]
    
    # Open vs resolved tickets
    cursor.execute("SELECT status, COUNT(*) FROM tickets GROUP BY status")
    ticket_stats = {row[0]: row[1] for row in cursor.fetchall()}
    
    conn.close()
    
    return {
        "total_conversations": total_conversations,
        "total_messages": total_messages,
        "total_actions": total_actions,
        "approved_actions": approved,
        "rejected_actions": rejected,
        "approval_rate": approved / (approved + rejected) if (approved + rejected) > 0 else 0,
        "total_tickets": total_tickets,
        "open_tickets": ticket_stats.get('open', 0),
        "resolved_tickets": ticket_stats.get('resolved', 0),
    }


@router.get("/analytics/conversations/{ticket_id}")
async def get_conversation_detail(request: Request, ticket_id: str):
    """Get detailed conversation history for a specific ticket."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # Get conversation
    cursor.execute(
        "SELECT id, user_id, channel, created_at, updated_at FROM conversations WHERE ticket_id = ?",
        (ticket_id,)
    )
    conv = cursor.fetchone()
    
    if not conv:
        conn.close()
        return {"error": "Conversation not found"}
    
    conversation_id = conv[0]
    
    # Get messages
    cursor.execute(
        "SELECT role, content, timestamp, metadata FROM messages WHERE conversation_id = ? ORDER BY timestamp",
        (conversation_id,)
    )
    messages = [
        {
            "role": row[0],
            "content": row[1],
            "timestamp": row[2],
            "metadata": json.loads(row[3]) if row[3] else None
        }
        for row in cursor.fetchall()
    ]
    
    # Get actions
    cursor.execute(
        "SELECT action_type, tool_name, arguments, result, hyperon_trace, approved, timestamp FROM actions WHERE conversation_id = ? ORDER BY timestamp",
        (conversation_id,)
    )
    actions = [
        {
            "action_type": row[0],
            "tool_name": row[1],
            "arguments": json.loads(row[2]) if row[2] else None,
            "result": json.loads(row[3]) if row[3] else None,
            "hyperon_trace": json.loads(row[4]) if row[4] else None,
            "approved": bool(row[5]),
            "timestamp": row[6]
        }
        for row in cursor.fetchall()
    ]
    
    conn.close()
    
    return {
        "conversation_id": conversation_id,
        "ticket_id": ticket_id,
        "user_id": conv[1],
        "channel": conv[2],
        "created_at": conv[3],
        "updated_at": conv[4],
        "messages": messages,
        "actions": actions
    }