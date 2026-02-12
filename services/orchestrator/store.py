from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                data TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY,
                data TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def _save_row(db_path: Path, table: str, row_id: str, data: dict[str, Any], updated_at: str) -> None:
    payload = json.dumps(data)
    with _connect(db_path) as conn:
        conn.execute(
            f"""
            INSERT INTO {table} (id, data, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                data = excluded.data,
                updated_at = excluded.updated_at
            """,
            (row_id, payload, updated_at),
        )
        conn.commit()


def _get_row(db_path: Path, table: str, row_id: str) -> dict[str, Any] | None:
    with _connect(db_path) as conn:
        row = conn.execute(f"SELECT data FROM {table} WHERE id = ?", (row_id,)).fetchone()
    if row is None:
        return None
    return json.loads(row["data"])


def save_project(db_path: Path, project: dict[str, Any], updated_at: str) -> None:
    _save_row(db_path, "projects", project["project_id"], project, updated_at)


def get_project(db_path: Path, project_id: str) -> dict[str, Any] | None:
    return _get_row(db_path, "projects", project_id)


def save_run(db_path: Path, run: dict[str, Any], updated_at: str) -> None:
    _save_row(db_path, "runs", run["run_id"], run, updated_at)


def get_run(db_path: Path, run_id: str) -> dict[str, Any] | None:
    return _get_row(db_path, "runs", run_id)
