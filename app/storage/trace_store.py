from __future__ import annotations

import sqlite3
from pathlib import Path

from app.domain.models import RepairTrace


class SQLiteTraceRepository:
    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS repair_traces (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_trace_updated "
                "ON repair_traces(updated_at DESC)"
            )

    def save(self, trace: RepairTrace) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO repair_traces(id, created_at, updated_at, status, payload)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    updated_at = excluded.updated_at,
                    status = excluded.status,
                    payload = excluded.payload
                """,
                (
                    trace.id,
                    trace.created_at.isoformat(),
                    trace.updated_at.isoformat(),
                    trace.status.value,
                    trace.model_dump_json(),
                ),
            )

    def get(self, trace_id: str) -> RepairTrace | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT payload FROM repair_traces WHERE id = ?", (trace_id,)
            ).fetchone()
        return RepairTrace.model_validate_json(row["payload"]) if row else None

    def list(self, limit: int = 50) -> list[RepairTrace]:
        safe_limit = max(1, min(limit, 200))
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM repair_traces ORDER BY updated_at DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
        return [RepairTrace.model_validate_json(row["payload"]) for row in rows]
