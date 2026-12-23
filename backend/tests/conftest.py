from __future__ import annotations

import shutil
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters import AdapterRegistry
from app.adapters.base import CanonicalConversation
from app.adapters.chatgpt import ChatGPTAdapter
from app.adapters.claude import ClaudeAdapter
from app.adapters.gemini import GeminiAdapter
from app.adapters.mock import MockAdapter
from app.config import ConfigStore, SourceConfig
from app.db import open_database
from app.main import create_app
from app.services import schedule

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point every lookup at an empty home, so tests never see the developer's own data."""
    home = tmp_path / "home"
    home.mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    for name in (
        "APPDATA",
        "XDG_CONFIG_HOME",
        "CODEX_HOME",
        "CLAUDE_CONFIG_DIR",
        "AI_CHAT_CONFIG_FILE",
        "AI_CHAT_ENABLE_MOCK",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AI_CHAT_VAULT_DIR", str(tmp_path / "test-vault"))
    return home


@pytest.fixture(autouse=True)
def no_system_scheduler(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test may reach the real scheduler. Tests of it install their own replacement."""

    def refuse(command: object) -> None:
        raise AssertionError(f"tests must not run {command}")

    monkeypatch.setattr(schedule, "run_command", refuse)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """A writable copy of the synthetic source folder."""
    return Path(shutil.copytree(FIXTURES / "mock_source", tmp_path / "source"))


@pytest.fixture
def store(source: Path) -> ConfigStore:
    store = ConfigStore()
    store.update_sources({"mock": SourceConfig(paths=[source])})
    return store


@pytest.fixture
def registry() -> AdapterRegistry:
    return AdapterRegistry([ClaudeAdapter(), ChatGPTAdapter(), GeminiAdapter(), MockAdapter()])


@pytest.fixture
def conn(store: ConfigStore) -> Iterator[sqlite3.Connection]:
    connection = open_database(store.database_path())
    yield connection
    connection.close()


@pytest.fixture
def client(store: ConfigStore, registry: AdapterRegistry) -> Iterator[TestClient]:
    with TestClient(create_app(store, registry), base_url="http://127.0.0.1") as test_client:
        yield test_client


@pytest.fixture
def conversation() -> CanonicalConversation:
    file = FIXTURES / "mock_source" / "chinese-search.json"
    return CanonicalConversation.model_validate_json(file.read_bytes())
