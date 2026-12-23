"""Categories, projects of Codex and Antigravity, scratch folders and thread titles."""

from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_titles_and_projects import SESSION, THREAD, age, cloud_zip, messages, sync, write_session

from app.adapters.base import CanonicalConversation, CanonicalMessage, ScanWarning
from app.adapters.chatgpt_export import parse_conversation
from app.db import connect, migrate, open_database, repository, transaction
from app.services.importer import import_web_export
from app.workspaces import comparable_path, innermost, is_scratch_folder, strip_extended_prefix

# --- Folders --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("\\\\?\\C:\\Demo\\App\\", "c:/demo/app"),
        ("//?/C:/Demo/App", "c:/demo/app"),
        ("c:/demo/app", "c:/demo/app"),
        ("\\\\?\\UNC\\Server\\Share", "//server/share"),
        ("\\\\Server\\Share", "//server/share"),
        ("/srv/Demo/", "/srv/Demo"),
        ("/", "/"),
    ],
)
def test_comparable_paths(path: str, expected: str) -> None:
    assert comparable_path(path) == expected


def test_the_innermost_project_wins() -> None:
    folders = {"c:/demo": "Outer", "c:/demo/app": "Inner", "/": "Root"}
    assert innermost("\\\\?\\C:\\Demo\\App\\src", folders) == "Inner"
    assert innermost("C:\\Demo\\App", folders) == "Inner"
    assert innermost("C:\\Demo\\App2", folders) == "Outer"  # not just the same beginning
    assert innermost("C:\\Demo2", folders) is None
    assert innermost("/srv/x", folders) == "Root"
    assert innermost("", folders) is None
    assert strip_extended_prefix("\\\\?\\C:\\Demo") == "C:\\Demo"
    assert strip_extended_prefix("C:\\Demo") == "C:\\Demo"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("C:\\Demo\\scratch-2026-01-31-0a1b2c", True),
        ("/home/demo/scratch-2026-01-31-0a1b2c/", True),
        ("/home/demo/scratch-workspaces/x", True),
        ("scratch-2026-01-31-ff", True),
        ("C:\\Demo\\Codex\\2026-01-31\\new-chat", True),
        ("\\\\?\\C:\\Demo\\codex\\2026-01-31\\new-chat\\", True),
        ("/home/demo/Codex/2026-01-31", False),
        ("/home/demo/Codex/2026-01-31/new-chat/src", False),
        ("/home/demo/my-codex/2026-01-31/new-chat", False),
        ("/home/demo/scratch-pad", False),
        ("/home/demo/my-scratch-2026-01-31-ff", False),
        ("/home/demo/scratch-2026-01-31-ff/app", False),
        (None, False),
    ],
)
def test_scratch_folders(path: str | None, expected: bool) -> None:
    assert is_scratch_folder(path) is expected


# --- Helpers --------------------------------------------------------------------------


def row(conn: sqlite3.Connection, external_id: str) -> tuple:
    found = conn.execute(
        "SELECT category, workspace, metadata FROM conversations WHERE external_id = ?",
        (external_id,),
    ).fetchone()
    return found["category"], found["workspace"], json.loads(found["metadata"])


def table(path: Path, name: str, columns: str, *rows: tuple) -> None:
    conn = sqlite3.connect(path)
    conn.execute(f"DROP TABLE IF EXISTS {name}")
    conn.execute(f"CREATE TABLE {name} ({columns})")
    for values in rows:
        conn.execute(f"INSERT INTO {name} VALUES ({', '.join('?' * len(values))})", values)  # noqa: S608
    conn.commit()
    conn.close()


# --- Codex ----------------------------------------------------------------------------

CWD = "C:\\Demo\\App\\src"
DATED = "C:\\Demo\\Codex\\2026-01-31\\new-chat"


