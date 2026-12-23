"""Exchanges that were imported one by one give way to the whole chat."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters import default_registry
from app.db import open_database, repository, transaction
from app.services.importer import import_web_export

CHAT = "web:00000000000000aa"
QUESTIONS = ("First needle", "Second needle", "Alone needle")


def takeout(path: Path, *, linked: bool, answers: bool = True, suffix: str = "") -> Path:
    """Two questions of one chat and one without a chat, the newest first."""
    url = "https://gemini.google.com/app/00000000000000aa"
    records = []
    for minute, question in enumerate(QUESTIONS):
        record = {
            "header": "Gemini Apps",
            "products": ["Gemini Apps"],
            "title": f"Prompted {question}",
            "time": f"2026-01-01T00:0{minute}:00Z",
        }
        if answers:
            record["safeHtmlItem"] = [{"html": f"<p>Answer{suffix}</p>"}]
        if linked and minute < 2:
            record["details"] = [{"name": url, "url": url}]
        records.insert(0, record)
    path.write_text(json.dumps(records), encoding="utf-8")
    return path


@pytest.fixture
def before(tmp_path: Path) -> Path:
    return takeout(tmp_path / "before.json", linked=False)


@pytest.fixture
def after(tmp_path: Path) -> Path:
    return takeout(tmp_path / "after.json", linked=True)


def load(conn: sqlite3.Connection, path: Path) -> tuple[int, int, int, int]:
    result = import_web_export(conn, default_registry(), path)
    return tuple(result[key] for key in ("created", "updated", "unchanged", "warnings"))


def ids(conn: sqlite3.Connection) -> dict[str, int]:
    """Conversations by title. The chat has the title of its first question."""
    rows = conn.execute("SELECT id, title, external_id FROM conversations")
    return {"chat" if row[2] == CHAT else row[1]: row[0] for row in rows}


def marks(conn: sqlite3.Connection) -> dict[str, str | None]:
    query = "SELECT json_extract(metadata, '$.superseded_by') FROM conversations WHERE id = ?"
    return {
        name: conn.execute(query, (number,)).fetchone()[0] for name, number in ids(conn).items()
    }


def user_data(conn: sqlite3.Connection, name: str) -> tuple[bool, list[str]]:
    found = repository.get_conversation(conn, ids(conn)[name])
    assert found is not None
    return bool(found["starred"]), found["tags"]


MARKED = {"First needle": CHAT, "Second needle": CHAT, "Alone needle": None, "chat": None}


def test_single_exchanges_are_marked_and_kept(conn, before: Path, after: Path) -> None:
    assert load(conn, before) == (3, 0, 0, 0)
    messages = conn.execute("SELECT * FROM messages ORDER BY id").fetchall()
    assert load(conn, after) == (1, 0, 1, 0)
    assert marks(conn) == MARKED
    assert load(conn, after) == (0, 0, 2, 0)
    assert marks(conn) == MARKED
    kept = conn.execute("SELECT * FROM messages ORDER BY id LIMIT ?", (len(messages),)).fetchall()
    assert [tuple(row) for row in kept] == [tuple(row) for row in messages]


def test_the_chat_takes_over_stars_and_tags_once(conn, before: Path, after: Path) -> None:
    load(conn, before)
    with transaction(conn):
        repository.set_starred(conn, ids(conn)["First needle"], True)
        repository.set_tags(conn, ids(conn)["First needle"], ["a", "b"])
        repository.set_tags(conn, ids(conn)["Second needle"], ["b", "c"])
        repository.set_tags(conn, ids(conn)["Alone needle"], ["d"])
    load(conn, after)
    assert user_data(conn, "chat") == (True, ["a", "b", "c"])
    assert user_data(conn, "First needle") == (True, ["a", "b"])
    # What the user changes afterwards stays, also when an old record is updated.
    with transaction(conn):
        repository.set_starred(conn, ids(conn)["chat"], False)
        repository.set_tags(conn, ids(conn)["chat"], ["mine"])
    load(conn, after)
    load(conn, takeout(before, linked=False, suffix=" changed"))
    assert marks(conn) == MARKED
    assert user_data(conn, "chat") == (False, ["mine"])


def test_an_unlinked_export_after_the_chat(conn, before: Path, after: Path) -> None:
    load(conn, after)
    load(conn, before)
    assert marks(conn) == MARKED


def test_exchanges_with_more_than_the_chat_stay(conn, before: Path, tmp_path: Path) -> None:
    load(conn, before)
    load(conn, takeout(tmp_path / "short.json", linked=True, answers=False))
    assert set(marks(conn).values()) == {None}


def test_other_providers_are_left_alone(conn, before: Path, after: Path) -> None:
    load(conn, before)
    conn.execute("UPDATE conversations SET provider = 'claude'")
    conn.commit()
    load(conn, after)
    assert conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == 5
    query = "SELECT COUNT(*) FROM conversations WHERE metadata LIKE '%superseded%'"
    assert conn.execute(query).fetchone()[0] == 0


def test_superseded_exchanges_are_hidden(client: TestClient, before: Path, after: Path) -> None:
    conn = open_database(client.app.state.database_path)
    load(conn, before)
    with transaction(conn):
        repository.set_starred(conn, ids(conn)["First needle"], True)
        repository.set_tags(conn, ids(conn)["First needle"], ["docs"])
    load(conn, after)
    conn.close()

    def get(path: str, **params: object) -> dict:
        return client.get(f"/api/v1/{path}", params=params).json()

    for hidden, listed, hits, starred in ((True, 2, 3, 1), (False, 4, 5, 2)):
        shown = {"hide_internal": hidden}
        assert get("conversations", **shown)["total"] == listed
        assert get("search", q="needle", **shown)["total"] == hits
        assert get("conversations", starred=True, **shown)["total"] == starred
        stats = get("stats", **shown)
        assert stats["view_counts"]["starred"] == starred
        assert [c["total"] for c in stats["provider_counts"]] == [listed]
        assert [c["total"] for c in stats["category_counts"]] == [listed]
        assert stats["tags"] == [{"name": "docs", "count": starred}]
