from __future__ import annotations

from pathlib import Path

import pytest

from app.config import (
    AppConfig,
    ConfigError,
    ConfigStore,
    SourceConfig,
    default_config_path,
    detect_source_paths,
)


def test_vault_dir_default_file_and_environment(
    isolated_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ConfigStore()
    monkeypatch.delenv("AI_CHAT_VAULT_DIR")
    assert store.vault_dir() == isolated_home / "AIChatVault"

    store.path.parent.mkdir(parents=True)
    store.path.write_text('vault_dir = "~/elsewhere"\n', encoding="utf-8")
    assert store.vault_dir() == isolated_home / "elsewhere"

    monkeypatch.setenv("AI_CHAT_VAULT_DIR", str(tmp_path / "override"))
    assert store.vault_dir() == tmp_path / "override"

    store.update_sources({"claude": SourceConfig(enabled=False)})
    assert "override" not in store.path.read_text(encoding="utf-8")
    assert store.load().vault_dir == isolated_home / "elsewhere"


def test_config_location_follows_the_platform() -> None:
    windows = {"USERPROFILE": "/u", "APPDATA": "/u/roaming"}
    name = Path("ai-chat-backup-manager/config.toml")
    assert default_config_path(windows, "win32") == Path("/u/roaming") / name
    assert (
        default_config_path({"HOME": "/u"}, "darwin")
        == Path("/u/Library/Application Support") / name
    )
    assert default_config_path({"HOME": "/u"}, "linux") == Path("/u/.config") / name
    assert (
        default_config_path({"HOME": "/u", "XDG_CONFIG_HOME": "/x"}, "linux") == Path("/x") / name
    )


@pytest.mark.parametrize(
    ("platform", "variable"), [("win32", "USERPROFILE"), ("darwin", "HOME"), ("linux", "HOME")]
)
def test_default_source_locations(platform: str, variable: str, tmp_path: Path) -> None:
    (tmp_path / ".codex").mkdir()
    env = {variable: str(tmp_path)}
    found = {p: detect_source_paths(p, env, platform) for p in ("claude", "chatgpt", "gemini")}
    assert [d.path for d in found["claude"]] == [tmp_path / ".claude"]
    assert [d.path for d in found["chatgpt"]] == [tmp_path / ".codex"]
    assert [d.path for d in found["gemini"]] == [tmp_path / ".gemini" / "antigravity"]
    assert found["chatgpt"][0].exists
    assert not found["claude"][0].exists


@pytest.mark.parametrize(
    ("provider", "variable"), [("chatgpt", "CODEX_HOME"), ("claude", "CLAUDE_CONFIG_DIR")]
)
def test_environment_variable_comes_first(provider: str, variable: str, tmp_path: Path) -> None:
    env = {"HOME": "/u", "USERPROFILE": "/u", variable: str(tmp_path)}
    detected = detect_source_paths(provider, env)
    assert [d.origin for d in detected] == [f"env:{variable}", "default"]
    assert detected[0].path == tmp_path


def test_relative_paths_are_rejected() -> None:
    with pytest.raises(ValueError, match="absolute"):
        SourceConfig(paths=[Path("relative/dir")])
    with pytest.raises(ValueError, match="absolute"):
        AppConfig(vault_dir=Path("relative/dir"))


def test_broken_config_is_reported_and_not_overwritten() -> None:
    store = ConfigStore()
    store.path.parent.mkdir(parents=True)
    store.path.write_text("not toml", encoding="utf-8")
    with pytest.raises(ConfigError):
        store.update_sources({"claude": SourceConfig()})
    assert store.path.read_text(encoding="utf-8") == "not toml"
