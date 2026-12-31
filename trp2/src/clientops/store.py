"""Small SQLite event store for local development and deterministic tests."""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from clientops.domain import CaseEvent, EventType


class EventStore:
    def __init__(self, path: str | None = None):
        self.path = path or os.getenv("CLIENTOPS_DB_PATH", "clientops.db")
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS case_events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    case_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE
                )
            """)
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_case_events_case ON case_events(case_id, sequence)"
            )

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def append(self, event: CaseEvent) -> bool:
        """Append once; reject reuse of an idempotency key for a different payload."""
        payload = json.dumps(event.payload, sort_keys=True)
        with self._connect() as db:
            try:
                db.execute(
                    """INSERT INTO case_events
                    (event_id, case_id, event_type, occurred_at, payload, idempotency_key)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                    (event.event_id, event.case_id, event.event_type.value,
                     event.occurred_at, payload, event.idempotency_key),
                )
                return True
            except sqlite3.IntegrityError:
                existing = db.execute(
                    "SELECT case_id, event_type, payload FROM case_events WHERE idempotency_key=?",
                    (event.idempotency_key,),
                ).fetchone()
                if existing is None:
                    raise
                if (
                    existing["case_id"] != event.case_id
                    or existing["event_type"] != event.event_type.value
                    or existing["payload"] != payload
                ):
                    raise ValueError("idempotency_key_reused_for_different_command")
                return False

    def list_events(self, case_id: str) -> list[CaseEvent]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM case_events WHERE case_id=? ORDER BY sequence", (case_id,)
            ).fetchall()
        return [
            CaseEvent(
                event_id=row["event_id"],
                case_id=row["case_id"],
                event_type=EventType(row["event_type"]),
                occurred_at=row["occurred_at"],
                payload=json.loads(row["payload"]),
                idempotency_key=row["idempotency_key"],
            )
            for row in rows
        ]
