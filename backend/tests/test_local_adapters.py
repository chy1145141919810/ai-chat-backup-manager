"""The three local adapters, against synthetic copies of each application's data folder."""

from __future__ import annotations

import os
import shutil
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from importlib import resources
from pathlib import Path

import pytest
import zstandard
from typer.testing import CliRunner

from app.adapters.base import (
    BaseProviderAdapter,
    CanonicalConversation,
    ScanWarning,
    UnchangedConversation,
)
from app.adapters.chatgpt import ChatGPTAdapter
from app.adapters.claude import ClaudeAdapter
from app.adapters.gemini import GeminiAdapter, _workspace
from app.adapters.local_files import MessageLog, parse_time, query_readonly, read_jsonl
from app.cli import cli
from app.config import ConfigStore, SourceConfig
from app.db import open_database
from app.services.sync import sync_providers

FIXTURES = Path(__file__).parent / "fixtures"
THREAD = "00000000-0000-4000-8000-00000000000a"
SEGMENT = "00000000-0000-4000-8000-00000000000b"
SESSION = "00000000-0000-4000-8000-0000000000c1"
OLD = datetime(2026, 6, 1, tzinfo=UTC)
LATER = OLD + timedelta(days=1)


def set_time(path: Path, when: datetime) -> None:
    os.utime(path, (when.timestamp(), when.timestamp()))


@pytest.fixture
def copy(tmp_path: Path) -> Callable[[str], Path]:
    def make(name: str) -> Path:
        root = Path(shutil.copytree(FIXTURES / name, tmp_path / name))
        for path in root.rglob("*"):
            if path.is_file():
                set_time(path, OLD)
        return root

    return make


@pytest.fixture
def codex(copy: Callable[[str], Path]) -> Path:
    return copy("codex")


@pytest.fixture
def claude(copy: Callable[[str], Path]) -> Path:
    return copy("claude_code")


@pytest.fixture
def antigravity(copy: Callable[[str], Path]) -> Path:
    return copy("antigravity")


def scan(adapter: BaseProviderAdapter, root: Path, since: datetime | None = None) -> list:
    return list(adapter.scan_incremental([root], since))


def conversations(events: list) -> dict[str, CanonicalConversation]:
    found = [event for event in events if isinstance(event, CanonicalConversation)]
    assert len({c.external_id for c in found}) == len(found)
    return {c.external_id: c for c in found}


def outline(conversation: CanonicalConversation) -> list[tuple[str, str, str, str]]:
    return [(m.external_id, m.role, m.kind, m.content) for m in conversation.messages]


def compress(path: Path) -> Path:
    target = path.with_name(path.name + ".zst")
    # Two frames, as written by an application that appends to a compressed file.
    data = path.read_bytes()
    half = len(data) // 2
    compressor = zstandard.ZstdCompressor()
    target.write_bytes(compressor.compress(data[:half]) + compressor.compress(data[half:]))
    path.unlink()
    set_time(target, OLD)
    return target


def rollout(root: Path, file_id: str) -> Path:
    return next(root.rglob(f"*{file_id}.jsonl*"))


def create_state(root: Path, version: int, title: str) -> None:
    with sqlite3.connect(root / f"state_{version}.sqlite") as conn:
        conn.execute(
            "CREATE TABLE threads (id TEXT, rollout_path TEXT, created_at INTEGER, "
            "updated_at INTEGER, cwd TEXT, title TEXT, model TEXT, first_user_message TEXT, "
            "archived INTEGER, git_branch TEXT)"
        )
        conn.execute(
            "INSERT INTO threads VALUES (?, ?, 1, 2, '/work/db', ?, 'db-model', 'x', 1, 'topic')",
            (THREAD, str(rollout(root, SEGMENT)), title),
        )
    conn.close()


# --- Codex ----------------------------------------------------------------------------


