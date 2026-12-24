"""The `/api/v1` routes."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from app import __version__
from app.adapters import AdapterRegistry
from app.adapters.base import Category
from app.adapters.exports import ExportError
from app.api import schemas
from app.api.uploads import receive_upload
from app.config import ConfigStore
from app.db import connect, repository, schema_version, transaction
from app.services import importer, markdown, sync


def refuse_other_websites(request: Request) -> None:
    """Browsers let any website send forms to this address, but they add where it came from.

    Programs such as curl send no `Origin` and are not affected.
    """
    origin = request.headers.get("origin")
    if origin is None or request.method in ("GET", "HEAD", "OPTIONS"):
        return
    try:
        host = urlsplit(origin).hostname
    except ValueError:
        host = None
    if host not in ("127.0.0.1", "localhost"):
        raise HTTPException(403, "Requests from other websites are not allowed")


router = APIRouter(prefix="/api/v1", dependencies=[Depends(refuse_other_websites)])


def get_store(request: Request) -> ConfigStore:
    return request.app.state.store


def get_registry(request: Request) -> AdapterRegistry:
    return request.app.state.registry


def get_connection(request: Request) -> Iterator[sqlite3.Connection]:
    conn = connect(request.app.state.database_path)
    try:
        yield conn
    finally:
        conn.close()


def get_filters(
    provider: str | None = None,
    workspace: str | None = None,
    tag: str | None = None,
    starred: bool | None = None,
    source_missing: bool | None = None,
    hide_empty: bool = False,
    hide_internal: bool = False,
    category: Category | None = None,
) -> repository.ConversationFilter:
    return repository.ConversationFilter(
        provider, workspace, tag, starred, source_missing, hide_empty, hide_internal, category
    )


Store = Annotated[ConfigStore, Depends(get_store)]
Registry = Annotated[AdapterRegistry, Depends(get_registry)]
Connection = Annotated[sqlite3.Connection, Depends(get_connection)]
Filters = Annotated[repository.ConversationFilter, Depends(get_filters)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


def _require_conversation(conn: sqlite3.Connection, conversation_id: int) -> dict[str, Any]:
    conversation = repository.get_conversation(conn, conversation_id)
    if conversation is None:
        raise HTTPException(404, "Conversation not found")
    return conversation


def _require_providers(registry: AdapterRegistry, providers: list[str]) -> None:
    unknown = sorted(name for name in providers if name not in registry)
    if unknown:
        raise HTTPException(422, f"Unknown provider: {', '.join(unknown)}")


@router.get("/health")
def health(conn: Connection) -> schemas.Health:
    return schemas.Health(version=__version__, schema_version=schema_version(conn))


@router.get("/stats", response_model=schemas.Stats)
def stats(request: Request, conn: Connection, filters: Filters) -> dict[str, Any]:
    counts = repository.vault_stats(conn, filters)
    return {"vault_dir": request.app.state.database_path.parent, **counts}


@router.get("/conversations", response_model=schemas.ConversationPage)
def list_conversations(
    conn: Connection,
    filters: Filters,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    items, total = repository.list_conversations(conn, filters, limit=limit, offset=offset)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/conversations/{conversation_id}", response_model=schemas.ConversationDetail)
def get_conversation(conversation_id: int, conn: Connection) -> dict[str, Any]:
    return _require_conversation(conn, conversation_id)


@router.patch("/conversations/{conversation_id}", response_model=schemas.ConversationDetail)
def update_conversation(
    conversation_id: int, body: schemas.ConversationUpdate, conn: Connection
) -> dict[str, Any]:
    with transaction(conn):
        if not repository.conversation_exists(conn, conversation_id):
            raise HTTPException(404, "Conversation not found")
        if body.starred is not None:
            repository.set_starred(conn, conversation_id, body.starred)
        if body.tags is not None:
            repository.set_tags(conn, conversation_id, body.tags)
    return _require_conversation(conn, conversation_id)


@router.get("/search", response_model=schemas.SearchPage)
def search(
    conn: Connection,
    q: Annotated[str, Query(min_length=1, max_length=500)],
    filters: Filters,
    include_tools: bool = True,
    limit: Limit = 20,
    offset: Offset = 0,
) -> dict[str, Any]:
    items, total = repository.search_messages(
        conn,
        q,
        filters=filters,
        include_tools=include_tools,
        limit=limit,
        offset=offset,
    )
    return {"query": q, "items": items, "total": total, "limit": limit, "offset": offset}


@router.post("/sync", response_model=schemas.SyncResponse)
def run_sync(
    request: Request,
    conn: Connection,
    registry: Registry,
    store: Store,
    body: schemas.SyncRequest | None = None,
) -> dict[str, Any]:
    providers = body.providers if body else None
    _require_providers(registry, providers or [])
    lock = request.app.state.sync_lock
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "A sync is already running")
    try:
        return {"runs": sync.sync_providers(conn, registry, store, providers)}
    finally:
        lock.release()


_UPLOAD_FORM = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {
                        "file": {"type": "string", "format": "binary"},
                        "provider": {
                            "type": "string",
                            "enum": [importer.AUTO, *importer.WEB_PROVIDERS],
                            "default": importer.AUTO,
                        },
                    },
                }
            }
        },
    }
}


@router.post("/import/web", response_model=schemas.ImportResponse, openapi_extra=_UPLOAD_FORM)
async def import_web(request: Request, conn: Connection, registry: Registry) -> dict[str, Any]:
    async with receive_upload(request, importer.MAX_UPLOAD_BYTES) as (path, provider):
        return await run_in_threadpool(_import, request, conn, registry, path, provider)


def _import(
    request: Request, conn: sqlite3.Connection, registry: AdapterRegistry, path: Path, provider: str
) -> dict[str, Any]:
    lock = request.app.state.sync_lock
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "正在同步或导入，请等它完成后再试")
    try:
        return importer.import_web_export(conn, registry, path, provider)
    except ExportError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        lock.release()


@router.post("/conversations/{conversation_id}/context")
def create_context(
    conversation_id: int, conn: Connection, body: schemas.ContextRequest | None = None
) -> schemas.ContextResponse:
    options = body or schemas.ContextRequest()
    text, count = markdown.continuation_context(
        _require_conversation(conn, conversation_id),
        sanitize=options.sanitize,
        include_tools=options.include_tools,
        last_n=options.last_n,
    )
    return schemas.ContextResponse(
        conversation_id=conversation_id,
        markdown=text,
        message_count=count,
        sanitized=options.sanitize,
    )


@router.get("/conversations/{conversation_id}/export", response_class=Response)
def export_conversation(
    conversation_id: int,
    conn: Connection,
    format: Literal["markdown", "json"] = "markdown",
    sanitize: bool = False,
) -> Response:
    conversation = _require_conversation(conn, conversation_id)
    if format == "json":
        detail = schemas.ConversationDetail.model_validate(conversation).model_dump(mode="json")
        record = markdown.export_record(detail)
        if sanitize:
            record = markdown.sanitized(record)
        content = json.dumps(record, ensure_ascii=False, indent=2)
        media_type, extension = "application/json", "json"
    else:
        content = markdown.export_markdown(
            markdown.sanitized(conversation) if sanitize else conversation
        )
        media_type, extension = "text/markdown", "md"
    filename = f"{conversation['provider']}-{conversation_id}.{extension}"
    return Response(
        content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _sources(registry: AdapterRegistry, store: ConfigStore) -> schemas.SourcesResponse:
    statuses = []
    for adapter in registry:
        source = store.source(adapter.provider_id)
        statuses.append(
            schemas.SourceStatus(
                provider=adapter.provider_id,
                enabled=source.enabled,
                paths=source.paths,
                detected=adapter.detect_default_paths(),
                effective_paths=sync.effective_paths(adapter, source),
            )
        )
    return schemas.SourcesResponse(
        vault_dir=store.vault_dir(), config_file=store.path, sources=statuses
    )


@router.get("/settings/sources")
def get_sources(registry: Registry, store: Store) -> schemas.SourcesResponse:
    return _sources(registry, store)


@router.put("/settings/sources")
def put_sources(
    body: schemas.SourcesUpdate, registry: Registry, store: Store
) -> schemas.SourcesResponse:
    _require_providers(registry, list(body.sources))
    store.update_sources(body.sources)
    return _sources(registry, store)
