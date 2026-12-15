import hashlib
import secrets
import time
from pathlib import Path

from app.db.database import connection, transaction

TICKET_SECONDS = 90
SESSION_SECONDS = 12 * 60 * 60
COOKIE_NAME = "marketing_ai_session"


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def csrf_token(session: str) -> str:
    return _digest(f"csrf:{session}")


class Sessions:
    def __init__(self, database: Path) -> None:
        self.database = database

    def issue_ticket(self) -> str:
        ticket = secrets.token_urlsafe(32)
        now = int(time.time())
        with transaction(self.database) as db:
            db.execute("DELETE FROM browser_tickets WHERE expires_at <= ?", (now,))
            db.execute("DELETE FROM browser_sessions WHERE expires_at <= ?", (now,))
            db.execute("INSERT INTO browser_tickets VALUES (?, ?)", (_digest(ticket), now + TICKET_SECONDS))
        return ticket

    def exchange(self, ticket: str) -> str | None:
        now = int(time.time())
        session = secrets.token_urlsafe(32)
        with transaction(self.database) as db:
            consumed = db.execute(
                "DELETE FROM browser_tickets WHERE digest = ? AND expires_at > ?",
                (_digest(ticket), now),
            ).rowcount
            if consumed != 1:
                return None
            db.execute("INSERT INTO browser_sessions VALUES (?, ?)", (_digest(session), now + SESSION_SECONDS))
        return session

    def valid(self, session: str) -> bool:
        with connection(self.database) as db:
            return db.execute(
                "SELECT 1 FROM browser_sessions WHERE digest = ? AND expires_at > ?",
                (_digest(session), int(time.time())),
            ).fetchone() is not None

    def revoke(self, session: str) -> None:
        with transaction(self.database) as db:
            db.execute("DELETE FROM browser_sessions WHERE digest = ?", (_digest(session),))
