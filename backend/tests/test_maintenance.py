from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from app import cli
from app.adapters.base import CanonicalConversation
from app.db import connect, open_database, repository, transaction
from app.services.maintenance import MaintenanceError, snapshot_vault, verify_vault


@pytest.fixture
def vault(tmp_path: Path, conversation: CanonicalConversation) -> Path:
    path = tmp_path / "保险库 #1 %20" / "vault.db"
    with closing(open_database(path)) as conn, transaction(conn):
        repository.upsert_conversation(conn, conversation, provider="mock")
    return path


def contents(path: Path) -> list[tuple]:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("SELECT id, content FROM messages ORDER BY id").fetchall()


# --- verify ---------------------------------------------------------------------------


def test_healthy_vault(vault: Path, conversation: CanonicalConversation) -> None:
    before = vault.read_bytes()
    health = verify_vault(vault)
    assert (health.healthy, health.problems) == (True, [])
    assert health.conversations == 1
    assert health.messages == health.indexed_messages == len(conversation.messages)
    assert vault.read_bytes() == before


def test_messages_missing_from_the_index(vault: Path) -> None:
    with closing(connect(vault)) as conn:
        conn.execute("DROP TRIGGER messages_fts_insert")
        conn.execute(
            "INSERT INTO messages (conversation_id, external_id, seq, role, content, content_hash) "
            "VALUES (1, 'unindexed', 99, 'user', 'text', 'x')"
        )
    health = verify_vault(vault)
    assert not health.healthy
    assert "1 missing from the index" in health.problems[-1]


def test_damaged_vault(vault: Path) -> None:
    data = bytearray(vault.read_bytes())
    data[4096 * 3 : 4096 * 6] = b"\xff" * (4096 * 3)
    vault.write_bytes(data)
    assert not verify_vault(vault).healthy
    vault.write_bytes(b"something else entirely" * 100)
    assert "cannot be read" in verify_vault(vault).problems[0]


def test_other_schema_versions(vault: Path) -> None:
    for version, expected in ((2, "out of date"), (999, "newer")):
        with closing(connect(vault)) as conn:
            conn.execute(f"PRAGMA user_version = {version}")
        assert expected in verify_vault(vault).problems[0]


# --- snapshot -------------------------------------------------------------------------


def test_snapshot_of_a_vault_in_use(vault: Path, tmp_path: Path) -> None:
    with closing(connect(vault)) as conn:
        conn.execute("PRAGMA wal_autocheckpoint = 0")
        conn.execute("UPDATE messages SET content = 'only in the WAL' WHERE id = 1")
        assert (vault.parent / "vault.db-wal").stat().st_size > 0
        # An unfinished transaction neither blocks the copy nor gets into it.
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE messages SET content = 'unfinished' WHERE id = 2")
        copy = snapshot_vault(vault, tmp_path / "copy.db")
        conn.execute("ROLLBACK")
        assert contents(copy) == contents(vault)
    assert contents(copy)[0][1] == "only in the WAL"
    assert copy.read_bytes()[18:20] == b"\x01\x01"  # not in WAL mode
    assert not [file for file in tmp_path.iterdir() if file.name.startswith((".snap", "copy.db-"))]
    assert verify_vault(copy).healthy
    with closing(open_database(copy)) as conn:  # it works as a vault
        assert repository.vault_stats(conn)["total_conversations"] == 1


def test_snapshot_into_a_folder(vault: Path, tmp_path: Path) -> None:
    now = datetime(2026, 1, 2, 3, 4, 5)
    folder = tmp_path / "backups"
    folder.mkdir()
    assert snapshot_vault(vault, folder, now=now) == folder / "vault-20260102-030405.db"
    with pytest.raises(MaintenanceError, match="already exists"):
        snapshot_vault(vault, folder, now=now)


def test_snapshot_never_overwrites(vault: Path, tmp_path: Path) -> None:
    before = vault.read_bytes()
    with pytest.raises(MaintenanceError, match="already exists"):
        snapshot_vault(vault, vault)
    assert vault.read_bytes() == before
    with pytest.raises(MaintenanceError, match="does not exist"):
        snapshot_vault(vault, tmp_path / "unplugged" / "copy.db")
    assert not (tmp_path / "unplugged").exists()


def test_snapshot_of_a_damaged_vault_leaves_nothing(vault: Path, tmp_path: Path) -> None:
    vault.write_bytes(b"something else entirely" * 100)
    folder = tmp_path / "backups"
    folder.mkdir()
    with pytest.raises(MaintenanceError, match="failed"):
        snapshot_vault(vault, folder)
    assert list(folder.iterdir()) == []


# --- CLI ------------------------------------------------------------------------------


def test_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, vault: Path) -> None:
    def run(*arguments: str):
        return CliRunner().invoke(cli.cli, list(arguments))

    missing = run("verify")
    assert isinstance(missing.exception, MaintenanceError)
    assert not (tmp_path / "test-vault").exists()

    monkeypatch.setenv("AI_CHAT_VAULT_DIR", str(vault.parent))
    result = run("verify")
    assert (result.exit_code, "healthy" in result.output) == (0, True)
    copy = tmp_path / "copy.db"
    assert run("snapshot", str(copy)).exit_code == 0
    assert run("verify", str(copy)).exit_code == 0
    copy.write_bytes(b"something else entirely" * 100)
    result = run("verify", str(copy))
    assert (result.exit_code, "PROBLEMS FOUND" in result.output) == (1, True)


def test_expected_errors_have_no_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["ai-chat-backup", "verify"])
    with pytest.raises(SystemExit) as caught:
        cli.main()
    assert caught.value.code == 1
    assert "No vault found" in capsys.readouterr().err
