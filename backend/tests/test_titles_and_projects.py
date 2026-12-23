"""Titles that applications keep apart from the content, and exports of Claude projects."""

from __future__ import annotations

import json
import os
import sqlite3
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.adapters import AdapterRegistry
from app.adapters.base import CanonicalConversation, ScanWarning
from app.adapters.exports import ExportError, ExportFile
from app.config import SourceConfig
from app.db import repository
from app.services.importer import detect_provider, import_web_export
from app.services.sync import sync_providers

THREAD = "00000000-0000-4000-8000-0000000000e1"
SESSION = "00000000-0000-4000-8000-0000000000e2"


def sync(conn, registry, store, provider: str, root: Path) -> dict:
    store.update_sources({provider: SourceConfig(paths=[root])})
    [run] = sync_providers(conn, registry, store, [provider])
    assert run["status"] == "success", run["detail"]
    return run


def title(conn: sqlite3.Connection, external_id: str) -> str | None:
    return conn.execute(
        "SELECT title FROM conversations WHERE external_id = ?", (external_id,)
    ).fetchone()[0]


def age(*paths: Path) -> None:
    """Make files look older than any sync."""
    for path in paths:
        os.utime(path, (1_700_000_000, 1_700_000_000))


def messages(conn: sqlite3.Connection) -> list[tuple]:
    return [tuple(row) for row in conn.execute("SELECT * FROM messages ORDER BY id")]


# --- Codex ----------------------------------------------------------------------------


@pytest.fixture
def codex(tmp_path: Path) -> Path:
    root = tmp_path / "codex"
    file = root / "sessions" / f"rollout-2026-01-01T00-00-00-{THREAD}.jsonl"
    file.parent.mkdir(parents=True)
    content = [{"type": "input_text", "text": "First prompt"}]
    payload = {"type": "message", "role": "user", "content": content}
    file.write_text(json.dumps({"type": "response_item", "payload": payload}), encoding="utf-8")
    age(file)
    return root


def state(root: Path, *columns: str, **values: str | None) -> None:
    path = root / "state_5.sqlite"
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(path)
    names = ["id", *columns]
    conn.execute(f"CREATE TABLE threads ({', '.join(names)})")
    conn.execute(
        f"INSERT INTO threads VALUES ({', '.join('?' * len(names))})",  # noqa: S608
        [THREAD, *(values.get(name) for name in columns)],
    )
    conn.commit()
    conn.close()


ALL = ("name", "title", "first_user_message")


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"name": "Name", "title": "Title", "first_user_message": "First"}, "Name"),
        ({"name": "  ", "title": "Title", "first_user_message": "First"}, "Title"),
        ({"first_user_message": "First"}, "First"),
        ({}, "First prompt"),
    ],
)
def test_codex_title_priority(conn, registry, store, codex, values, expected) -> None:
    state(codex, *ALL, **values)
    sync(conn, registry, store, "chatgpt", codex)
    assert title(conn, THREAD) == expected


def test_codex_renames_arrive_without_reading_the_rollout(
    conn, registry, store, codex, monkeypatch: pytest.MonkeyPatch
) -> None:
    state(codex, "title", title="Old title")  # a database without the `name` column
    sync(conn, registry, store, "chatgpt", codex)
    assert title(conn, THREAD) == "Old title"
    before = messages(conn)

    with monkeypatch.context() as patch:
        patch.setattr("app.adapters.chatgpt._parse", lambda *_: pytest.fail("parsed"))
        state(codex, *ALL, name="Given name", title="Old title")
        run = sync(conn, registry, store, "chatgpt", codex)
        assert (run["updated"], run["unchanged"]) == (1, 0)
        assert title(conn, THREAD) == "Given name"
        run = sync(conn, registry, store, "chatgpt", codex)
        assert (run["updated"], run["unchanged"]) == (0, 1)
        # Without the database, the title that is known stays.
        (codex / "state_5.sqlite").unlink()
        sync(conn, registry, store, "chatgpt", codex)
        assert title(conn, THREAD) == "Given name"
    assert messages(conn) == before

    # Renamed back while the file is touched: the first hash must not count as unchanged.
    state(codex, "title", title="Old title")
    future = datetime.now(UTC).timestamp() + 60
    os.utime(next(codex.rglob("*.jsonl")), (future, future))
    sync(conn, registry, store, "chatgpt", codex)
    assert title(conn, THREAD) == "Old title"


# --- Claude Code ----------------------------------------------------------------------


@pytest.fixture
def claude(tmp_path: Path) -> Path:
    root = tmp_path / "claude"
    write_session(root)
    return root


