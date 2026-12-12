"""SQLite database layer for Movie Hub Bug Report & Support Bot."""

import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class Database:
    """Manages persistent SQLite storage for tickets, attachments, and messages."""

    def __init__(self, db_path: str = "movie_hub_support.db") -> None:
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tickets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticket_code TEXT UNIQUE,
                    user_id INTEGER NOT NULL,
                    username TEXT,
                    first_name TEXT,
                    status TEXT NOT NULL DEFAULT 'open',
                    description TEXT DEFAULT '',
                    app_version TEXT DEFAULT '',
                    device_info TEXT DEFAULT '',
                    android_version TEXT DEFAULT '',
                    ai_analysis TEXT DEFAULT '',
                    ai_solution TEXT DEFAULT '',
                    escalated INTEGER NOT NULL DEFAULT 0,
                    admin_forwarded_msg_id INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS attachments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticket_id INTEGER NOT NULL,
                    file_id TEXT NOT NULL,
                    file_type TEXT NOT NULL,
                    file_name TEXT DEFAULT '',
                    caption TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (ticket_id) REFERENCES tickets(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticket_id INTEGER NOT NULL,
                    sender TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (ticket_id) REFERENCES tickets(id) ON DELETE CASCADE
                );
                """
            )

    def create_ticket(
        self,
        user_id: int,
        username: Optional[str],
        first_name: Optional[str],
        description: str = "",
        app_version: str = "",
        device_info: str = "",
        android_version: str = "",
    ) -> dict[str, Any]:
        """Create a new support ticket and return it."""
        now = _utc_now()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO tickets (
                    user_id, username, first_name, status, description,
                    app_version, device_info, android_version, created_at, updated_at
                ) VALUES (?, ?, ?, 'open', ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    username or "",
                    first_name or "",
                    description,
                    app_version,
                    device_info,
                    android_version,
                    now,
                    now,
                ),
            )
            ticket_id = cursor.lastrowid
            ticket_code = f"MH-{ticket_id:04d}"
            conn.execute(
                "UPDATE tickets SET ticket_code = ? WHERE id = ?",
                (ticket_code, ticket_id),
            )
            row = conn.execute(
                "SELECT * FROM tickets WHERE id = ?", (ticket_id,)
            ).fetchone()
            return dict(row)

    def get_ticket_by_id(self, ticket_id: int) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tickets WHERE id = ?", (ticket_id,)
            ).fetchone()
            return dict(row) if row else None

    def get_ticket_by_code(self, ticket_code: str) -> Optional[dict[str, Any]]:
        code = ticket_code.strip().upper()
        if not code.startswith("MH-") and code.isdigit():
            code = f"MH-{int(code):04d}"
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tickets WHERE ticket_code = ?", (code,)
            ).fetchone()
            return dict(row) if row else None

    def get_active_ticket_for_user(self, user_id: int) -> Optional[dict[str, Any]]:
        """Return the most recent non-resolved ticket for a user."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM tickets
                WHERE user_id = ? AND status != 'resolved'
                ORDER BY id DESC LIMIT 1
                """,
                (user_id,),
            ).fetchone()
            return dict(row) if row else None

    def get_user_tickets(self, user_id: int, limit: int = 10) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM tickets
                WHERE user_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_ticket_by_admin_msg_id(self, msg_id: int) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tickets WHERE admin_forwarded_msg_id = ?",
                (msg_id,),
            ).fetchone()
            return dict(row) if row else None

    def update_ticket(self, ticket_id: int, **fields: Any) -> Optional[dict[str, Any]]:
        if not fields:
            return self.get_ticket_by_id(ticket_id)
        allowed = {
            "status",
            "description",
            "app_version",
            "device_info",
            "android_version",
            "ai_analysis",
            "ai_solution",
            "escalated",
            "admin_forwarded_msg_id",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return self.get_ticket_by_id(ticket_id)
        updates["updated_at"] = _utc_now()
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [ticket_id]
        with self._connect() as conn:
            conn.execute(f"UPDATE tickets SET {set_clause} WHERE id = ?", values)
            row = conn.execute(
                "SELECT * FROM tickets WHERE id = ?", (ticket_id,)
            ).fetchone()
            return dict(row) if row else None

    def add_attachment(
        self,
        ticket_id: int,
        file_id: str,
        file_type: str,
        file_name: str = "",
        caption: str = "",
    ) -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO attachments (ticket_id, file_id, file_type, file_name, caption, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (ticket_id, file_id, file_type, file_name, caption, now),
            )
            conn.execute(
                "UPDATE tickets SET updated_at = ? WHERE id = ?", (now, ticket_id)
            )

    def get_attachments(self, ticket_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM attachments WHERE ticket_id = ? ORDER BY id ASC",
                (ticket_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_message(self, ticket_id: int, sender: str, content: str) -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO messages (ticket_id, sender, content, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (ticket_id, sender, content, now),
            )
            conn.execute(
                "UPDATE tickets SET updated_at = ? WHERE id = ?", (now, ticket_id)
            )

    def get_messages(self, ticket_id: int, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM messages
                WHERE ticket_id = ?
                ORDER BY id ASC LIMIT ?
                """,
                (ticket_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_pending_tickets(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM tickets
                WHERE status != 'resolved'
                ORDER BY escalated DESC, id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_stats(self) -> dict[str, int]:
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
            resolved = conn.execute(
                "SELECT COUNT(*) FROM tickets WHERE status = 'resolved'"
            ).fetchone()[0]
            escalated = conn.execute(
                "SELECT COUNT(*) FROM tickets WHERE status = 'escalated'"
            ).fetchone()[0]
            pending = total - resolved
            return {
                "total": total,
                "resolved": resolved,
                "pending": pending,
                "escalated": escalated,
            }
