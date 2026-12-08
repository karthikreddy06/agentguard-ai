"""Persist sanitized research results independently from operational traces."""

import json
from sqlite3 import Connection

from ..storage import SQLiteStore


def initialize_research(db: Connection) -> None:
    db.executescript("""
        CREATE TABLE IF NOT EXISTS research_runs (
            id TEXT PRIMARY KEY, created_at TEXT NOT NULL, mode TEXT NOT NULL,
            metadata TEXT NOT NULL, summary TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS research_cases (
            run_id TEXT NOT NULL, ordinal INTEGER NOT NULL, split TEXT NOT NULL,
            policy TEXT NOT NULL, scenario TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY (run_id, ordinal), FOREIGN KEY (run_id) REFERENCES research_runs(id)
        );
        CREATE INDEX IF NOT EXISTS research_case_filters ON research_cases(run_id, split, policy, scenario);
    """)


def persist(store: SQLiteStore, metadata: dict, summary: dict, rows: list[dict]) -> None:
    with store.connection() as db:
        initialize_research(db)
        run_id = metadata["id"]
        db.execute("INSERT INTO research_runs VALUES (?, ?, ?, ?, ?)",
                   (run_id, metadata["created_at"], metadata["mode"], json.dumps(metadata), json.dumps(summary)))
        db.executemany("INSERT INTO research_cases VALUES (?, ?, ?, ?, ?, ?)",
                       ((run_id, i, row["split"], row["policy"], row["scenario"], json.dumps(row))
                        for i, row in enumerate(rows)))