def write_session(root: Path, *titles: str) -> Path:
    file = root / "projects" / "demo" / f"{SESSION}.jsonl"
    file.parent.mkdir(parents=True, exist_ok=True)
    records: list[dict] = [{"type": "user", "uuid": "u", "message": {"content": "First prompt"}}]
    records += [{"type": "custom-title", "customTitle": t, "sessionId": SESSION} for t in titles]
    file.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    age(file)
    return file


def write_title(root: Path, content: str) -> Path:
    file = root / "projects" / "demo" / SESSION / "custom-title.json"
    file.parent.mkdir(exist_ok=True)
    file.write_text(content, encoding="utf-8")
    return file


def test_claude_title_priority(conn, registry, store, claude) -> None:
    write_session(claude, "First name", "Last name", " ")
    sync(conn, registry, store, "claude", claude)
    assert title(conn, SESSION) == "Last name"
    write_title(claude, '{"customTitle": "Name in the file", "by": "user"}')
    sync(conn, registry, store, "claude", claude)
    assert title(conn, SESSION) == "Name in the file"


@pytest.mark.parametrize("content", ["", "{", "[]", '{"customTitle": 1}', '{"customTitle": " "}'])
def test_unusable_title_files_are_ignored(conn, registry, store, claude, content) -> None:
    write_title(claude, content)
    sync(conn, registry, store, "claude", claude)
    assert title(conn, SESSION) == "First prompt"


def test_old_title_files_are_found_without_reading_the_session(
    conn, registry, store, claude, monkeypatch: pytest.MonkeyPatch
) -> None:
    sync(conn, registry, store, "claude", claude)
    age(write_title(claude, '{"customTitle": "Given long ago"}'))
    monkeypatch.setattr("app.adapters.claude._parse", lambda *_: pytest.fail("parsed"))
    assert sync(conn, registry, store, "claude", claude)["updated"] == 1
    assert title(conn, SESSION) == "Given long ago"


def test_archived_sessions_are_read_once_more_after_the_upgrade(
    conn, registry, store, claude
) -> None:
    sync(conn, registry, store, "claude", claude)
    before = messages(conn)
    # The state an earlier version left behind: it did not know this kind of record.
    write_session(claude, "Given long ago")
    assert sync(conn, registry, store, "claude", claude)["unchanged"] == 1
    assert title(conn, SESSION) == "First prompt"
    migration = Path(repository.__file__).parent / "migrations" / "0005_read_claude_titles.sql"
    conn.executescript(migration.read_text(encoding="utf-8"))

    assert sync(conn, registry, store, "claude", claude)["updated"] == 1
    assert title(conn, SESSION) == "Given long ago"
    assert messages(conn) == before
    assert sync(conn, registry, store, "claude", claude)["unchanged"] == 1


# --- Claude projects ------------------------------------------------------------------

START = datetime(2026, 3, 1, 12, tzinfo=UTC)
PREFIX = "claude_code_cloud/channels/"


def message(number: int, root: int | None, channel: str = "p1", **fields: object) -> dict:
    return {
        "message_id": f"m{number}",
        "channel_id": channel,
        "thread_root_message_id": None if root is None else f"m{root}",
        "in_timeline": root in (None, number),
        "author_account_uuid": None,
        "author_agent_id": None,
        "author_routine_id": None,
        "text": f"Text {number}",
        "notice": None,
        "created_at": (START + timedelta(minutes=number)).isoformat(),
        "edited_at": None,
        "attachments": [],
        **fields,
    }


USER = {"author_account_uuid": "synthetic-account"}
AGENT = {"author_agent_id": "synthetic-agent"}
CHANNELS = [
    {"channel_id": "p1", "content": {"name": "Demo project", "topic": "Testing"}},
    {"channel_id": "p2", "content": {"name": "Second"}},
]
FILES = [
    {"index": 0, "is_output": False, "name": "plan.pdf", "mime_type": "a/b", "size_bytes": 5},
    {"index": 0, "is_output": True, "name": "out.txt", "size_bytes": None},
    {"index": 1, "is_output": True, "name": "id_rsa"},
]
MESSAGES = [
    # Not in order, as in real exports.
    message(3, 1, **AGENT),
    message(1, 1, **USER, text="<system-reminder>x</system-reminder>Build the <b>demo</b>"),
    message(2, 2, **AGENT, text="Hello"),
    message(4, 1, **USER, text=None, attachments=FILES),
    message(5, None, author_routine_id="synthetic-routine"),
    # Never answered and not shown in the timeline, but still kept.
    message(6, 6, **AGENT, text=None, notice={"text": "Status"}, in_timeline=False),
    # Answered outside the timeline: only a thread.
    message(7, 7, **AGENT, text="<system-reminder>only</system-reminder>", in_timeline=False),
    message(8, 7),
    # Only a credential file: the message stays, the file is not mentioned.
    message(9, 9, "p2", **USER, text=None, attachments=FILES[2:]),
    message(10, 99, "p3", **AGENT),  # neither the project nor the root is in the export
]


