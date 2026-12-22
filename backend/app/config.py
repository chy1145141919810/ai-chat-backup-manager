"""Configuration loading and cross-platform source discovery.

Nothing here contains a machine-specific path: every location is derived from the
environment, the current user's home directory, or the user's own ``config.toml``.
"""

from __future__ import annotations

import os
import sys
import tempfile
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import tomli_w
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

ENV_VAULT_DIR = "AI_CHAT_VAULT_DIR"
ENV_CONFIG_FILE = "AI_CHAT_CONFIG_FILE"
ENV_ENABLE_MOCK = "AI_CHAT_ENABLE_MOCK"

DEFAULT_VAULT_DIRNAME = "AIChatVault"
DATABASE_FILENAME = "vault.db"

# provider -> (environment variable holding the root, default location below home)
SOURCE_LOCATIONS: dict[str, tuple[str | None, tuple[str, ...]]] = {
    "claude": ("CLAUDE_CONFIG_DIR", (".claude",)),
    "chatgpt": ("CODEX_HOME", (".codex",)),
    "gemini": (None, (".gemini", "antigravity")),
}


class ConfigError(RuntimeError):
    """The configuration file cannot be used as it is."""


def home_dir(env: Mapping[str, str] | None = None, platform: str | None = None) -> Path:
    """Return the user's home directory, honouring the platform's own variable."""
    env = os.environ if env is None else env
    platform = platform or sys.platform
    value = env.get("USERPROFILE" if platform == "win32" else "HOME")
    return Path(value) if value else Path.home()


def expand_path(value: str | Path, env: Mapping[str, str] | None = None) -> Path:
    """Expand a leading ``~`` against :func:`home_dir`."""
    text = str(value).strip()
    if text == "~":
        return home_dir(env)
    if text.startswith(("~/", "~\\")):
        return home_dir(env) / text[2:]
    return Path(text)


def default_config_path(env: Mapping[str, str] | None = None, platform: str | None = None) -> Path:
    env = os.environ if env is None else env
    platform = platform or sys.platform
    if override := env.get(ENV_CONFIG_FILE):
        return expand_path(override, env)
    home = home_dir(env, platform)
    if platform == "win32":
        base = Path(env["APPDATA"]) if env.get("APPDATA") else home / "AppData" / "Roaming"
    elif platform == "darwin":
        base = home / "Library" / "Application Support"
    else:
        base = Path(env["XDG_CONFIG_HOME"]) if env.get("XDG_CONFIG_HOME") else home / ".config"
    return base / "ai-chat-backup-manager" / "config.toml"


class DetectedPath(BaseModel):
    """A location where a provider's data may live on this machine."""

    path: Path
    origin: str = Field(description="`env:<NAME>` or `default`")
    exists: bool


def detect_source_paths(
    provider: str, env: Mapping[str, str] | None = None, platform: str | None = None
) -> list[DetectedPath]:
    """List candidate locations for ``provider``, most specific first.

    The default location is still reported when the environment variable is set, because
    history written before the variable was introduced stays behind in the old place.
    """
    env = os.environ if env is None else env
    if provider not in SOURCE_LOCATIONS:
        return []
    variable, default_parts = SOURCE_LOCATIONS[provider]
    candidates: list[tuple[Path, str]] = []
    if variable and env.get(variable):
        candidates.append((expand_path(env[variable], env), f"env:{variable}"))
    candidates.append((home_dir(env, platform).joinpath(*default_parts), "default"))

    detected: list[DetectedPath] = []
    for path, origin in candidates:
        if all(path != known.path for known in detected):
            detected.append(DetectedPath(path=path, origin=origin, exists=path.is_dir()))
    return detected


class SourceConfig(BaseModel):
    """User settings for one provider. A non-empty ``paths`` replaces auto-detection."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    paths: list[Path] = Field(default_factory=list)

    @field_validator("paths")
    @classmethod
    def _absolute_paths(cls, value: list[Path]) -> list[Path]:
        result: list[Path] = []
        for item in value:
            path = expand_path(item)
            if not path.is_absolute():
                raise ValueError(f"source path must be absolute or start with '~': {item}")
            if path not in result:
                result.append(path)
        return result


class AppConfig(BaseModel):
    """The contents of ``config.toml``."""

    vault_dir: Path | None = None
    sources: dict[str, SourceConfig] = Field(default_factory=dict)

    @field_validator("vault_dir")
    @classmethod
    def _absolute_vault(cls, value: Path | None) -> Path | None:
        if value is None:
            return None
        path = expand_path(value)
        if not path.is_absolute():
            raise ValueError("vault_dir must be absolute or start with '~'")
        return path


class ConfigStore:
    """Reads and writes ``config.toml``.

    Environment overrides are applied on access and never written back to the file.
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_config_path()

    def load(self) -> AppConfig:
        try:
            return AppConfig.model_validate(self._read_raw())
        except ValidationError as exc:
            raise ConfigError(f"Invalid configuration in {self.path}: {exc}") from exc

    def vault_dir(self) -> Path:
        if override := os.environ.get(ENV_VAULT_DIR):
            path = expand_path(override)
            if not path.is_absolute():
                raise ConfigError(f"{ENV_VAULT_DIR} must be an absolute path")
            return path
        return self.load().vault_dir or home_dir() / DEFAULT_VAULT_DIRNAME

    def database_path(self) -> Path:
        return self.vault_dir() / DATABASE_FILENAME

    def source(self, provider: str) -> SourceConfig:
        return self.load().sources.get(provider, SourceConfig())

    def update_sources(self, sources: Mapping[str, SourceConfig]) -> None:
        """Replace the given providers' settings and keep everything else in the file."""
        self.load()  # refuse to rewrite a file we cannot understand
        raw = self._read_raw()
        section = raw.setdefault("sources", {})
        for provider, config in sources.items():
            section[provider] = config.model_dump(mode="json")
        self._write_raw(raw)

    def _read_raw(self) -> dict[str, Any]:
        try:
            with self.path.open("rb") as handle:
                return tomllib.load(handle)
        except FileNotFoundError:
            return {}
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
            raise ConfigError(f"Cannot parse {self.path}: {exc}") from exc

    def _write_raw(self, raw: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".config-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as handle:
                tomli_w.dump(raw, handle)
            Path(temporary).replace(self.path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
