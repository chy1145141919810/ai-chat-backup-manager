"""Search for two-character words, statistics, list and export options, static hosting."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app.adapters.base import CanonicalConversation, CanonicalMessage
from app.db import connect, migrate, open_database, repository, transaction
from app.db.cjk import cjk_bigrams, is_cjk_pair
from app.main import create_app


def store(conn: sqlite3.Connection, name: str, *texts: str, **fields: object) -> None:
    messages = [
        CanonicalMessage(external_id=str(i), role="user", content=text)
        for i, text in enumerate(texts)
    ]
    with transaction(conn):
        repository.upsert_conversation(
            conn,
            CanonicalConversation(external_id=name, messages=messages, **fields),
            provider="mock",
        )


def hits(conn: sqlite3.Connection, query: str, **options: object) -> list[str]:
    items, total = repository.search_messages(conn, query, limit=50, offset=0, **options)
    assert total == len(items)
    assert all("<mark>" in item["snippet"] for item in items)
    return [
        conn.execute("SELECT content FROM messages WHERE id = ?", (i["message_id"],)).fetchone()[0]
        for i in items
    ]


# --- Two-character search -------------------------------------------------------------


def test_bigrams() -> None:
    assert cjk_bigrams("中文检索 ok 单 テスト") == "スト テス 中文 文检 检索"
    assert cjk_bigrams("plain text, 一 二") == ""
    assert is_cjk_pair("中文")
    assert not any(is_cjk_pair(term) for term in ("中", "中a", "ab", "中文字", "。，"))


def test_two_character_words_match_exactly(conn: sqlite3.Connection) -> None:
    store(conn, "a", "支持中文检索", "中 文 分开", "文中倒序", "𠮷野家 test", "한국어 문장")
    assert hits(conn, "中文") == ["支持中文检索"]
    assert hits(conn, "文中") == ["文中倒序"]
    assert hits(conn, "𠮷野") == ["𠮷野家 test"]
    assert hits(conn, "문장") == ["한국어 문장"]
    assert hits(conn, "中文 检索") == ["支持中文检索"]
    assert hits(conn, "中文 倒序") == []
    assert len(hits(conn, "中")) == 3
    assert hits(conn, "中文 持") == ["支持中文检索"]


def test_two_character_words_combine_with_long_terms(conn: sqlite3.Connection) -> None:
    store(conn, "a", "数据库 migration 脚本", "数据库", "migration only")
    assert hits(conn, "migration 脚本") == ["数据库 migration 脚本"]


def test_two_character_search_does_not_scan_the_text(conn: sqlite3.Connection) -> None:
    store(conn, "a", "支持中文检索")
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    hits(conn, "中文")
    conn.set_trace_callback(None)
    searches = [s for s in statements if "messages_cjk_fts" in s and s.startswith("SELECT")]
    assert len(searches) == 2
    assert not any("LIKE" in s for s in searches)
    plan = " ".join(row["detail"] for row in conn.execute(f"EXPLAIN QUERY PLAN {searches[1]}"))
    assert "idx_messages_recent" in plan
    assert "TEMP B-TREE" not in plan


def test_index_follows_updates(conn: sqlite3.Connection) -> None:
    store(conn, "a", "旧的内容")
    store(conn, "a", "新的说明")
    assert hits(conn, "内容") == []
    assert hits(conn, "说明") == ["新的说明"]
    conn.execute("INSERT INTO messages_fts(messages_fts) VALUES ('integrity-check')")


def test_newest_messages_come_first(conn: sqlite3.Connection) -> None:
    times = {"b": "2026-01-02T00:00:00Z", "c": "2026-01-03T00:00:00Z", "a": "2026-01-01T00:00:00Z"}
    for name, at in times.items():
        message = CanonicalMessage(
            external_id="m", role="user", content=f"检索 {name}", created_at=at
        )
        with transaction(conn):
            repository.upsert_conversation(
                conn,
                CanonicalConversation(external_id=name, messages=[message]),
                provider="mock",
            )
    assert hits(conn, "检索") == ["检索 c", "检索 b", "检索 a"]


def test_existing_messages_are_indexed_by_the_migration(tmp_path: Path) -> None:
    path = tmp_path / "old" / "store"
    conn = open_database(path)
    conn.executescript(
        "DROP TRIGGER messages_cjk_insert; DROP TRIGGER messages_cjk_update;"
        "DROP TABLE messages_cjk_fts; DROP INDEX idx_messages_recent;"
    )
    store(conn, "a", "迁移之前的消息", "english only")
    conn.executescript(
        "DROP INDEX idx_conversations_category;"
        "ALTER TABLE conversations DROP COLUMN category; PRAGMA user_version = 2;"
    )
    conn.close()
    conn = connect(path)
    assert migrate(conn) == 7
    assert hits(conn, "迁移") == ["迁移之前的消息"]
    store(conn, "a", "迁移之后改写")
    assert hits(conn, "之前") == []
    conn.close()


def test_search_filters(client: TestClient) -> None:
    client.post("/api/v1/sync", json={"providers": ["mock"]})

    def total(**params: object) -> int:
        return client.get("/api/v1/search", params=params).json()["total"]

    assert total(q="sqlite_version") == 1
    assert total(q="sqlite_version", include_tools=False) == 0
    assert total(q="分词", include_tools=False) == 2
    assert total(q="分词", workspace="demo-workspace") == 2
    assert total(q="分词", workspace="another-workspace") == 0
    assert total(q="分词", starred=True) == 0
    assert total(q="分词", source_missing=False) == 2
    assert total(q="分词", tag="none") == 0


# --- Statistics and options -----------------------------------------------------------


@pytest.fixture
def with_empty(client: TestClient, source: Path) -> TestClient:
    (source / "empty.json").write_text('{"external_id": "empty"}', encoding="utf-8")
    client.post("/api/v1/sync", json={"providers": ["mock"]})
    return client


def find(client: TestClient, external_id: str) -> int:
    items = client.get("/api/v1/conversations").json()["items"]
    return next(item["id"] for item in items if item["external_id"] == external_id)


def test_stats_of_an_empty_vault(client: TestClient, tmp_path: Path) -> None:
    body = client.get("/api/v1/stats").json()
    assert body == {
        "vault_dir": str(tmp_path / "test-vault"),
        "total_conversations": 0,
        "non_empty_conversations": 0,
        "total_messages": 0,
        "starred_count": 0,
        "tombstone_count": 0,
        "view_counts": {"all": 0, "starred": 0, "source_missing": 0},
        "provider_counts": [],
        "category_counts": [],
        "top_workspaces": [],
        "tags": [],
        "last_sync_at": None,
        "last_runs": [],
    }


def test_stats(with_empty: TestClient, source: Path) -> None:
    url = f"/api/v1/conversations/{find(with_empty, 'synthetic-001')}"
    with_empty.patch(url, json={"starred": True, "tags": ["搜索", "db"]})
    (source / "react-hook.json").unlink()
    with_empty.post("/api/v1/sync", json={"providers": ["mock"]})

    body = with_empty.get("/api/v1/stats").json()
    assert (body["total_conversations"], body["non_empty_conversations"]) == (3, 2)
    assert (body["total_messages"], body["starred_count"], body["tombstone_count"]) == (7, 1, 1)
    assert body["provider_counts"] == [{"provider": "mock", "total": 3, "non_empty": 2}]
    assert body["top_workspaces"] == [
        {"workspace": "another-workspace", "total": 1, "non_empty": 1},
        {"workspace": "demo-workspace", "total": 1, "non_empty": 1},
    ]
    assert {tag["name"]: tag["count"] for tag in body["tags"]} == {"db": 1, "搜索": 1}
    assert body["last_sync_at"] is not None

    (source / "broken.json").write_text("{", encoding="utf-8")
    with_empty.post("/api/v1/sync", json={"providers": ["mock"]})
    runs = with_empty.get("/api/v1/stats").json()["last_runs"]
    assert [(run["provider"], run["status"], run["warnings"]) for run in runs] == [
        ("mock", "partial", 1)
    ]


def test_empty_conversations_can_be_hidden(with_empty: TestClient) -> None:
    url = "/api/v1/conversations"
    assert with_empty.get(url).json()["total"] == 3
    page = with_empty.get(url, params={"hide_empty": True}).json()
    assert page["total"] == 2
    assert all(item["message_count"] for item in page["items"])


def test_context_can_be_limited(with_empty: TestClient) -> None:
    url = f"/api/v1/conversations/{find(with_empty, 'synthetic-001')}/context"
    # Counted after hidden messages have been left out.
    body = with_empty.post(url, json={"last_n": 1}).json()
    assert body["message_count"] == 1
    assert "trigram 分词器" in body["markdown"]
    assert with_empty.post(url, json={"last_n": 99}).json()["message_count"] == 2
    assert with_empty.post(url, json={"last_n": 0}).status_code == 422


def test_export_can_be_sanitized(with_empty: TestClient) -> None:
    url = f"/api/v1/conversations/{find(with_empty, 'synthetic-002')}/export"
    for export_format in ("markdown", "json"):
        params = {"format": export_format}
        assert "alice" in with_empty.get(url, params=params).text
        text = with_empty.get(url, params={**params, "sanitize": True}).text
        assert "alice" not in text
        assert "[REDACTED_PATH]" in text
        if export_format == "json":
            assert len(json.loads(text)["messages"]) == 2
        else:
            assert yaml.safe_load(text.split("---\n")[1])["external_id"] == "synthetic-002"


# --- Static hosting -------------------------------------------------------------------


@pytest.fixture
def site(tmp_path: Path, registry) -> Iterator[TestClient]:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<title>app</title>", encoding="utf-8")
    (dist / "assets" / "app-1a2b.js").write_text("1", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("outside", encoding="utf-8")
    app = create_app(registry=registry, frontend_dist=dist)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client


def test_frontend_is_served_with_client_side_routes(site: TestClient) -> None:
    for path in ("/", "/conversations/12"):
        response = site.get(path)
        assert response.text == "<title>app</title>"
        assert response.headers["cache-control"] == "no-cache"
        assert "default-src 'self'" in response.headers["content-security-policy"]
    asset = site.get("/assets/app-1a2b.js")
    assert asset.text == "1"
    assert "immutable" in asset.headers["cache-control"]
    assert site.get("/assets/missing.js").status_code == 404


def test_frontend_does_not_shadow_the_api_or_leak_files(site: TestClient) -> None:
    assert site.get("/api/v1/health").json()["status"] == "ok"
    assert site.get("/api/v1/nope").json() == {"detail": "Not Found"}
    assert site.get("/openapi.json").json()["info"]
    for path in ("/%2e%2e/outside.txt", "/..%2foutside.txt", "/..%5coutside.txt"):
        assert "outside" not in site.get(path).text


def test_without_a_build_only_the_api_exists(tmp_path: Path, registry) -> None:
    app = create_app(registry=registry, frontend_dist=tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/").status_code == 404