@pytest.fixture
def codex(tmp_path: Path) -> Path:
    root = tmp_path / "codex"
    file = root / "sessions" / f"rollout-2026-01-01T00-00-00-{THREAD}.jsonl"
    file.parent.mkdir(parents=True)
    content = [{"type": "input_text", "text": "Prompt"}]
    message = {"type": "message", "role": "user", "content": content}
    records = [
        {"type": "session_meta", "payload": {"id": THREAD, "cwd": CWD}},
        {"type": "response_item", "payload": message},
    ]
    file.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    age(file)
    table(root / "state_5.sqlite", "threads", "id, name, cwd", (THREAD, "Name", f"\\\\?\\{CWD}"))
    return root


def codex_projects(root: Path, *projects: tuple[str, str]) -> None:
    state = root / "state_5.sqlite"
    names = [(str(i), name) for i, (name, _) in enumerate(projects)]
    roots = [(str(i), 0, path) for i, (_, path) in enumerate(projects)]
    table(state, "projects", "id, name", *names)
    table(state, "project_roots", "project_id, position, path", *roots)


def test_codex_threads_belong_to_projects(conn, registry, store, codex) -> None:
    codex_projects(codex, ("Outer", "c:/demo"), ("Inner / 1", "C:\\Demo\\App"))
    sync(conn, registry, store, "chatgpt", codex)
    assert row(conn, THREAD) == ("project", "Inner / 1", {"cwd": CWD})


def test_codex_without_project_tables(conn, registry, store, codex) -> None:
    sync(conn, registry, store, "chatgpt", codex)
    assert row(conn, THREAD) == ("code", CWD, {})


def test_codex_projects_reach_archived_threads(
    conn, registry, store, codex, monkeypatch: pytest.MonkeyPatch
) -> None:
    sync(conn, registry, store, "chatgpt", codex)
    before = messages(conn)
    monkeypatch.setattr("app.adapters.chatgpt._parse", lambda *_: pytest.fail("parsed"))

    def after_sync() -> tuple[int, tuple]:
        run = sync(conn, registry, store, "chatgpt", codex)
        return run["updated"], row(conn, THREAD)

    codex_projects(codex, ("Demo", "C:\\Demo"))
    assert after_sync() == (1, ("project", "Demo", {"cwd": CWD}))
    assert after_sync()[0] == 0
    codex_projects(codex, ("Renamed", "C:\\Demo"))
    assert after_sync() == (1, ("project", "Renamed", {"cwd": CWD}))
    # Without the tables nothing is known, so nothing changes.
    codex_projects(codex)
    assert after_sync() == (0, ("project", "Renamed", {"cwd": CWD}))
    codex_projects(codex, ("Other", "D:\\Other"))
    assert after_sync() == (1, ("code", CWD, {}))
    assert messages(conn) == before


