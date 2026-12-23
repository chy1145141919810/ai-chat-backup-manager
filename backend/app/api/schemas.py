"""Request and response models of `/api/v1`. Keep `frontend/src/api/types.ts` in step."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.adapters.base import Category, MessageKind, Origin, Role
from app.config import DetectedPath, SourceConfig

TagName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    schema_version: int


class SyncRun(BaseModel):
    id: int
    provider: str
    status: Literal["running", "success", "partial", "failed", "skipped"]
    started_at: datetime
    finished_at: datetime | None
    seen: int
    created: int
    updated: int
    unchanged: int
    marked_missing: int
    warnings: int
    detail: str | None


class ProviderCount(BaseModel):
    provider: str
    total: int
    non_empty: int


class CategoryCount(BaseModel):
    category: Category
    total: int
    non_empty: int


class WorkspaceCount(BaseModel):
    workspace: str
    total: int
    non_empty: int


class TagCount(BaseModel):
    name: str
    count: int


class ViewCounts(BaseModel):
    all: int
    starred: int
    source_missing: int


class Stats(BaseModel):
    vault_dir: Path
    total_conversations: int
    non_empty_conversations: int
    total_messages: int
    starred_count: int
    tombstone_count: int = Field(description="Conversations whose source has disappeared")
    view_counts: ViewCounts = Field(description="Like the totals, without hidden conversations")
    provider_counts: list[ProviderCount]
    category_counts: list[CategoryCount]
    top_workspaces: list[WorkspaceCount]
    tags: list[TagCount]
    last_sync_at: datetime | None
    last_runs: list[SyncRun] = Field(description="The latest finished run of each provider")


class Attachment(BaseModel):
    id: int
    external_id: str
    filename: str
    mime_type: str | None
    size_bytes: int | None
    sha256: str | None
    source_path: str | None


class Message(BaseModel):
    id: int
    external_id: str
    seq: int
    role: Role
    kind: MessageKind
    tool_name: str | None
    model: str | None
    content: str
    created_at: datetime | None
    metadata: dict[str, Any]
    attachments: list[Attachment]


class ConversationSummary(BaseModel):
    id: int
    provider: str
    external_id: str
    origin: Origin
    category: Category
    title: str | None
    workspace: str | None
    model: str | None
    created_at: datetime | None
    updated_at: datetime | None
    message_count: int
    starred: bool
    tags: list[str]
    source_missing: bool
    missing_since: datetime | None
    first_synced_at: datetime
    last_synced_at: datetime
    is_side_conversation: bool = Field(description="Opened next to another conversation")


class ParentConversation(BaseModel):
    id: int
    title: str | None


class SideConversation(BaseModel):
    id: int
    title: str | None
    message_count: int


class ConversationDetail(ConversationSummary):
    source_path: str | None
    metadata: dict[str, Any]
    parent_conversation: ParentConversation | None
    side_conversations: list[SideConversation]
    messages: list[Message]


class ConversationPage(BaseModel):
    items: list[ConversationSummary]
    total: int
    limit: int
    offset: int


class ConversationUpdate(_Request):
    """Fields that are left out stay as they are; `tags` replaces the whole set."""

    starred: bool | None = None
    tags: list[TagName] | None = Field(default=None, max_length=50)


class SearchHit(BaseModel):
    message_id: int
    conversation_id: int
    provider: str
    title: str | None
    workspace: str | None
    role: Role
    kind: MessageKind
    created_at: datetime | None
    snippet: str = Field(description="HTML-escaped text with matches wrapped in <mark>")


class SearchPage(BaseModel):
    query: str
    items: list[SearchHit]
    total: int
    limit: int
    offset: int


class SyncRequest(_Request):
    providers: list[str] | None = Field(default=None, description="All providers when omitted")


class SyncResponse(BaseModel):
    runs: list[SyncRun]


class ImportResponse(BaseModel):
    provider: str
    seen: int
    created: int
    updated: int
    unchanged: int
    warnings: int
    detail: str | None


class ContextRequest(_Request):
    sanitize: bool = True
    include_tools: bool = False
    last_n: int | None = Field(default=None, ge=1, description="Only the latest messages")


class ContextResponse(BaseModel):
    conversation_id: int
    markdown: str
    message_count: int
    sanitized: bool


class SourceStatus(BaseModel):
    provider: str
    enabled: bool
    paths: list[Path] = Field(description="Custom paths; when set they replace detection")
    detected: list[DetectedPath]
    effective_paths: list[Path] = Field(description="What the next sync will read")


class SourcesResponse(BaseModel):
    vault_dir: Path
    config_file: Path
    sources: list[SourceStatus]


class SourcesUpdate(_Request):
    """Providers that are left out keep their settings."""

    sources: dict[str, SourceConfig]

    @field_validator("sources")
    @classmethod
    def _not_empty(cls, value: dict[str, SourceConfig]) -> dict[str, SourceConfig]:
        if not value:
            raise ValueError("at least one provider is required")
        return value
