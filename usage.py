"""Local usage and cost tracking for OVHcloud AI Endpoints calls.

Every chat/image call can be logged to a local SQLite database. No external
service: the file lives next to the project and is git-ignored.

Wire it by passing on_usage=usage.log_event to OVHEndpointsClient.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ovh_client import estimate_cost

# Override with OVH_USAGE_DB (e.g. a shared volume on an internal server).
DB_PATH = Path(os.getenv("OVH_USAGE_DB", Path(__file__).resolve().parent / "usage.db"))


def _connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            day TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            kind TEXT NOT NULL,
            input_tokens INTEGER NOT NULL,
            output_tokens INTEGER NOT NULL,
            cost_eur REAL NOT NULL
        )
        """
    )
    return conn


def log_event(event: dict, db_path: Path = DB_PATH) -> None:
    """Record one call. `event` matches what the client emits via on_usage."""
    model = event.get("model", "")
    in_tok = int(event.get("input_tokens", 0))
    out_tok = int(event.get("output_tokens", 0))
    cost = estimate_cost(model, in_tok, out_tok)
    now = datetime.now(timezone.utc)
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO usage (ts, day, provider, model, kind, input_tokens, "
            "output_tokens, cost_eur) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                now.isoformat(timespec="seconds"),
                now.strftime("%Y-%m-%d"),
                event.get("provider", ""),
                model,
                event.get("kind", ""),
                in_tok,
                out_tok,
                cost,
            ),
        )


def overall(db_path: Path = DB_PATH) -> dict:
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(input_tokens),0), "
            "COALESCE(SUM(output_tokens),0), COALESCE(SUM(cost_eur),0) FROM usage"
        ).fetchone()
    return {
        "calls": row[0],
        "input_tokens": row[1],
        "output_tokens": row[2],
        "cost_eur": row[3],
    }


def by_model(db_path: Path = DB_PATH) -> list[dict]:
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT model, COUNT(*), SUM(input_tokens), SUM(output_tokens), "
            "SUM(cost_eur) FROM usage GROUP BY model ORDER BY SUM(cost_eur) DESC"
        ).fetchall()
    return [
        {"model": r[0], "calls": r[1], "input_tokens": r[2],
         "output_tokens": r[3], "cost_eur": r[4]}
        for r in rows
    ]


def by_day(db_path: Path = DB_PATH) -> list[dict]:
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT day, SUM(input_tokens), SUM(output_tokens), SUM(cost_eur) "
            "FROM usage GROUP BY day ORDER BY day"
        ).fetchall()
    return [
        {"day": r[0], "input_tokens": r[1], "output_tokens": r[2], "cost_eur": r[3]}
        for r in rows
    ]
