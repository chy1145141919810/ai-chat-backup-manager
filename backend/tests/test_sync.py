from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

from app.adapters import AdapterRegistry, default_registry
from app.adapters.base import AdapterNotReadyError
from app.config import ConfigStore, SourceConfig
from app.db import repository
from app.services.sync import effective_paths, sync_providers


@pytest.fixture
def run(conn: sqlite3.Connection, registry: AdapterRegistry, store: ConfigStore):
    return lambda: sync_providers(conn, registry, store, ["mock"])[0]


def rows(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        row["external_id"]: row["source_missing"]
        for row in conn.execute("SELECT external_id, source_missing FROM conversations")
    }


def test_repeated_sync_creates_no_duplicates(conn: sqlite3.Connection, run) -> None:
    first = run()
    assert (first["status"], first["seen"], first["created"]) == ("success", 2, 2)
    messages = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    second = run()
    assert (second["created"], second["updated"], second["unchanged"]) == (0, 0, 2)
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == messages
    assert len(rows(conn)) == 2


def test_credential_files_are_never_archived(conn: sqlite3.Connection, run) -> None:
    run()
    assert "must-never-be-read" not in rows(conn)
    names = [row["filename"] for row in conn.execute("SELECT filename FROM attachments")]
    assert names == ["schema.sql"]


def test_deleted_source_is_only_flagged(conn: sqlite3.Connection, run, source: Path) -> None:
    run()
    before = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    (source / "react-hook.json").unlink()
    result = run()
    assert (result["status"], result["marked_missing"]) == ("success", 1)
    assert rows(conn) == {"synthetic-001": 0, "synthetic-002": 1}
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == before


def test_incomplete_scans_flag_nothing(
    conn: sqlite3.Connection, run, source: Path, store: ConfigStore, tmp_path: Path
) -> None:
    run()
    (source / "react-hook.json").write_text("{ broken", encoding="utf-8")
    assert run()["status"] == "partial"
    (source / "react-hook.json").unlink()
    store.update_sources({"mock": SourceConfig(paths=[source, tmp_path / "unplugged"])})
    assert run()["status"] == "partial"
    store.update_sources({"mock": SourceConfig(paths=[tmp_path / "unplugged"])})
    assert run()["status"] == "skipped"
    assert set(rows(conn).values()) == {0}


def test_old_files_in_a_newly_added_path_are_archived(
    conn: sqlite3.Connection, run, source: Path, store: ConfigStore, tmp_path: Path
) -> None:
    run()
    extra = tmp_path / "extra"
    extra.mkdir()
    old = extra / "old.json"
    text = (source / "react-hook.json").read_text(encoding="utf-8")
    old.write_text(text.replace("synthetic-002", "synthetic-003"), encoding="utf-8")
    os.utime(old, (1, 1))
    store.update_sources({"mock": SourceConfig(paths=[source, extra])})
    result = run()
    assert (result["status"], result["created"]) == ("success", 1)
    assert "synthetic-003" in rows(conn)


def test_adapter_failure_is_recorded(
    conn: sqlite3.Connection, run, registry: AdapterRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    run()

    def explode(*_: object) -> None:
        raise RuntimeError("cannot open /home/alice/data")

    monkeypatch.setattr(registry.get("mock"), "scan_incremental", explode)
    result = run()
    assert result["status"] == "failed"
    assert result["detail"] == "RuntimeError: cannot open [REDACTED_PATH]"
    assert set(rows(conn).values()) == {0}
    assert repository.last_successful_sync(conn, "mock") is not None


def test_absent_and_disabled_sources_are_skipped(
    conn: sqlite3.Connection, registry: AdapterRegistry, store: ConfigStore
) -> None:
    store.update_sources({"mock": SourceConfig(enabled=False)})
    results = sync_providers(conn, registry, store)
    assert {r["provider"]: r["status"] for r in results} == dict.fromkeys(
        ("claude", "chatgpt", "gemini", "mock"), "skipped"
    )
    assert results[0]["detail"] == "No source directory found"


@pytest.mark.parametrize("provider", ["claude", "chatgpt", "gemini"])
def test_a_wrong_path_is_reported_instead_of_flagging_everything(
    conn: sqlite3.Connection,
    registry: AdapterRegistry,
    store: ConfigStore,
    tmp_path: Path,
    provider: str,
) -> None:
    store.update_sources({provider: SourceConfig(paths=[tmp_path])})
    result = sync_providers(conn, registry, store, [provider])[0]
    assert (result["status"], result["warnings"]) == ("partial", 1)


def test_the_same_directory_is_read_only_once(tmp_path: Path, registry: AdapterRegistry) -> None:
    folder = tmp_path / "data"
    folder.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(folder, target_is_directory=True)
    except OSError:
        link = folder / ".." / "data"  # creating links needs a privilege on Windows
    source = SourceConfig(paths=[folder, link])
    assert len(source.paths) == 2
    assert effective_paths(registry.get("claude"), source) == [folder]


def test_exports_are_not_supported_yet(registry: AdapterRegistry, tmp_path: Path) -> None:
    for provider in ("claude", "chatgpt", "gemini"):
        with pytest.raises(AdapterNotReadyError):
            registry.get(provider).parse_web_export(tmp_path)


def test_mock_adapter_is_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    assert default_registry().ids() == ["claude", "chatgpt", "gemini"]
    monkeypatch.setenv("AI_CHAT_ENABLE_MOCK", "1")
    assert "mock" in default_registry()
