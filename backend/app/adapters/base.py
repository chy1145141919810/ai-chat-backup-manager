"""The contract every provider adapter implements, and the models it produces."""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.config import DetectedPath, detect_source_paths


def _to_utc(value: datetime) -> datetime:
    """Normalise to UTC; a timestamp without a zone is taken to be UTC already."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


UtcDatetime = Annotated[datetime, AfterValidator(_to_utc)]
Role = Literal["system", "user", "assistant", "tool"]
MessageKind = Literal["text", "thinking", "tool_call", "tool_result"]
Origin = Literal["local", "web_export"]
Category = Literal["chat", "code", "project"]


def _digest(payload: Any) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _require_unique(ids: Sequence[str], what: str) -> None:
    if len(set(ids)) != len(ids):
        raise ValueError(f"{what} must have unique external_id values")


class _Canonical(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CanonicalAttachment(_Canonical):
    external_id: str = Field(min_length=1)
    filename: str
    mime_type: str | None = None
    size_bytes: int | None = Field(default=None, ge=0)
    sha256: str | None = None
    source_path: str | None = None


class CanonicalMessage(_Canonical):
    """One entry of a conversation. Tool calls and results are messages of their own."""

    external_id: str = Field(min_length=1, description="Stable within the conversation")
    role: Role
    kind: MessageKind = "text"
    content: str
    tool_name: str | None = None
    model: str | None = None
    created_at: UtcDatetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    attachments: list[CanonicalAttachment] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_attachments(self) -> CanonicalMessage:
        _require_unique([a.external_id for a in self.attachments], "attachments")
        return self

    def content_hash(self) -> str:
        return _digest(self.model_dump(mode="json"))


class CanonicalConversation(_Canonical):
    external_id: str = Field(min_length=1, description="Stable within the provider")
    origin: Origin = "local"
    category: Category = "code"
    title: str | None = None
    workspace: str | None = None
    model: str | None = None
    source_path: str | None = None
    created_at: UtcDatetime | None = None
    updated_at: UtcDatetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    messages: list[CanonicalMessage] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_messages(self) -> CanonicalConversation:
        _require_unique([m.external_id for m in self.messages], "messages")
        return self

    def content_hash(self) -> str:
        """Hash everything that is stored, so any change at the source is noticed."""
        return _digest(self.model_dump(mode="json"))


class UnchangedConversation(_Canonical):
    """Still present at the source, but not modified since the previous sync.

    The other fields are what the application keeps elsewhere and can change on its own.
    They are given if they are known without reading the content; None means unknown.
    """

    external_id: str = Field(min_length=1)
    title: str | None = None
    category: Category | None = None
    workspace: str | None = Field(default=None, description="Only a project, never a folder")
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Entries to replace; None removes one"
    )


class ScanWarning(_Canonical):
    """Part of the source could not be read, so the scan does not cover everything."""

    message: str


ScanEvent = CanonicalConversation | UnchangedConversation | ScanWarning


class BaseProviderAdapter(ABC):
    provider_id: ClassVar[str]

    def detect_default_paths(self) -> list[DetectedPath]:
        """Candidate source locations on this machine, whether or not they exist."""
        return detect_source_paths(self.provider_id)

    @abstractmethod
    def scan_incremental(
        self, paths: Sequence[Path], since: datetime | None
    ) -> Iterator[ScanEvent]:
        """Walk ``paths`` read-only and report every conversation found there.

        Yield a ``CanonicalConversation`` with its full content when it may have changed
        since ``since`` (always when ``since`` is None), and an ``UnchangedConversation``
        otherwise. Conversations that are reported in neither way are flagged as missing
        from the source, unless the scan yielded a ``ScanWarning``.

        Check every file with ``app.security.is_sensitive_path`` before opening it.
        """

    @abstractmethod
    def parse_web_export(self, export: Path) -> Iterator[CanonicalConversation | ScanWarning]:
        """Read an official data export and yield conversations with origin `web_export`.

        Open it with `app.adapters.exports.ExportFile`, never by unpacking it. Raise
        `ExportError` when the file is unusable, and yield a ``ScanWarning`` when only a
        part of it is. ``source_path`` stays empty, because uploads have no lasting path.
        """
