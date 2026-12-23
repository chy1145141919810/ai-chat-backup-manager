from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app import __version__


@pytest.fixture
def synced(client: TestClient) -> TestClient:
    response = client.post("/api/v1/sync", json={"providers": ["mock"]})
    assert response.status_code == 200
    assert response.json()["runs"][0]["status"] == "success"
    return client


def find(client: TestClient, external_id: str) -> int:
    items = client.get("/api/v1/conversations").json()["items"]
    return next(item["id"] for item in items if item["external_id"] == external_id)


def test_health(client: TestClient) -> None:
    body = client.get("/api/v1/health").json()
    assert body == {"status": "ok", "version": __version__, "schema_version": 4}


def test_foreign_host_header_is_rejected(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"Host": "attacker.example"})
    assert response.status_code == 400


def test_list_filters_and_pagination(synced: TestClient) -> None:
    def ids(**params: object) -> list[str]:
        response = synced.get("/api/v1/conversations", params=params)
        assert response.status_code == 200
        return [item["external_id"] for item in response.json()["items"]]

    assert ids() == ["synthetic-002", "synthetic-001"]
    assert ids(provider="mock", workspace="demo-workspace") == ["synthetic-001"]
    assert ids(provider="claude") == []
    assert ids(source_missing=True) == []
    page = synced.get("/api/v1/conversations", params={"limit": 1, "offset": 1}).json()
    assert (page["total"], len(page["items"])) == (2, 1)
    assert page["items"][0]["message_count"] == 5
    assert synced.get("/api/v1/conversations", params={"limit": 0}).status_code == 422


def test_star_and_tags(synced: TestClient) -> None:
    url = f"/api/v1/conversations/{find(synced, 'synthetic-001')}"
    body = synced.patch(url, json={"starred": True, "tags": ["搜索", " Work ", "work"]}).json()
    assert body["starred"] is True
    assert body["tags"] == ["Work", "搜索"]
    for params in ({"starred": True}, {"tag": "work"}, {"tag": "搜索"}):
        page = synced.get("/api/v1/conversations", params=params).json()
        assert [item["external_id"] for item in page["items"]] == ["synthetic-001"]

    assert synced.patch(url, json={"tags": []}).json()["starred"] is True
    assert synced.get(url).json()["tags"] == []
    assert synced.patch(url, json={"title": "no"}).status_code == 422
    assert synced.patch(url, json={"tags": ["  "]}).status_code == 422


def test_unknown_conversation_is_404(client: TestClient) -> None:
    base = "/api/v1/conversations/999"
    assert client.get(base).status_code == 404
    assert client.patch(base, json={"starred": True}).status_code == 404
    assert client.post(f"{base}/context").status_code == 404
    assert client.get(f"{base}/export").status_code == 404


def test_detail_contains_ordered_messages(synced: TestClient) -> None:
    body = synced.get(f"/api/v1/conversations/{find(synced, 'synthetic-001')}").json()
    assert [m["external_id"] for m in body["messages"]] == ["m1", "m2", "m3", "m4", "m5"]
    assert [a["filename"] for a in body["messages"][4]["attachments"]] == ["schema.sql"]


def test_search(synced: TestClient) -> None:
    body = synced.get("/api/v1/search", params={"q": "全文检索"}).json()
    assert body["total"] == 1
    assert "<mark>" in body["items"][0]["snippet"]
    assert synced.get("/api/v1/search", params={"q": "useEffect(()"}).json()["total"] == 1
    params = {"q": "全文检索", "provider": "claude"}
    assert synced.get("/api/v1/search", params=params).json()["total"] == 0
    assert synced.get("/api/v1/search").status_code == 422


def test_sync_flags_deleted_sources(synced: TestClient, source: Path) -> None:
    (source / "react-hook.json").unlink()
    run = synced.post("/api/v1/sync", json={"providers": ["mock"]}).json()["runs"][0]
    assert run["marked_missing"] == 1
    page = synced.get("/api/v1/conversations", params={"source_missing": True}).json()
    assert [item["external_id"] for item in page["items"]] == ["synthetic-002"]
    detail = synced.get(f"/api/v1/conversations/{page['items'][0]['id']}").json()
    assert len(detail["messages"]) == 2


def test_sync_without_a_body_covers_all_providers(client: TestClient) -> None:
    runs = client.post("/api/v1/sync").json()["runs"]
    assert [run["provider"] for run in runs] == ["claude", "chatgpt", "gemini", "mock"]
    assert client.post("/api/v1/sync", json={"providers": ["nope"]}).status_code == 422


def test_context_options(synced: TestClient) -> None:
    url = f"/api/v1/conversations/{find(synced, 'synthetic-001')}/context"
    plain = synced.post(url).json()
    assert plain["sanitized"] is True
    assert plain["message_count"] == 2
    assert "sqlite_version" not in plain["markdown"]
    assert "三元分词" not in plain["markdown"]
    tools = synced.post(url, json={"include_tools": True}).json()
    assert tools["message_count"] == 4
    assert "## Tool call: run_sql" in tools["markdown"]

    url = f"/api/v1/conversations/{find(synced, 'synthetic-002')}/context"
    assert "alice" not in synced.post(url).json()["markdown"]
    assert "alice" in synced.post(url, json={"sanitize": False}).json()["markdown"]


def test_export(synced: TestClient) -> None:
    url = f"/api/v1/conversations/{find(synced, 'synthetic-001')}/export"
    response = synced.get(url)
    assert response.headers["content-type"].startswith("text/markdown")
    assert "attachment" in response.headers["content-disposition"]
    _, header, body = response.text.split("---\n", 2)
    metadata = yaml.safe_load(header)
    assert metadata["title"] == "全文检索方案讨论"
    assert metadata["starred"] is False
    assert "def build_index(conn):" in body

    exported = json.loads(synced.get(url, params={"format": "json"}).text)
    assert len(exported["messages"]) == 5
    assert "source_path" not in exported
    assert synced.get(url, params={"format": "pdf"}).status_code == 422


def test_source_settings(client: TestClient, source: Path, tmp_path: Path) -> None:
    url = "/api/v1/settings/sources"
    before = {s["provider"]: s for s in client.get(url).json()["sources"]}
    assert before["mock"]["effective_paths"] == [str(source)]
    assert before["claude"]["detected"][0]["origin"] == "default"
    assert before["claude"]["effective_paths"] == []

    change = {"sources": {"claude": {"enabled": False, "paths": [str(tmp_path)]}}}
    after = {s["provider"]: s for s in client.put(url, json=change).json()["sources"]}
    assert after["claude"]["enabled"] is False
    assert after["claude"]["effective_paths"] == [str(tmp_path)]
    assert after["mock"] == before["mock"]

    for bad in ({"nope": {}}, {"claude": {"paths": ["relative"]}}, {}):
        assert client.put(url, json={"sources": bad}).status_code == 422


def test_no_page_loads_scripts_from_elsewhere(client: TestClient) -> None:
    for path in ("/docs", "/redoc"):
        response = client.get(path)
        assert "cdn." not in response.text
    assert client.get("/openapi.json").status_code == 200
