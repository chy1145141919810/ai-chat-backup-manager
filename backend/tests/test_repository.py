from __future__ import annotations

import sqlite3

import pytest

from app.adapters.base import CanonicalConversation, CanonicalMessage
from app.db import migrate, repository, schema_version, transaction
from app.db.connection import SchemaError


def upsert(conn: sqlite3.Connection, conversation: CanonicalConversation) -> str:
    with transaction(conn):
        return repository.upsert_conversation(conn, conversation, provider="mock")


def contents(conn: sqlite3.Connection) -> list[str]:
    detail = repository.get_conversation(conn, 1)
    assert detail is not None
    return [message["content"] for message in detail["messages"]]


def count(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608


def search(conn: sqlite3.Connection, query: str) -> list[dict]:
    items, total = repository.search_messages(conn, query, limit=20, offset=0)
    assert total == len(items)
    return items


def with_messages(
    conversation: CanonicalConversation, messages: list[CanonicalMessage]
) -> CanonicalConversation:
    return conversation.model_copy(update={"messages": messages})


def test_migration_is_repeatable_and_rejects_newer_vaults(conn: sqlite3.Connection) -> None:
    version = schema_version(conn)
    assert migrate(conn) == version
    conn.execute("PRAGMA user_version = 9999")
    with pytest.raises(SchemaError):
        migrate(conn)


def test_upsert_is_idempotent(
    conn: sqlite3.Connection, conversation: CanonicalConversation
) -> None:
    assert upsert(conn, conversation) == "created"
    before = (count(conn, "messages"), count(conn, "attachments"))
    assert upsert(conn, conversation) == "unchanged"
    assert count(conn, "conversations") == 1
    assert (count(conn, "messages"), count(conn, "attachments")) == before


def test_upsert_adds_and_updates_only_what_changed(
    conn: sqlite3.Connection, conversation: CanonicalConversation
) -> None:
    upsert(conn, conversation)
    with transaction(conn):
        repository.set_starred(conn, 1, True)
        repository.set_tags(conn, 1, ["keep"])
    size = len(conversation.messages)
    edited = conversation.messages[0].model_copy(update={"content": "改写后的问题 rewritten"})
    added = CanonicalMessage(external_id="m6", role="user", content="谢谢你的说明")
    changed = with_messages(conversation, [edited, *conversation.messages[1:], added])

    assert upsert(conn, changed) == "updated"
    assert count(conn, "messages") == size + 1
    assert contents(conn)[0] == "改写后的问题 rewritten"
    assert contents(conn)[-1] == "谢谢你的说明"
    detail = repository.get_conversation(conn, 1)
    assert detail is not None
    assert detail["starred"] == 1
    assert detail["tags"] == ["keep"]
    # The index follows the edit.
    assert search(conn, "rewritten")
    assert not search(conn, "如何用 SQLite")


def test_messages_dropped_or_blanked_at_the_source_are_kept(
    conn: sqlite3.Connection, conversation: CanonicalConversation
) -> None:
    upsert(conn, conversation)
    original = contents(conn)
    blanked = conversation.messages[4].model_copy(update={"content": ""})
    summary = CanonicalMessage(external_id="m6", role="assistant", content="summary")
    upsert(conn, with_messages(conversation, [blanked, summary]))
    assert contents(conn) == [*original, "summary"]


@pytest.mark.parametrize(
    ("stored", "incoming", "expected"),
    [
        ([], ["a", "b"], ["a", "b"]),
        (["a", "b"], ["a", "b", "c"], ["a", "b", "c"]),
        (["a", "b", "c"], ["a", "x", "c"], ["a", "b", "x", "c"]),
        (["b"], ["a", "b"], ["a", "b"]),
        (["a", "b"], ["x", "y"], ["a", "b", "x", "y"]),
    ],
)
def test_merge_order(stored: list[str], incoming: list[str], expected: list[str]) -> None:
    result = repository.merge_order(stored, incoming)
    assert sorted(result) == sorted(expected)
    assert [i for i in result if i in stored] == stored
    assert [i for i in result if i in incoming] == incoming


def test_missing_sources_are_flagged_and_content_stays(
    conn: sqlite3.Connection, conversation: CanonicalConversation
) -> None:
    upsert(conn, conversation)
    imported = conversation.model_copy(
        update={"external_id": "from-export", "origin": "web_export"}
    )
    upsert(conn, imported)
    original = contents(conn)

    with transaction(conn):
        assert repository.mark_missing_sources(conn, "mock", []) == 1
        assert repository.mark_missing_sources(conn, "mock", []) == 0

    first, second = (repository.get_conversation(conn, i) for i in (1, 2))
    assert first is not None and second is not None
    assert first["source_missing"] == 1
    assert first["missing_since"]
    assert second["source_missing"] == 0
    assert contents(conn) == original
    assert search(conn, "中文全文检索")

    # The flag is cleared when the source comes back.
    upsert(conn, conversation)
    restored = repository.get_conversation(conn, 1)
    assert restored is not None
    assert (restored["source_missing"], restored["missing_since"]) == (0, None)


@pytest.mark.parametrize("table", ["conversations", "messages", "attachments"])
def test_the_database_refuses_to_delete_history(
    conn: sqlite3.Connection, conversation: CanonicalConversation, table: str
) -> None:
    upsert(conn, conversation)
    before = count(conn, table)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute(f"DELETE FROM {table}")  # noqa: S608
    assert count(conn, table) == before > 0


@pytest.mark.parametrize(
    ("query", "external_id"),
    [
        ("中文全文检索", "m1"),
        ("def build_index(conn)", "m5"),
        ("fts5(body, tokenize='trigram')", "m5"),
        ('"USING fts5(body"', "m5"),
        ("SQLite 代码片段", "m1"),
        ("BUILD_INDEX", "m5"),
        ("中文", "m1"),  # shorter than a trigram
        ("sqlite 中文", "m1"),
    ],
)
def test_search_finds_chinese_and_code(
    conn: sqlite3.Connection, conversation: CanonicalConversation, query: str, external_id: str
) -> None:
    upsert(conn, conversation)
    ids = {m["id"]: m["external_id"] for m in repository.get_conversation(conn, 1)["messages"]}
    hits = search(conn, query)
    assert [ids[hit["message_id"]] for hit in hits] == [external_id]
    assert "<mark>" in hits[0]["snippet"]


@pytest.mark.parametrize("query", ['""', "AND OR NOT", "%", "_%", "   ", "不存在的内容", "a*b"])
def test_search_treats_operators_as_plain_text(
    conn: sqlite3.Connection, conversation: CanonicalConversation, query: str
) -> None:
    upsert(conn, conversation)
    assert search(conn, query) == []


def test_search_accepts_a_lone_quote(
    conn: sqlite3.Connection, conversation: CanonicalConversation
) -> None:
    upsert(conn, conversation)
    assert len(search(conn, '"')) == 1  # the code sample contains one


def test_snippets_are_safe_html(
    conn: sqlite3.Connection, conversation: CanonicalConversation
) -> None:
    message = CanonicalMessage(external_id="x", role="user", content="<script>alert(1)</script>")
    upsert(conn, with_messages(conversation, [message]))
    for query in ("alert", "al"):
        snippet = search(conn, query)[0]["snippet"]
        assert "<script>" not in snippet
        assert "&lt;script&gt;" in snippet
