"""Side chats: conversations that were opened next to another one."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_categories import add, row, table
from test_titles_and_projects import THREAD, age, sync

from app.db import open_database

PARENT = "00000000-0000-4000-8000-0000000000aa"
BOUNDARY = (
    "Side conversation boundary.\n\nSynthetic instructions.\n\n"
    f'Parent chat: {{"threadId":"{PARENT}","hostId":"local"}}\nMore instructions.'
)


@pytest.fixture
def codex(tmp_path: Path) -> Path:
    root = tmp_path / "codex"
    file = root / "sessions" / f"rollout-2026-01-01T00-00-00-{THREAD}.jsonl"
    file.parent.mkdir(parents=True)
    records = [{"type": "session_meta", "payload": {"id": THREAD, "cwd": "/srv/demo"}}]
    for text in (BOUNDARY, "Question"):
        content = [{"type": "input_text", "text": text}]
        message = {"type": "message", "role": "user", "content": content}
        records.append({"type": "response_item", "payload": message})
    file.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    age(file)
    return root


def codex_state(root: Path, parent: str | None) -> None:
    columns = "id, cwd, attached_thread_parent_id"
    table(root / "state_5.sqlite", "threads", columns, (THREAD, "/srv/demo", parent))


def test_codex_side_chats(conn, registry, store, codex) -> None:
    codex_state(codex, "from-the-database")
    sync(conn, registry, store, "chatgpt", codex)
    assert row(conn, THREAD)[2] == {"side_parent_id": "from-the-database"}


def test_codex_side_chats_without_the_database(conn, registry, store, codex) -> None:
    sync(conn, registry, store, "chatgpt", codex)
    assert row(conn, THREAD)[2] == {"side_parent_id": PARENT}
    title = conn.execute("SELECT title FROM conversations").fetchone()[0]
    assert title == "Question"  # not the instructions
    # An empty column does not take back what the text says.
    codex_state(codex, None)
    assert sync(conn, registry, store, "chatgpt", codex)["updated"] == 0
    assert row(conn, THREAD)[2] == {"side_parent_id": PARENT}


def test_archived_codex_threads_become_side_chats(
    conn, registry, store, codex, monkeypatch: pytest.MonkeyPatch
) -> None:
    sync(conn, registry, store, "chatgpt", codex)
    conn.execute("UPDATE conversations SET metadata = '{}'")
    conn.commit()
    monkeypatch.setattr("app.adapters.chatgpt._parse", lambda *_: pytest.fail("parsed"))
    codex_state(codex, PARENT)
    assert sync(conn, registry, store, "chatgpt", codex)["updated"] == 1
    assert row(conn, THREAD)[2] == {"side_parent_id": PARENT}
    assert sync(conn, registry, store, "chatgpt", codex)["updated"] == 0


def test_antigravity_side_chats(conn, registry, store, tmp_path: Path) -> None:
    root = tmp_path / "antigravity"
    logs = root / "brain" / "demo" / ".system_generated" / "logs"
    logs.mkdir(parents=True)
    record = {"type": "USER_INPUT", "step_index": 0, "content": "Prompt"}
    (logs / "transcript.jsonl").write_text(json.dumps(record), encoding="utf-8")
    age(logs / "transcript.jsonl")

    def after_sync(parent: str) -> dict:
        file = root / "conversation_summaries.db"
        columns = "conversation_id, title, parent_conversation_id"
        table(file, "conversation_summaries", columns, ("demo", "Title", parent))
        sync(conn, registry, store, "gemini", root)
        return row(conn, "demo")[2]

    assert after_sync("main") == {"side_parent_id": "main"}  # read
    assert after_sync("") == {}  # refreshed
    assert after_sync("main") == {"side_parent_id": "main"}


def test_links_between_conversations(client: TestClient) -> None:
    conn = open_database(client.app.state.database_path)

    def side(name: str, parent: str, *, provider: str = "chatgpt", **fields: object) -> int:
        metadata = {"side_parent_id": parent, **fields.pop("metadata", {})}  # type: ignore[dict-item]
        return add(conn, name, provider=provider, metadata=metadata, **fields)

    main = add(conn, "main", provider="chatgpt", title="Main")
    first = side("first", "main", title="First")
    second = side("second", "main")
    side("internal", "main", metadata={"parent_thread_id": "main"})
    side("empty", "main", messages=[])
    side("elsewhere", "main", provider="gemini")
    orphan = side("orphan", "gone")
    circle = side("circle", "circle")
    conn.close()

    def get(number: int) -> dict:
        body = client.get(f"/api/v1/conversations/{number}").json()
        keys = ("is_side_conversation", "parent_conversation", "side_conversations")
        return {key: body[key] for key in keys}

    assert get(main) == {
        "is_side_conversation": False,
        "parent_conversation": None,
        "side_conversations": [
            {"id": first, "title": "First", "message_count": 1},
            {"id": second, "title": None, "message_count": 1},
        ],
    }
    for number, parent in ((first, {"id": main, "title": "Main"}), (orphan, None), (circle, None)):
        assert get(number) == {
            "is_side_conversation": True,
            "parent_conversation": parent,
            "side_conversations": [],
        }

    # Side chats are the user's own and stay in the list.
    params = {"provider": "chatgpt", "hide_empty": True, "hide_internal": True}
    items = client.get("/api/v1/conversations", params=params).json()["items"]
    assert {i["external_id"]: i["is_side_conversation"] for i in items} == {
        "main": False,
        "first": True,
        "second": True,
        "orphan": True,
        "circle": True,
    }
    changed = client.patch(f"/api/v1/conversations/{first}", json={"starred": True}).json()
    assert changed["parent_conversation"] == {"id": main, "title": "Main"}


def test_old_databases_have_no_parent_column(conn, registry, store, codex) -> None:
    table(codex / "state_5.sqlite", "threads", "id, name", (THREAD, "Name"))
    with sqlite3.connect(codex / "state_5.sqlite") as state:
        assert len(state.execute("PRAGMA table_info(threads)").fetchall()) == 2
    assert sync(conn, registry, store, "chatgpt", codex)["created"] == 1