def test_codex_events_are_mapped(codex: Path) -> None:
    result = conversations(scan(ChatGPTAdapter(), codex))
    assert list(result) == [THREAD]
    conversation = result[THREAD]
    assert outline(conversation) == [
        ("ord-2", "system", "text", "Synthetic instructions"),
        ("ord-3", "user", "text", "<environment_context>synthetic</environment_context>"),
        ("msg-user", "user", "text", "请写一个\n排序函数\n[image]"),
        ("rs-1", "assistant", "thinking", "Compare algorithms"),
        ("call-1", "assistant", "tool_call", "python sort.py"),
        ("call-1:out", "tool", "tool_result", "[1, 2, 3]\n[image]"),
        ("ord-9-call", "assistant", "tool_call", '{"q": "sort"}'),
        ("ord-10-out", "tool", "tool_result", '{"ok": true}'),
        ("msg-final", "assistant", "text", "def sort_items(items): return sorted(items)"),
        # The second file of the same thread; its ordinals start over.
        (f"{SEGMENT}:ord-2", "user", "text", "继续：再加上降序"),
    ]
    assert conversation.title == "请写一个 排序函数 [image]"
    assert conversation.workspace == "/work/demo"
    assert conversation.model == "demo-model"
    assert conversation.created_at == datetime(2026, 3, 1, 8, 59, 59, tzinfo=UTC)
    assert conversation.updated_at == datetime(2026, 3, 2, 9, 0, 2, tzinfo=UTC)
    assert conversation.metadata == {"git_branch": "main", "skipped_lines": 1}
    assert conversation.messages[5].tool_name == "shell"
    dump = conversation.model_dump_json()
    for noise in ("TELEMETRY", "ENCRYPTED", "U1lOVEhFVElD"):
        assert noise not in dump


def test_codex_compressed_files_give_the_same_messages(codex: Path) -> None:
    plain = conversations(scan(ChatGPTAdapter(), codex))[THREAD]
    for file_id in (THREAD, SEGMENT):
        compress(rollout(codex, file_id))
    assert conversations(scan(ChatGPTAdapter(), codex))[THREAD].messages == plain.messages


def test_codex_archived_and_duplicate_files(codex: Path) -> None:
    original = rollout(codex, SEGMENT)
    archived = codex / "archived_sessions" / original.name
    archived.parent.mkdir()
    shutil.copy2(original, archived)
    assert len(conversations(scan(ChatGPTAdapter(), codex))[THREAD].messages) == 10
    original.unlink()
    result = conversations(scan(ChatGPTAdapter(), codex))[THREAD]
    assert len(result.messages) == 10
    assert result.metadata["archived"] is True


def test_codex_uses_the_newest_state_database(codex: Path) -> None:
    create_state(codex, 9, "Old title")
    create_state(codex, 10, "Title from\nthe database")
    before = sorted(path.name for path in codex.iterdir())
    result = conversations(scan(ChatGPTAdapter(), codex))[THREAD]
    assert result.title == "Title from the database"
    assert result.metadata["git_branch"] == "topic"
    assert sorted(path.name for path in codex.iterdir()) == before


def test_codex_works_without_a_usable_database(codex: Path) -> None:
    (codex / "state_5.sqlite").write_bytes(b"not a database" * 100)
    events = scan(ChatGPTAdapter(), codex)
    assert [type(event) for event in events] == [CanonicalConversation]


@pytest.mark.parametrize("with_state", [False, True])
def test_codex_skips_unchanged_threads(
    codex: Path, monkeypatch: pytest.MonkeyPatch, with_state: bool
) -> None:
    if with_state:
        create_state(codex, 5, "x")
    monkeypatch.setattr("app.adapters.chatgpt._parse", lambda *_: pytest.fail("parsed"))
    title = "x" if with_state else None
    assert scan(ChatGPTAdapter(), codex, OLD) == [
        UnchangedConversation(external_id=THREAD, title=title)
    ]
    monkeypatch.undo()
    # A change in any file of the thread refreshes the whole thread.
    set_time(rollout(codex, SEGMENT), LATER)
    assert len(conversations(scan(ChatGPTAdapter(), codex, OLD))[THREAD].messages) == 10


