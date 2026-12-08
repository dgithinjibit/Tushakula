"""SQLite database for persistent conversation storage."""
import sqlite3
import json
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional

DB_PATH = Path(__file__).parent / "conversations.db"


def init_db():
    """Initialize the database with required tables."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            channel TEXT NOT NULL DEFAULT 'whatsapp',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            metadata TEXT,
            FOREIGN KEY (conversation_id) REFERENCES conversations(id)
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL,
            action_type TEXT NOT NULL,
            tool_name TEXT,
            arguments TEXT,
            result TEXT,
            hyperon_trace TEXT,
            approved INTEGER DEFAULT 1,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (conversation_id) REFERENCES conversations(id)
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id TEXT UNIQUE NOT NULL,
            conversation_id INTEGER,
            summary TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            assigned_to TEXT,
            priority TEXT DEFAULT 'medium',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            resolved_at TIMESTAMP,
            FOREIGN KEY (conversation_id) REFERENCES conversations(id)
        )
    """)
    
    conn.commit()
    conn.close()


def get_or_create_conversation(ticket_id: str, user_id: str, channel: str = 'whatsapp') -> int:
    """Get existing conversation or create new one. Returns conversation_id."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute(
        "SELECT id FROM conversations WHERE ticket_id = ? AND user_id = ?",
        (ticket_id, user_id)
    )
    result = cursor.fetchone()
    
    if result:
        conversation_id = result[0]
        cursor.execute(
            "UPDATE conversations SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (conversation_id,)
        )
    else:
        cursor.execute(
            "INSERT INTO conversations (ticket_id, user_id, channel) VALUES (?, ?, ?)",
            (ticket_id, user_id, channel)
        )
        conversation_id = cursor.lastrowid
    
    conn.commit()
    conn.close()
    return conversation_id


def save_message(conversation_id: int, role: str, content: str, metadata: Optional[Dict] = None):
    """Save a message to the database."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute(
        "INSERT INTO messages (conversation_id, role, content, metadata) VALUES (?, ?, ?, ?)",
        (conversation_id, role, content, json.dumps(metadata) if metadata else None)
    )
    
    conn.commit()
    conn.close()


def save_action(
    conversation_id: int,
    action_type: str,
    tool_name: Optional[str] = None,
    arguments: Optional[Dict] = None,
    result: Optional[Any] = None,
    hyperon_trace: Optional[List[str]] = None,
    approved: bool = True
):
    """Save an action (tool call) to the database."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute(
        """INSERT INTO actions 
           (conversation_id, action_type, tool_name, arguments, result, hyperon_trace, approved) 
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            conversation_id,
            action_type,
            tool_name,
            json.dumps(arguments) if arguments else None,
            json.dumps(result) if result else None,
            json.dumps(hyperon_trace) if hyperon_trace else None,
            1 if approved else 0
        )
    )
    
    conn.commit()
    conn.close()


def create_ticket(
    ticket_id: str,
    conversation_id: int,
    summary: str,
    status: str = 'open',
    priority: str = 'medium'
) -> str:
    """Create a support ticket. Returns ticket_id."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute(
        """INSERT INTO tickets (ticket_id, conversation_id, summary, status, priority) 
           VALUES (?, ?, ?, ?, ?)""",
        (ticket_id, conversation_id, summary, status, priority)
    )
    
    conn.commit()
    conn.close()
    return ticket_id


def get_conversation_history(conversation_id: int, limit: int = 50) -> List[Dict[str, Any]]:
    """Get recent conversation history."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute(
        """SELECT role, content, timestamp, metadata 
           FROM messages 
           WHERE conversation_id = ? 
           ORDER BY timestamp DESC 
           LIMIT ?""",
        (conversation_id, limit)
    )
    
    rows = cursor.fetchall()
    conn.close()
    
    return [
        {
            "role": row[0],
            "content": row[1],
            "timestamp": row[2],
            "metadata": json.loads(row[3]) if row[3] else None
        }
        for row in reversed(rows)
    ]


# Initialize database on import
init_db()