from pathlib import Path

import pytest

from ask_document.workspace_store import WorkspaceConflict, WorkspaceStore


def test_recovery_survives_reopening_and_retains_five_points(tmp_path: Path) -> None:
    path = tmp_path / "workspace.sqlite3"
    store = WorkspaceStore(path)
    assert store.load()["snapshot"] is None
    for revision in range(7):
        store.save(revision, {"version": 1, "documents": [], "note": str(revision)})
    reopened = WorkspaceStore(path)
    latest = reopened.load()
    assert latest["revision"] == 7
    assert latest["snapshot"]["note"] == "6"
    assert [item["revision"] for item in latest["history"]] == [7, 6, 5, 4, 3]
    assert reopened.load(3)["snapshot"]["note"] == "2"
    with pytest.raises(KeyError):
        reopened.load(2)
    with pytest.raises(WorkspaceConflict):
        reopened.save(6, {"version": 1, "documents": []})


def test_clear_removes_history_and_rejects_stale_writers(tmp_path: Path) -> None:
    store = WorkspaceStore(tmp_path / "workspace.sqlite3")
    store.save(0, {"version": 1, "documents": [], "note": "private"})
    assert store.clear(1)["revision"] == 2
    assert store.load()["snapshot"] == {"version": 1, "documents": []}
    with pytest.raises(KeyError):
        store.load(1)
    with pytest.raises(WorkspaceConflict):
        store.save(1, {"version": 1, "documents": []})
