"""Other websites can reach the local API through the browser, but must not change anything."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

WRITES = [
    ("POST", "/api/v1/sync"),
    ("POST", "/api/v1/import/web"),
    ("POST", "/api/v1/conversations/1/context"),
    ("PATCH", "/api/v1/conversations/1"),
    ("PUT", "/api/v1/settings/sources"),
]


def test_the_list_above_is_complete(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    found = {
        (method.upper(), path.replace("{conversation_id}", "1"))
        for path, methods in paths.items()
        for method in methods
        if method != "get"
    }
    assert found == set(WRITES)


@pytest.mark.parametrize(("method", "path"), WRITES)
def test_only_the_own_interface_can_write(client: TestClient, method: str, path: str) -> None:
    def status(**headers: str) -> int:
        return client.request(method, path, json={}, headers=headers).status_code

    for origin in ("https://example.com", "null", "http://localhost.example.com", "http://[bad"):
        assert status(Origin=origin) == 403, origin
    allowed = status()  # without a browser; what comes back depends on the route
    assert allowed != 403
    assert status(Origin="http://127.0.0.1:8765") == allowed
    assert status(Origin="http://localhost:5173") == allowed


def test_a_refused_sync_does_not_start(client: TestClient) -> None:
    refused = client.post("/api/v1/sync", headers={"Origin": "https://example.com"})
    assert refused.status_code == 403
    assert client.get("/api/v1/stats").json()["last_runs"] == []


def test_reading_is_left_to_the_browser(client: TestClient) -> None:
    """Without CORS headers the browser keeps the answer from the other website."""
    answer = client.get("/api/v1/stats", headers={"Origin": "https://example.com"})
    assert answer.status_code == 200
    assert "access-control-allow-origin" not in answer.headers