def cloud_zip(path: Path, records: list = MESSAGES, folder: str = "") -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, items in (("channels", CHANNELS), ("messages", records)):
            text = json.dumps({"version": [1, {"a": 2}], "claude_code_cloud": items})
            archive.writestr(f"{folder}{PREFIX}{name}.json", text)
        archive.writestr(f"{folder}claude_code_cloud/agents.json", "[]")
    return path


def parse(registry: AdapterRegistry, path: Path) -> dict[str, CanonicalConversation]:
    events = list(registry.get("claude").parse_web_export(path))
    assert not [event for event in events if isinstance(event, ScanWarning)]
    return {event.external_id: event for event in events}


def test_projects_become_a_timeline_and_threads(registry, tmp_path: Path) -> None:
    path = cloud_zip(tmp_path / "cloud.zip")
    assert detect_provider(path) == "claude"
    result = parse(registry, path)
    outline = {
        key: (c.title, c.workspace, [(m.external_id, m.role) for m in c.messages])
        for key, c in result.items()
    }
    assert outline == {
        "cloud:p1:main": (
            "Demo project · 协调者",
            "Demo project",
            [("m1", "user"), ("m2", "assistant"), ("m5", "assistant"), ("m6", "system")],
        ),
        "cloud:p1:thread:m1": (
            "Build the <b>demo</b>",
            "Demo project",
            [("m1", "user"), ("m3", "assistant"), ("m4", "user")],
        ),
        "cloud:p1:thread:m7": (
            "Demo project",
            "Demo project",
            [("m7", "assistant"), ("m8", "assistant")],
        ),
        "cloud:p2:main": ("Second · 协调者", "Second", [("m9", "user")]),
        "cloud:p3:thread:m99": ("未命名项目", None, [("m10", "assistant")]),
    }
    thread = result["cloud:p1:thread:m1"]
    assert thread.origin == "web_export"
    assert thread.metadata == {"channel_id": "p1", "topic": "Testing"}
    assert thread.created_at == START + timedelta(minutes=1)
    assert thread.updated_at == START + timedelta(minutes=4)
    files = thread.messages[-1].attachments
    assert [(f.filename, f.size_bytes) for f in files] == [("plan.pdf", 5), ("out.txt", None)]
    assert result["cloud:p1:main"].messages[-1].content == "Status"
    [only] = result["cloud:p2:main"].messages
    assert (only.content, only.attachments) == ("[file]", [])


def test_projects_can_be_imported_again(conn, registry, tmp_path: Path) -> None:
    path = cloud_zip(tmp_path / "cloud.zip", folder="export/")
    first = import_web_export(conn, registry, path)
    assert (first["provider"], first["created"], first["warnings"]) == ("claude", 5, 0)
    # Also those without a word of the user are listed.
    shown = repository.ConversationFilter(hide_empty=True, hide_internal=True)
    assert repository.list_conversations(conn, shown, limit=10, offset=0)[1] == 5
    again = import_web_export(conn, registry, path)
    assert (again["created"], again["updated"], again["unchanged"]) == (0, 0, 5)

    later = cloud_zip(tmp_path / "later.zip", [*MESSAGES, message(11, 1, **AGENT)])
    newer = import_web_export(conn, registry, later)
    assert (newer["created"], newer["updated"], newer["unchanged"]) == (0, 1, 4)
    assert import_web_export(conn, registry, path)["updated"] == 0  # nothing is taken away
    assert len(messages(conn)) == 12


def test_projects_and_chats_in_one_archive(registry, tmp_path: Path) -> None:
    path = cloud_zip(tmp_path / "both.zip")
    chat = {"uuid": "chat", "name": "Chat", "chat_messages": []}
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr("conversations.json", json.dumps([chat]))
    assert set(parse(registry, path)) > {"chat", "cloud:p1:main"}


def test_damaged_projects(conn, registry, tmp_path: Path) -> None:
    broken = [*MESSAGES, "text", {"channel_id": "p1"}]
    result = import_web_export(conn, registry, cloud_zip(tmp_path / "a.zip", broken))
    assert (result["created"], result["warnings"]) == (5, 1)
    assert "2 条" in result["detail"]
    path = tmp_path / "b.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{PREFIX}channels.json", "{}")
        archive.writestr(f"{PREFIX}messages.json", "[]")
    with pytest.raises(ExportError):
        import_web_export(conn, registry, path)


@pytest.mark.parametrize("text", ["[]", "{}", '{"a": [1]}', '{"a": 1, "b"', '{"key": 1}', ""])
def test_missing_keys_are_reported(tmp_path: Path, text: str) -> None:
    file = tmp_path / "file.json"
    file.write_text(text, encoding="utf-8")
    with ExportFile(file) as export, pytest.raises(ExportError):
        list(export.records("file.json", key="key"))