@pytest.mark.parametrize("damage", ["garbage", "truncated"])
def test_codex_damaged_archives_do_not_stop_the_scan(codex: Path, damage: str) -> None:
    other = "00000000-0000-4000-8000-0000000000ff"
    broken = codex / "sessions" / f"rollout-x-{other}.jsonl.zst"
    data = zstandard.ZstdCompressor().compress(os.urandom(1000).hex().encode())
    broken.write_bytes(b"SECRET TEXT" if damage == "garbage" else data[: len(data) // 2])
    events = scan(ChatGPTAdapter(), codex)
    warnings = [event.message for event in events if isinstance(event, ScanWarning)]
    assert len(warnings) == 1
    assert broken.name in warnings[0]
    assert "SECRET" not in warnings[0]
    assert list(conversations(events)) == [THREAD]


# --- Claude Code ----------------------------------------------------------------------


def test_claude_events_are_mapped(claude: Path) -> None:
    result = conversations(scan(ClaudeAdapter(), claude))
    assert set(result) == {SESSION, f"{SESSION}:agent-demo"}
    conversation = result[SESSION]
    assert outline(conversation) == [
        ("u1:0", "user", "text", "帮我检查\n这个页面的布局"),
        ("a1:0", "assistant", "thinking", "Look at the grid first"),
        ("a2:0", "assistant", "text", "我先看一下文件。"),
        ("a2:1", "assistant", "tool_call", '{"file": "页面.html"}'),
        ("u2:0", "tool", "tool_result", '<div class="grid">\n[image]'),
        ("u2:1", "user", "text", "看这里"),
        ("a4:0", "assistant", "text", "网格少了一列。"),
    ]
    assert conversation.title == "帮我检查 这个页面的布局"
    assert conversation.workspace == "/work/site"
    assert conversation.model == "demo-claude"
    assert conversation.metadata == {"git_branch": "dev", "skipped_lines": 1}
    assert [m.tool_name for m in conversation.messages if m.tool_name] == ["Read", "Read"]
    assert "NOISE" not in conversation.model_dump_json()

    subagent = result[f"{SESSION}:agent-demo"]
    assert [m.content for m in subagent.messages] == ["Subagent task", "Subagent answer"]
    assert subagent.metadata["parent_session_id"] == SESSION


def test_claude_fallbacks_without_session_or_directory(tmp_path: Path) -> None:
    file = tmp_path / "projects" / "some-project" / "notes.jsonl"
    file.parent.mkdir(parents=True)
    file.write_text(
        '{"type": "user", "uuid": "u", "message": {"content": "' + "long title " * 20 + '"}}\n',
        encoding="utf-8",
    )
    conversation = conversations(scan(ClaudeAdapter(), tmp_path))["notes"]
    assert conversation.workspace == "some-project"
    assert len(conversation.title or "") <= 80


def test_claude_skips_unchanged_sessions(claude: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.adapters.claude._parse", lambda *_: pytest.fail("parsed"))
    events = scan(ClaudeAdapter(), claude, OLD)
    assert {event.external_id for event in events} == {SESSION, f"{SESSION}:agent-demo"}
    assert all(isinstance(event, UnchangedConversation) for event in events)
    monkeypatch.undo()
    set_time(next(claude.rglob(f"{SESSION}.jsonl")), LATER)
    assert list(conversations(scan(ClaudeAdapter(), claude, OLD))) == [SESSION]


# --- Antigravity ----------------------------------------------------------------------


def test_antigravity_steps_are_mapped(antigravity: Path) -> None:
    result = conversations(scan(GeminiAdapter(), antigravity))
    assert set(result) == {"demo-conversation", "short-conversation"}
    conversation = result["demo-conversation"]
    assert outline(conversation) == [
        ("step-0-user", "user", "text", "设计一个登录页"),
        ("step-1-thinking", "assistant", "thinking", "Plan the layout"),
        ("step-1-text", "assistant", "text", "我会先写草稿。"),
        ("step-1-tool-0", "assistant", "tool_call", '{"path": "draft.md"}'),
        ("step-1-tool-1", "assistant", "tool_call", "{}"),
        ("step-2-result", "tool", "tool_result", "File written"),
        ("step-4-sys", "system", "text", "Synthetic notice"),
        ("step-5-text", "assistant", "text", "草稿完成。"),
    ]
    assert conversation.title == "设计一个登录页"
    assert conversation.metadata == {"skipped_lines": 1}
    assert [a.filename for a in conversation.messages[-1].attachments] == [
        "plan.md",
        "preview.html",
    ]
    assert all(not m.attachments for m in conversation.messages[:-1])


def test_antigravity_artifacts_without_an_assistant_message(antigravity: Path) -> None:
    folder = antigravity / "brain" / "short-conversation"
    (folder / "image.png").write_bytes(b"synthetic")
    (folder / "server.key").write_bytes(b"synthetic")
    conversation = conversations(scan(GeminiAdapter(), antigravity))["short-conversation"]
    assert [a["filename"] for a in conversation.metadata["artifacts"]] == ["image.png"]


def test_antigravity_summary_database(antigravity: Path) -> None:
    with sqlite3.connect(antigravity / "conversation_summaries.db") as conn:
        conn.execute(
            "CREATE TABLE conversation_summaries (conversation_id TEXT, title TEXT, "
            "preview TEXT, last_modified_time datetime, workspace_uris TEXT)"
        )
        conn.execute(
            "INSERT INTO conversation_summaries VALUES "
            "('demo-conversation', 'Login page', '', '', '[\"file:///c:/work/my%20site\"]')"
        )
    conn.close()
    conversation = conversations(scan(GeminiAdapter(), antigravity))["demo-conversation"]
    assert (conversation.title, conversation.workspace) == ("Login page", "c:/work/my site")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("", None),
        ("[]", None),
        ("file:///home/demo/site/", "/home/demo/site"),
        ("file:///c%3A/work,file:///d:/other", "c:/work"),
    ],
)
def test_antigravity_workspace_uris(value: str | None, expected: str | None) -> None:
    assert _workspace(value) == expected


def test_antigravity_skips_unchanged_conversations(antigravity: Path) -> None:
    events = scan(GeminiAdapter(), antigravity, OLD)
    assert events == [
        UnchangedConversation(external_id="demo-conversation"),
        UnchangedConversation(external_id="short-conversation"),
    ]
    set_time(antigravity / "brain" / "demo-conversation" / "plan.md", LATER)
    assert list(conversations(scan(GeminiAdapter(), antigravity, OLD))) == ["demo-conversation"]


# --- All adapters through the sync service --------------------------------------------


@pytest.mark.parametrize(
    ("provider", "fixture", "count"),
    [("chatgpt", "codex", 1), ("claude", "claude", 2), ("gemini", "antigravity", 2)],
)
def test_second_sync_only_skips(
    conn, registry, store: ConfigStore, request, provider: str, fixture: str, count: int
) -> None:
    root = request.getfixturevalue(fixture)
    before = {p: p.stat().st_mtime_ns for p in root.rglob("*")}
    store.update_sources({provider: SourceConfig(paths=[root])})
    first, second = (sync_providers(conn, registry, store, [provider])[0] for _ in range(2))
    assert (first["status"], first["created"], first["warnings"]) == ("success", count, 0)
    assert (second["status"], second["created"], second["updated"]) == ("success", 0, 0)
    assert second["unchanged"] == count
    # The scan leaves no trace in the source.
    assert {p: p.stat().st_mtime_ns for p in root.rglob("*")} == before


def test_artifacts_follow_the_last_answer(
    conn, registry, store: ConfigStore, antigravity: Path
) -> None:
    store.update_sources({"gemini": SourceConfig(paths=[antigravity])})
    sync_providers(conn, registry, store, ["gemini"])
    transcript = next(antigravity.rglob("transcript_full.jsonl"))
    with transcript.open("a", encoding="utf-8") as handle:
        handle.write('{"step_index": 6, "type": "PLANNER_RESPONSE", "content": "更新了"}\n')
    set_time(transcript, datetime.now(UTC) + timedelta(minutes=1))
    assert sync_providers(conn, registry, store, ["gemini"])[0]["updated"] == 1
    rows = conn.execute(
        "SELECT m.external_id, a.filename FROM attachments a JOIN messages m ON m.id = message_id"
    ).fetchall()
    assert sorted(map(tuple, rows)) == [
        ("step-6-text", "plan.md"),
        ("step-6-text", "preview.html"),
    ]


def test_credential_files_are_never_opened(
    claude: Path, codex: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    decoys = [
        claude / "projects" / ".sandbox-secrets" / f"{SESSION}.jsonl",
        codex / "sessions" / ".ssh" / f"rollout-{SESSION}.jsonl",
    ]
    for decoy in decoys:
        decoy.parent.mkdir()
        decoy.write_text("{}", encoding="utf-8")
    opened: list[Path] = []
    original = Path.open

    def spy(self: Path, *args, **kwargs):
        opened.append(self)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", spy)
    scan(ClaudeAdapter(), claude)
    scan(ChatGPTAdapter(), codex)
    assert opened
    assert not set(decoys) & set(opened)
    with pytest.raises(PermissionError):
        next(read_jsonl(decoys[0]))


def test_cli_prints_statistics(claude: Path) -> None:
    ConfigStore().update_sources({"claude": SourceConfig(paths=[claude])})
    result = CliRunner().invoke(cli, ["sync", "--provider", "claude"])
    assert result.exit_code == 0
    for part in ("seen=2", "created=2", "updated=0", "unchanged=0", "warnings=0", "time="):
        assert part in result.output


# --- Building blocks ------------------------------------------------------------------


def test_message_log_keeps_ids_unique() -> None:
    log = MessageLog()
    log.add("a", "assistant", "Hel")
    log.add("a", "assistant", "Hello")
    log.add("a", "assistant", "Hello")
    log.add("a", "assistant", "Something else")
    log.add("b", "assistant", "  ")
    assert [(m.external_id, m.content) for m in log.values()] == [
        ("a", "Hello"),
        ("a#2", "Something else"),
    ]


def test_unusual_text_can_be_stored(tmp_path: Path) -> None:
    root = tmp_path / "projects" / "p"
    root.mkdir(parents=True)
    line = r'{"type": "user", "uuid": "u", "message": {"content": "a\ud83d b\u0000c"}}'
    (root / f"{SESSION}.jsonl").write_text(line, encoding="utf-8")
    message = conversations(scan(ClaudeAdapter(), tmp_path))[SESSION].messages[0]
    assert message.content == "a? b\ufffdc"


def test_parse_time_accepts_known_formats_only() -> None:
    expected = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert parse_time("2026-01-02T03:04:05Z") == expected
    assert parse_time("2026-01-02 04:04:05.0000000+01:00") == expected
    assert parse_time(expected.timestamp()) == expected
    for value in ("soon", None, True, [], 1e300, float("nan")):
        assert parse_time(value) is None


def test_readonly_queries(tmp_path: Path) -> None:
    path = tmp_path / "app.sqlite"
    writer = sqlite3.connect(path, isolation_level=None)
    writer.execute("PRAGMA journal_mode = WAL")
    writer.execute("CREATE TABLE items (a, b)")
    writer.execute("INSERT INTO items VALUES (1, 2)")
    # While the application is running, changes that are still in the WAL are visible.
    assert query_readonly(path, "items", ["a", "missing"]) == [{"a": 1}]
    writer.close()
    # Afterwards, reading does not create any files.
    assert query_readonly(path, "items", ["a"]) == [{"a": 1}]
    assert [p.name for p in tmp_path.glob("app*")] == ["app.sqlite"]
    assert query_readonly(path, "absent", ["a"]) == []
    assert query_readonly(tmp_path / "absent.sqlite", "items", ["a"]) == []

    writer = sqlite3.connect(path, isolation_level=None)
    writer.execute("PRAGMA journal_mode = DELETE")
    writer.execute("BEGIN EXCLUSIVE")
    assert query_readonly(path, "items", ["a"]) in ([], [{"a": 1}])
    writer.close()


def test_vault_upgrades_from_the_first_schema(tmp_path: Path) -> None:
    path = tmp_path / "upgrade" / "store"
    path.parent.mkdir()
    script = resources.files("app.db").joinpath("migrations", "0001_initial.sql")
    conn = sqlite3.connect(path)
    conn.executescript(script.read_text(encoding="utf-8") + "PRAGMA user_version = 1;")
    conn.close()
    upgraded = open_database(path)
    assert upgraded.execute("SELECT COUNT(warnings) FROM sync_runs").fetchone()[0] == 0
    upgraded.close()
