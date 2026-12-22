"""Remember which flags were already reviewed, in data/analysis.db.

Kept in its own file so the transactions database stays untouched by analysis.
"""

import sqlite3
from datetime import datetime
from pathlib import Path

from .data import ROOT

REVIEW_DB = ROOT / "data" / "analysis.db"
VERDICTS = ("ok", "fraud", "watch")


def _connect(path: Path = REVIEW_DB) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS reviews ("
        " flag_id TEXT PRIMARY KEY, verdict TEXT NOT NULL, note TEXT, reviewed_at TEXT NOT NULL)"
    )
    return conn


def load(path: Path = REVIEW_DB) -> dict[str, tuple[str, str]]:
    if not Path(path).exists():
        return {}
    conn = _connect(path)
    rows = conn.execute("SELECT flag_id, verdict, COALESCE(note, '') FROM reviews").fetchall()
    conn.close()
    return {r[0]: (r[1], r[2]) for r in rows}


def mark(flag_ids: list[str], verdict: str, note: str = "", path: Path = REVIEW_DB) -> None:
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {VERDICTS}")
    conn = _connect(path)
    now = datetime.now().isoformat(timespec="seconds")
    conn.executemany(
        "INSERT INTO reviews VALUES (?, ?, ?, ?) ON CONFLICT(flag_id) DO UPDATE SET"
        " verdict=excluded.verdict, note=excluded.note, reviewed_at=excluded.reviewed_at",
        [(f, verdict, note, now) for f in flag_ids],
    )
    conn.commit()
    conn.close()
