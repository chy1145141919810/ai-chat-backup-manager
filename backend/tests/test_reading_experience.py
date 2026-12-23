"""Readable titles, internal conversations and counts that follow the filters."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters.base import CanonicalConversation, CanonicalMessage
from app.adapters.claude import ClaudeAdapter
from app.db import connect, migrate, open_database, repository, transaction
from app.titles import TITLE_LENGTH, fallback_title, prompt_title

REMINDER = "<system-reminder>\nInternal <b>notes</b>\n</system-reminder>"

# --- Titles ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Fix the  login\nform", "Fix the login form"),
        (f"{REMINDER}\nFix the login form", "Fix the login form"),
        (f"Fix the login form {REMINDER}", "Fix the login form"),
        (f"{REMINDER}{REMINDER}修复登录表单", "修复登录表单"),
        ("<some-new-block kind='x'>noise</some-new-block> Real question", "Real question"),
        ("<ide_opened_file>demo.py</ide_opened_file>Explain this", "Explain this"),
        ("<command-name>/review</command-name><command-args>the parser</command-args>",)
        + ("/review the parser",),
        # What the user wrote stays, even if it looks like markup.
        ("<div> is not centred", "<div> is not centred"),
        ("Why does <my-element></my-element> not render?",) * 2,
        ("a < b and b > c", "a < b and b > c"),
        # Nothing by the user.
        (REMINDER, None),
        ("<system-reminder>cut off", None),
        ("<command-name>/clear</command-name><command-args></command-args>", None),
        ("<local-command-stdout>done</local-command-stdout>", None),
        ("  ", None),
    ],
)
def test_prompt_title(text: str, expected: str | None) -> None:
    assert prompt_title(text) == expected


def test_title_from_an_envelope() -> None:
    wake = (
        '<wake reason="mention"><project id="p"><thread>'
        '<message from="human" author="A">Earlier message</message>'
        '<message from="claude">An answer</message>'
        '<message trigger="true" from="human" author="A">Compare a &lt; b</message>'
        "</thread></project></wake>"
    )
    assert prompt_title(wake) == "Compare a < b"
    relay = (
        '<project_claude_message from="x"><relay from="coordinator">'
        '<cited author="user">Build the demo</cited><note>Internal note</note>'
        "</relay></project_claude_message>"
    )
    assert prompt_title(relay) == "Build the demo"
    assert prompt_title('<wake reason="timer"><note>Internal</note></wake>') is None


def test_titles_are_short_and_have_a_fallback() -> None:
    assert len(prompt_title("word " * 100) or "") <= TITLE_LENGTH
    assert fallback_title("<command-name>/clear</command-name>") == "/clear"
    assert fallback_title("<task-note>Look at the demo</task-note>") == "Look at the demo"
    assert fallback_title(REMINDER) is None


def claude_title(root: Path, *prompts: str) -> str | None:
    file = root / "projects" / "demo" / "00000000-0000-4000-8000-0000000000d1.jsonl"
    file.parent.mkdir(parents=True)
    records = [
        {"type": "user", "uuid": f"u{i}", "message": {"content": [{"type": "text", "text": text}]}}
        for i, text in enumerate(prompts)
    ]
    file.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    [conversation] = ClaudeAdapter().scan_incremental([root], None)
    assert isinstance(conversation, CanonicalConversation)
    assert [message.content for message in conversation.messages] == list(prompts)
    return conversation.title


def test_claude_uses_the_first_real_prompt(tmp_path: Path) -> None:
    assert claude_title(tmp_path / "a", REMINDER, "Add a dark theme", "Thanks") == (
        "Add a dark theme"
    )
    command = "<command-name>/clear</command-name>"
    assert claude_title(tmp_path / "b", command, "Add a dark theme") == "Add a dark theme"
    assert claude_title(tmp_path / "c", command) == "/clear"
    assert claude_title(tmp_path / "d", REMINDER) is None


def test_archived_titles_are_corrected_once(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "store")
    cases = {
        "marked": ("claude", "local", "<system-reminder> Internal", [REMINDER, "Real question"]),
        "command": ("claude", "local", "<command-name>/x", ["<command-name>/x</command-name>"]),
        "plain": ("claude", "local", "Kept", ["Other text"]),
        "html": ("chatgpt", "local", "<div> question", ["Other text"]),
        "export": ("claude", "web_export", "<div> question", ["Other text"]),
    }
    for name, (provider, origin, title, texts) in cases.items():
        add(conn, name, *texts, provider=provider, origin=origin, title=title)
    before = conn.execute("SELECT * FROM messages ORDER BY id").fetchall()
    conn.executescript(
        "DROP INDEX idx_conversations_category;"
        "ALTER TABLE conversations DROP COLUMN category; PRAGMA user_version = 3;"
    )
    conn.close()

    conn = connect(tmp_path / "store")
    assert migrate(conn) == 7
    titles = dict(conn.execute("SELECT external_id, title FROM conversations").fetchall())
    assert titles == {
        "marked": "Real question",
        "command": "/x",
        "plain": "Kept",
        "html": "<div> question",
        "export": "<div> question",
    }
    assert conn.execute("SELECT * FROM messages ORDER BY id").fetchall() == before
    conn.close()


# --- Internal conversations and counts ------------------------------------------------


def add(
    conn: sqlite3.Connection,
    name: str,
    *texts: str,
    provider: str = "chatgpt",
    role: str = "user",
    **fields: object,
) -> int:
    messages = [
        CanonicalMessage(external_id=str(i), role=role, content=text)
        for i, text in enumerate(texts)
    ]
    conversation = CanonicalConversation(external_id=name, messages=messages, **fields)
    with transaction(conn):
        repository.upsert_conversation(conn, conversation, provider=provider)
    return conn.execute(
        "SELECT id FROM conversations WHERE provider = ? AND external_id = ?", (provider, name)
    ).fetchone()[0]


@pytest.fixture
def noisy(client: TestClient, tmp_path: Path) -> TestClient:
    conn = open_database(client.app.state.database_path)
    add(conn, "chat", "needle", title="A real question", workspace="C:\\Demo\\One\\app")
    add(conn, "chat2", "needle", title="Another", workspace="c:/demo/one/App/")
    add(conn, "other", "needle", title="Third", workspace="C:\\Demo\\Two\\app")
    add(conn, "about", "needle", title="What is a Guardian review?")
    add(conn, "review", "needle", title="Guardian review")
    add(conn, "agent", "needle", title="Sub", metadata={"parent_thread_id": "chat"})
    add(conn, "silent", "needle", role="assistant", title="Nobody asked")
    add(conn, "empty", title="Empty")
    tagged = add(conn, "c1", "needle", provider="claude", title="Demo", workspace="/srv/demo")
    add(conn, "c1:a", "needle", provider="claude", metadata={"parent_session_id": "c1"})
    add(conn, "c2", "needle", provider="claude", title="Case", workspace="/srv/Demo")
    with transaction(conn):
        repository.set_tags(conn, tagged, ["docs"])
    conn.close()
    return client


def names(client: TestClient, **params: object) -> set[str]:
    page = client.get("/api/v1/conversations", params=params).json()
    assert page["total"] == len(page["items"])
    return {item["external_id"] for item in page["items"]}


VISIBLE = {"chat", "chat2", "other", "about", "c1", "c2"}


def test_internal_conversations_can_be_hidden(noisy: TestClient) -> None:
    everything = names(noisy)
    assert everything == VISIBLE | {"review", "agent", "silent", "empty", "c1:a"}
    assert names(noisy, hide_internal=True) == VISIBLE | {"empty"}
    assert names(noisy, hide_internal=True, hide_empty=True) == VISIBLE
    assert names(noisy) == everything

    search = {"q": "needle"}
    assert noisy.get("/api/v1/search", params=search).json()["total"] == 10
    search["hide_internal"] = "true"
    assert noisy.get("/api/v1/search", params=search).json()["total"] == 6


def test_starred_internal_conversations_stay_visible(noisy: TestClient) -> None:
    items = noisy.get("/api/v1/conversations").json()["items"]
    review = next(item["id"] for item in items if item["external_id"] == "review")
    noisy.patch(f"/api/v1/conversations/{review}", json={"starred": True})
    assert "review" in names(noisy, hide_internal=True)


def test_spellings_of_a_workspace_are_one(noisy: TestClient) -> None:
    for spelling in ("C:\\Demo\\One\\app", "c:/demo/one/app", "C:/Demo/One/App/"):
        assert names(noisy, workspace=spelling) == {"chat", "chat2"}
    # Upper and lower case are different folders outside Windows.
    assert names(noisy, workspace="/srv/demo/") == {"c1"}


def stats(client: TestClient, **params: object) -> dict:
    return client.get("/api/v1/stats", params=params).json()


def counts(items: list[dict], key: str) -> dict[str, int]:
    return {item[key]: item["total"] for item in items}


def test_counts_follow_the_filters(noisy: TestClient) -> None:
    hidden = {"hide_empty": True, "hide_internal": True}
    body = stats(noisy, **hidden)
    assert counts(body["provider_counts"], "provider") == {"chatgpt": 4, "claude": 2}
    folders = counts(body["top_workspaces"], "workspace")
    assert sorted(folders.values()) == [1, 1, 1, 2]
    assert body["view_counts"] == {"all": 6, "starred": 0, "source_missing": 0}
    assert body["total_conversations"] == 11

    # Workspaces and tags follow the platform.
    body = stats(noisy, provider="claude", **hidden)
    assert counts(body["provider_counts"], "provider") == {"chatgpt": 4, "claude": 2}
    assert counts(body["top_workspaces"], "workspace") == {"/srv/demo": 1, "/srv/Demo": 1}
    assert body["tags"] == [{"name": "docs", "count": 1}]
    assert stats(noisy, provider="chatgpt", **hidden)["tags"] == []

    # Platforms follow the workspace and the tag, whose own lists stay complete.
    body = stats(noisy, workspace="c:/demo/one/app", **hidden)
    assert counts(body["provider_counts"], "provider") == {"chatgpt": 2}
    assert counts(body["top_workspaces"], "workspace")["c:/demo/one/app"] == 2
    assert len(body["top_workspaces"]) == 4
    assert counts(stats(noisy, tag="docs")["provider_counts"], "provider") == {"claude": 1}
    assert stats(noisy, starred=True)["provider_counts"] == []


def test_the_selected_workspace_is_always_listed(tmp_path: Path) -> None:
    conn = open_database(tmp_path / "store")
    for number in range(4):
        add(conn, str(number), "text", workspace=f"/srv/{number}")
    selected = repository.ConversationFilter(workspace="/srv/3")
    listed = repository.vault_stats(conn, selected, workspaces=2)["top_workspaces"]
    assert [item["workspace"] for item in listed] == ["/srv/0", "/srv/1", "/srv/3"]
    conn.close()