def test_dated_codex_folders_are_no_workspaces(
    conn, registry, store, codex, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = next(codex.rglob("rollout-*.jsonl"))
    text = file.read_text(encoding="utf-8")
    file.write_text(text.replace(json.dumps(CWD), json.dumps(DATED)), encoding="utf-8")
    age(file)
    state = codex / "state_5.sqlite"
    table(state, "threads", "id, name, cwd", (THREAD, "Name", f"\\\\?\\{DATED}"))
    scratch = ("code", None, {"scratch_cwd": DATED})
    codex_projects(codex, ("Other", "D:\\Other"))
    sync(conn, registry, store, "chatgpt", codex)
    assert row(conn, THREAD) == scratch

    # A project may contain such a folder. Moving in and out needs no reading either.
    monkeypatch.setattr("app.adapters.chatgpt._parse", lambda *_: pytest.fail("parsed"))
    assert sync(conn, registry, store, "chatgpt", codex)["updated"] == 0
    codex_projects(codex, ("Demo", "C:\\Demo"))
    sync(conn, registry, store, "chatgpt", codex)
    assert row(conn, THREAD) == ("project", "Demo", {"cwd": DATED})
    codex_projects(codex, ("Other", "D:\\Other"))
    sync(conn, registry, store, "chatgpt", codex)
    assert row(conn, THREAD) == scratch


@pytest.mark.parametrize(
    ("fields", "category"),
    [
        ({}, "chat"),
        ({"gizmo_id": None}, "chat"),
        ({"gizmo_id": "g-p-synthetic", "gizmo_type": "snorlax"}, "project"),
    ],
)
def test_chatgpt_export_categories(fields: dict, category: str) -> None:
    assert parse_conversation({"id": "x", "mapping": {}, **fields}).category == category


# --- Claude Code ----------------------------------------------------------------------

SCRATCH = "C:\\Demo\\scratch-workspaces\\scratch-2026-01-31-0a1b2c"


def test_scratch_folders_are_no_workspaces(conn, registry, store, tmp_path: Path) -> None:
    root = tmp_path / "claude"
    file = write_session(root)
    record = json.loads(file.read_text(encoding="utf-8"))
    file.write_text(json.dumps({**record, "cwd": SCRATCH}), encoding="utf-8")
    sync(conn, registry, store, "claude", root)
    assert row(conn, SESSION) == ("code", None, {"scratch_cwd": SCRATCH})


@pytest.mark.parametrize(
    ("prompts", "category"),
    [
        (['<wake reason="mention">Synthetic</wake>'], "project"),
        (["\n<project_claude_message>Synthetic</project_claude_message>"], "project"),
        (["Prompt", "<coordinator-relay>Synthetic</coordinator-relay>"], "project"),
        (["What does <wake> mean?"], "code"),
        (["<wakeup>Synthetic</wakeup>"], "code"),
    ],
)
def test_sessions_of_the_coordinator_belong_to_projects(
    conn, registry, store, tmp_path: Path, prompts: list[str], category: str
) -> None:
    root = tmp_path / "claude"
    file = write_session(root)
    record = json.loads(file.read_text(encoding="utf-8"))
    lines = [
        json.dumps({**record, "uuid": f"u{i}", "message": {"role": "user", "content": text}})
        for i, text in enumerate(prompts)
    ]
    file.write_text("\n".join(lines), encoding="utf-8")
    sync(conn, registry, store, "claude", root)
    found, _, metadata = row(conn, SESSION)
    assert found == category
    assert metadata.get("coordinator_worker") is (True if category == "project" else None)


def test_migration_finds_sessions_of_the_coordinator(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "store")
    cases = {
        "wake": (["<wake>Synthetic</wake>", "x"], "local", "project"),
        "relay": (["<coordinator-relay>x</coordinator-relay>"], "local", "project"),
        "message": (["<project_claude_message a='b'>x"], "local", "project"),
        "similar": (["<wakeup>x</wakeup>"], "local", "code"),
        "plain": (["Prompt"], "local", "code"),
        "empty": ([], "local", "code"),
        "web": (["<wake>Synthetic</wake>"], "web_export", "chat"),
    }
    for name, (texts, origin, category) in cases.items():
        found = [
            CanonicalMessage(external_id=str(i), role="user", content=text)
            for i, text in enumerate(texts)
        ]
        before = "chat" if category == "chat" else "code"
        add(conn, name, origin=origin, category=before, messages=found)
    conn.execute("PRAGMA user_version = 6")
    assert migrate(conn) == 8
    assert {name: row(conn, name)[0] for name in cases} == {
        name: category for name, (_, _, category) in cases.items()
    }
    marked = {name for name in cases if row(conn, name)[2] == {"coordinator_worker": True}}
    assert marked == {"wake", "relay", "message"}
    conn.close()


def test_migration_sorts_archived_conversations(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "store")
    cases = [
        ("claude", "local", "scratch", SCRATCH),
        ("claude", "local", "folder", "C:\\Demo"),
        ("chatgpt", "local", "codex", DATED),
        ("chatgpt", "local", "codex-folder", "C:\\Demo"),
        ("claude", "web_export", "chat", None),
        ("claude", "web_export", "cloud:p:main", "Demo"),
    ]
    for provider, origin, name, workspace in cases:
        add(conn, name, provider=provider, origin=origin, workspace=workspace)
    conn.execute("DROP INDEX idx_conversations_category")
    conn.execute("ALTER TABLE conversations DROP COLUMN category")
    conn.execute("PRAGMA user_version = 5")
    conn.close()
    conn = connect(tmp_path / "store")
    assert migrate(conn) == 8
    assert {name: row(conn, name) for _, _, name, _ in cases} == {
        "scratch": ("code", None, {"scratch_cwd": SCRATCH}),
        "folder": ("code", "C:\\Demo", {}),
        "codex": ("code", None, {"scratch_cwd": DATED}),
        "codex-folder": ("code", "C:\\Demo", {}),
        "chat": ("chat", None, {}),
        "cloud:p:main": ("project", "Demo", {}),
    }
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE conversations SET category = 'other'")
    conn.close()


# --- Antigravity ----------------------------------------------------------------------


def test_antigravity_projects(conn, registry, store, tmp_path: Path) -> None:
    root = tmp_path / "antigravity"
    logs = root / "brain" / "demo" / ".system_generated" / "logs"
    logs.mkdir(parents=True)
    record = {"type": "USER_INPUT", "step_index": 0, "content": "Prompt"}
    (logs / "transcript.jsonl").write_text(json.dumps(record), encoding="utf-8")
    age(logs / "transcript.jsonl")

    def after_sync(project_id: str | None) -> tuple:
        summary = ("demo", "Title", project_id)
        file = root / "conversation_summaries.db"
        table(file, "conversation_summaries", "conversation_id, title, project_id", summary)
        sync(conn, registry, store, "gemini", root)
        return row(conn, "demo")

    in_project = ("project", None, {"project_id": "synthetic"})
    assert after_sync("synthetic") == in_project  # read
    assert after_sync("outside-of-project") == ("code", None, {})  # refreshed
    assert after_sync("synthetic") == in_project
    assert after_sync("") == ("code", None, {})


# --- Titles of threads in Claude projects ---------------------------------------------


def start(message_id: str, title: object, *, name: str = "start_thread", raw: bool = False) -> dict:
    call = {"message_id": message_id, "title": title, "instructions": "x"}
    content = [
        {"type": "text", "text": "Synthetic"},
        {"type": "tool_use", "name": name, "input": call if raw else json.dumps(call)},
    ]
    return {"session_id": "s", "role": "assistant", "content": content}


def thread_titles(registry, path: Path, transcripts: str | None) -> tuple[dict, int]:
    cloud_zip(path)
    if transcripts is not None:
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("claude_code_cloud/channel_session_transcripts.json", transcripts)
    events = list(registry.get("claude").parse_web_export(path))
    found = [event for event in events if isinstance(event, CanonicalConversation)]
    assert {conversation.category for conversation in found} == {"project"}
    titles = {
        c.external_id.rpartition(":")[2]: c.title for c in found if ":thread:" in c.external_id
    }
    return titles, sum(isinstance(event, ScanWarning) for event in events)


FALLBACK = {"m1": "Build the <b>demo</b>", "m7": "Demo project", "m99": "未命名项目"}


def test_thread_titles_come_from_the_coordinator(registry, tmp_path: Path) -> None:
    records = [
        start("m1", "Build  the demo"),
        start("m99", "Raw input", raw=True),
        start("m7", "Other tool", name="rename_thread"),
        start("m7", 5),
        {"content": "text"},
        {"content": [{"type": "tool_use", "name": "start_thread", "input": "{broken"}, None]},
        "text",
    ]
    transcripts = json.dumps({"claude_code_cloud": records})
    expected = {**FALLBACK, "m1": "Build the demo", "m99": "Raw input"}
    assert thread_titles(registry, tmp_path / "a.zip", transcripts) == (expected, 0)


def test_missing_or_damaged_transcripts_do_not_matter(registry, tmp_path: Path) -> None:
    assert thread_titles(registry, tmp_path / "a.zip", None) == (FALLBACK, 0)
    assert thread_titles(registry, tmp_path / "b.zip", "{}") == (FALLBACK, 1)
    cut_off = json.dumps({"claude_code_cloud": [start("m1", "Kept"), "x"]})[:-5]
    titles, warnings = thread_titles(registry, tmp_path / "c.zip", cut_off)
    assert (titles, warnings) == ({**FALLBACK, "m1": "Kept"}, 1)


def test_importing_again_brings_the_titles(conn, registry, tmp_path: Path) -> None:
    import_web_export(conn, registry, cloud_zip(tmp_path / "a.zip"))
    path = cloud_zip(tmp_path / "b.zip")
    with zipfile.ZipFile(path, "a") as archive:
        text = json.dumps({"claude_code_cloud": [start("m1", "Short title")]})
        archive.writestr("claude_code_cloud/channel_session_transcripts.json", text)
    assert import_web_export(conn, registry, path)["updated"] == 1


# --- Filters --------------------------------------------------------------------------


def add(conn: sqlite3.Connection, name: str, *, provider: str = "claude", **fields: object) -> int:
    message = CanonicalMessage(external_id="m", role="user", content="needle")
    conversation = CanonicalConversation(**{"external_id": name, "messages": [message], **fields})
    with transaction(conn):
        repository.upsert_conversation(conn, conversation, provider=provider)
    return conn.execute("SELECT id FROM conversations WHERE external_id = ?", (name,)).fetchone()[0]


def test_category_filter(client: TestClient) -> None:
    conn = open_database(client.app.state.database_path)
    add(conn, "chat", category="chat", origin="web_export")
    add(conn, "code", workspace="/srv/a")
    tagged = add(conn, "project", category="project", workspace="Demo")
    add(conn, "codex", provider="chatgpt", category="project", workspace="Other")
    with transaction(conn):
        repository.set_tags(conn, tagged, ["docs"])
    conn.close()

    def get(path: str, **params: object) -> dict:
        return client.get(f"/api/v1/{path}", params=params).json()

    page = get("conversations", provider="claude", category="project")
    assert [(i["external_id"], i["category"]) for i in page["items"]] == [("project", "project")]
    assert get("search", q="needle", category="project")["total"] == 2
    assert client.get("/api/v1/conversations", params={"category": "x"}).status_code == 422

    body = get("stats", provider="claude", category="project")
    # Neither list is narrowed by the selected category itself.
    assert {c["category"]: c["total"] for c in body["category_counts"]} == {
        "chat": 1,
        "code": 1,
        "project": 1,
    }
    assert {c["provider"]: c["total"] for c in body["provider_counts"]} == {
        "claude": 3,
        "chatgpt": 1,
    }
    assert [w["workspace"] for w in body["top_workspaces"]] == ["Demo"]
    assert body["tags"] == [{"name": "docs", "count": 1}]
    assert get("stats", provider="claude", category="code")["tags"] == []
    counts = get("stats", provider="claude", workspace="Demo")["category_counts"]
    assert [(c["category"], c["total"]) for c in counts] == [("project", 1)]


def test_workers_of_projects_are_hidden_by_default(client: TestClient) -> None:
    conn = open_database(client.app.state.database_path)
    worker = {"category": "project", "metadata": {"coordinator_worker": True}}
    hidden = add(conn, "worker", **worker)
    add(conn, "starred", **worker)
    add(conn, "cloud:p:main", category="project", origin="web_export")
    conn.execute("UPDATE conversations SET starred = 1 WHERE external_id = 'starred'")
    conn.commit()
    conn.close()

    def names(**params: object) -> set[str]:
        body = client.get("/api/v1/conversations", params=params).json()
        return {item["external_id"] for item in body["items"]}

    def found(**params: object) -> int:
        params = {"q": "needle", **params}
        return client.get("/api/v1/search", params=params).json()["total"]

    assert names(hide_internal=True) == {"starred", "cloud:p:main"}
    assert names() == {"worker", "starred", "cloud:p:main"}
    assert (found(hide_internal=True), found()) == (2, 3)
    stats = client.get("/api/v1/stats", params={"hide_internal": True}).json()
    assert stats["category_counts"][0]["total"] == 2
    assert client.get(f"/api/v1/conversations/{hidden}").status_code == 200


def test_an_import_does_not_change_the_category_of_a_local_conversation(conn) -> None:
    add(conn, "same", category="project")
    add(conn, "same", category="chat", origin="web_export", title="Changed")
    assert row(conn, "same")[0] == "project"
