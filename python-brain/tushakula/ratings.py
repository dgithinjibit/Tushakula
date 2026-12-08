"""CSAT ratings storage (same SQLite db as conversations)."""
import sqlite3
from typing import Dict, Any

from tushakula.db import DB_PATH


def _init() -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ratings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id TEXT NOT NULL,
            score INTEGER NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    conn.close()


def save_rating(ticket_id: str, score: int) -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("INSERT INTO ratings (ticket_id, score) VALUES (?, ?)", (ticket_id, score))
    conn.commit()
    conn.close()


def csat_summary() -> Dict[str, Any]:
    conn = sqlite3.connect(DB_PATH)
    row = conn.execute("SELECT COUNT(*), AVG(score) FROM ratings").fetchone()
    conn.close()
    return {"ratings_count": row[0] or 0, "csat_avg": round(row[1], 2) if row[1] else None}


_init()