"""Local, transactional recovery snapshots for the workbench."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024


def default_workspace_path() -> Path:
    """Keep recovery data outside the source tree and release files."""
    override = os.environ.get("TRUSTDOC_WORKSPACE_PATH")
    if override:
        return Path(override)
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "state")
    return root / "TrustDocAI" / "workspace.sqlite3"


class WorkspaceConflict(Exception):
    """A different tab saved a newer revision."""


class WorkspaceStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_workspace_path()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10)
        connection.execute(
            "CREATE TABLE IF NOT EXISTS snapshots "
            "(revision INTEGER PRIMARY KEY, saved_at TEXT NOT NULL, "
            "payload TEXT NOT NULL)"
        )
        connection.execute("PRAGMA secure_delete = ON")
        connection.commit()
        return connection

    def load(self, revision: int | None = None) -> dict[str, Any]:
        if not self.path.exists():
            return {"revision": 0, "snapshot": None, "history": []}
        with closing(self._connect()) as connection, connection:
            history = connection.execute(
                "SELECT revision, saved_at FROM snapshots ORDER BY revision DESC"
            ).fetchall()
            if not history:
                return {"revision": 0, "snapshot": None, "history": []}
            selected = revision if revision is not None else history[0][0]
            row = connection.execute(
                "SELECT payload FROM snapshots WHERE revision = ?", (selected,)
            ).fetchone()
            if row is None:
                raise KeyError(selected)
            return {
                "revision": history[0][0],
                "selected_revision": selected,
                "snapshot": json.loads(row[0]),
                "history": [{"revision": r, "saved_at": t} for r, t in history],
            }

    def save(self, expected: int, snapshot: dict[str, Any]) -> dict[str, Any]:
        payload = json.dumps(snapshot, ensure_ascii=False, allow_nan=False)
        if len(payload.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
            raise ValueError("Workspace snapshot is too large.")
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            current = connection.execute(
                "SELECT COALESCE(MAX(revision), 0) FROM snapshots"
            ).fetchone()[0]
            if current != expected:
                raise WorkspaceConflict
            revision = current + 1
            connection.execute(
                "INSERT INTO snapshots VALUES (?, ?, ?)",
                (revision, datetime.now(UTC).isoformat(), payload),
            )
            connection.execute(
                "DELETE FROM snapshots WHERE revision < ?", (revision - 4,)
            )
            history = connection.execute(
                "SELECT revision, saved_at FROM snapshots ORDER BY revision DESC"
            ).fetchall()
        return {
            "revision": revision,
            "history": [{"revision": r, "saved_at": t} for r, t in history],
        }

    def clear(self, expected: int) -> dict[str, Any]:
        """Remove all recovery history and retain an empty revision as a tombstone."""
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            current = connection.execute(
                "SELECT COALESCE(MAX(revision), 0) FROM snapshots"
            ).fetchone()[0]
            if current != expected:
                raise WorkspaceConflict
            revision = current + 1
            saved_at = datetime.now(UTC).isoformat()
            connection.execute("DELETE FROM snapshots")
            connection.execute(
                "INSERT INTO snapshots VALUES (?, ?, ?)",
                (revision, saved_at, '{"version":1,"documents":[]}'),
            )
        return {
            "revision": revision,
            "history": [{"revision": revision, "saved_at": saved_at}],
        }
