"""Reads and writes against the vault.

There is deliberately no function here that deletes conversations or messages. When a
source disappears, `mark_missing_sources` sets a flag and the content stays as it was.

Functions that write expect to be called inside `app.db.transaction`.
"""

from __future__ import annotations

import html
import json
import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Literal

from app.adapters.base import (
    CanonicalAttachment,
    CanonicalConversation,
    CanonicalMessage,
    UnchangedConversation,
)
from app.db.cjk import is_cjk_pair
from app.workspaces import is_scratch_folder

UpsertOutcome = Literal["created", "updated", "unchanged"]


def format_timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def utc_now() -> str:
    return format_timestamp(datetime.now(UTC)) or ""


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


# --- Writing conversations ------------------------------------------------------------


def upsert_conversation(
    conn: sqlite3.Connection, conversation: CanonicalConversation, *, provider: str
) -> UpsertOutcome:
    """Insert or refresh one conversation, identified by provider and external_id.

    Messages that are no longer part of the snapshot are kept. Stars and tags belong to
    the user and are never touched.
    """
    now = utc_now()
    digest = conversation.content_hash()
    existing = conn.execute(
        "SELECT id, content_hash, origin, updated_at FROM conversations "
        "WHERE provider = ? AND external_id = ?",
        (provider, conversation.external_id),
    ).fetchone()
    values = {
        "provider": provider,
        "external_id": conversation.external_id,
        "origin": conversation.origin,
        "category": conversation.category,
        "title": conversation.title,
        "workspace": conversation.workspace,
        "model": conversation.model,
        "source_path": conversation.source_path,
        "created_at": format_timestamp(conversation.created_at),
        "updated_at": format_timestamp(conversation.updated_at),
        "content_hash": digest,
        "metadata": _json(conversation.metadata),
        "now": now,
    }

    if existing is None:
        cursor = conn.execute(
            """
            INSERT INTO conversations (
                provider, external_id, origin, category, title, workspace, model, source_path,
                created_at, updated_at, content_hash, metadata, first_synced_at, last_synced_at
            ) VALUES (
                :provider, :external_id, :origin, :category, :title, :workspace, :model,
                :source_path,
                :created_at, :updated_at, :content_hash, :metadata, :now, :now
            )
            """,
            values,
        )
        _merge_messages(conn, int(cursor.lastrowid or 0), conversation.messages)
        return "created"

    if conversation.origin == "local":
        confirm_present(conn, provider, conversation.external_id)
    if existing["content_hash"] == digest:
        return "unchanged"
    if conversation.origin == existing["origin"] == "web_export" and (
        values["updated_at"] or ""
    ) < (existing["updated_at"] or ""):
        # An export older than the one imported before may still hold messages that are
        # missing here, but it must not bring back an outdated title or text.
        added = _merge_messages(conn, existing["id"], conversation.messages, only_new=True)
        return "updated" if added else "unchanged"

    conn.execute(
        """
        UPDATE conversations SET
            category = CASE WHEN origin = 'local' AND :origin != 'local' THEN category
                ELSE :category END,
            origin = CASE WHEN origin = 'local' THEN origin ELSE :origin END,
            title = COALESCE(:title, title),
            workspace = COALESCE(:workspace, workspace),
            model = COALESCE(:model, model),
            source_path = COALESCE(:source_path, source_path),
            created_at = COALESCE(created_at, :created_at),
            updated_at = COALESCE(:updated_at, updated_at),
            content_hash = :content_hash,
            metadata = CASE WHEN json_extract(metadata, '$.superseded_by') IS NULL THEN :metadata
                ELSE json_set(:metadata, '$.superseded_by',
                    json_extract(metadata, '$.superseded_by')) END,
            last_synced_at = :now
        WHERE id = :id
        """,
        {**values, "id": existing["id"]},
    )
    _merge_messages(conn, existing["id"], conversation.messages)
    return "updated"


def supersede_gemini_exchanges(conn: sqlite3.Connection) -> int:
    """Mark single exchanges that are now part of a whole chat. Returns how many are new.

    Earlier versions stored every exchange of Google Takeout as a conversation of its own.
    These stay in the vault, but give way to the chat, which takes over their stars and tags.
    An exchange with a message that the chat lacks is left alone.
    """
    found = conn.execute(
        """
        SELECT DISTINCT old.id, old.starred, chat.id AS chat_id, chat.external_id AS chat
        FROM conversations chat
        JOIN messages m ON m.conversation_id = chat.id
        JOIN conversations old ON old.provider = 'gemini'
            AND old.external_id = 'activity:' || substr(m.external_id, 1,
                instr(m.external_id, ':') - 1)
        WHERE chat.provider = 'gemini' AND chat.origin = 'web_export'
            AND chat.external_id GLOB 'web:*' AND old.origin = 'web_export'
            AND json_extract(old.metadata, '$.superseded_by') IS NULL
            AND NOT EXISTS (
                SELECT 1 FROM messages o WHERE o.conversation_id = old.id AND NOT EXISTS (
                    SELECT 1 FROM messages n
                    WHERE n.conversation_id = chat.id AND n.external_id = o.external_id))
        ORDER BY old.id, chat.id
        """
    ).fetchall()
    chats = {row["id"]: row for row in reversed(found)}  # the first chat, if there are several
    for row in chats.values():
        conn.execute(
            "UPDATE conversations SET metadata = json_set(metadata, '$.superseded_by', ?) "
            "WHERE id = ?",
            (row["chat"], row["id"]),
        )
        if row["starred"]:
            set_starred(conn, row["chat_id"], True)
        conn.execute(
            "INSERT INTO conversation_tags (conversation_id, tag_id) "
            "SELECT ?, tag_id FROM conversation_tags WHERE conversation_id = ? "
            "ON CONFLICT DO NOTHING",
            (row["chat_id"], row["id"]),
        )
    return len(chats)


def merge_order(stored: Sequence[str], incoming: Sequence[str]) -> list[str]:
    """Combine two message orders without dropping anything.

    New ids are placed next to the neighbours they have in ``incoming``. When the two have
    nothing in common, the incoming ids go to the end.
    """
    known = set(stored)
    after: dict[str, list[str]] = {}
    before: dict[str, list[str]] = {}
    leading: list[str] = []
    anchor: str | None = None
    for item in incoming:
        if item in known:
            if anchor is None:
                before[item] = leading
                leading = []
            anchor = item
        elif anchor is None:
            leading.append(item)
        else:
            after.setdefault(anchor, []).append(item)
    merged: list[str] = []
    for item in stored:
        merged += before.get(item, [])
        merged.append(item)
        merged += after.get(item, [])
    return merged + leading


def _merge_messages(
    conn: sqlite3.Connection,
    conversation_id: int,
    messages: Sequence[CanonicalMessage],
    *,
    only_new: bool = False,
) -> int:
    """Add and refresh messages. Returns how many were added."""
    stored = {
        row["external_id"]: row
        for row in conn.execute(
            "SELECT id, external_id, seq, content_hash FROM messages "
            "WHERE conversation_id = ? ORDER BY seq, id",
            (conversation_id,),
        )
    }
    order = merge_order(list(stored), [m.external_id for m in messages])
    position = {external_id: seq for seq, external_id in enumerate(order)}

    for message in messages:
        row = stored.get(message.external_id)
        digest = message.content_hash()
        if row is not None and (only_new or row["content_hash"] == digest):
            continue
        values = {
            "conversation_id": conversation_id,
            "external_id": message.external_id,
            "seq": position[message.external_id],
            "role": message.role,
            "kind": message.kind,
            "tool_name": message.tool_name,
            "model": message.model,
            "content": message.content,
            "created_at": format_timestamp(message.created_at),
            "content_hash": digest,
            "metadata": _json(message.metadata),
        }
        if row is None:
            cursor = conn.execute(
                """
                INSERT INTO messages (
                    conversation_id, external_id, seq, role, kind, tool_name, model,
                    content, created_at, content_hash, metadata
                ) VALUES (
                    :conversation_id, :external_id, :seq, :role, :kind, :tool_name, :model,
                    :content, :created_at, :content_hash, :metadata
                )
                """,
                values,
            )
            message_id = int(cursor.lastrowid or 0)
        else:
            # A message that was blanked at the source keeps its archived text.
            message_id = row["id"]
            conn.execute(
                """
                UPDATE messages SET
                    role = :role, kind = :kind,
                    tool_name = COALESCE(:tool_name, tool_name),
                    model = COALESCE(:model, model),
                    content = CASE WHEN :content = '' THEN content ELSE :content END,
                    created_at = COALESCE(:created_at, created_at),
                    content_hash = :content_hash, metadata = :metadata
                WHERE id = :id
                """,
                {**values, "id": message_id},
            )
        _upsert_attachments(conn, message_id, message.attachments)

    for external_id, row in stored.items():
        if row["seq"] != position[external_id]:
            conn.execute(
                "UPDATE messages SET seq = ? WHERE id = ?", (position[external_id], row["id"])
            )
    return len(order) - len(stored)


def _upsert_attachments(
    conn: sqlite3.Connection, message_id: int, attachments: Iterable[CanonicalAttachment]
) -> None:
    attachments = list(attachments)
    # An attachment without a fixed place, such as an artifact shown at the end of a
    # conversation, moves along with its message instead of being recorded twice.
    conn.executemany(
        """
        UPDATE attachments SET message_id = :message_id
        WHERE external_id = :external_id AND source_path = :source_path
          AND message_id != :message_id
          AND message_id IN (
              SELECT id FROM messages WHERE conversation_id =
                  (SELECT conversation_id FROM messages WHERE id = :message_id)
          )
          AND NOT EXISTS (
              SELECT 1 FROM attachments
              WHERE message_id = :message_id AND external_id = :external_id
          )
        """,
        [
            {"message_id": message_id, "external_id": a.external_id, "source_path": a.source_path}
            for a in attachments
        ],
    )
    conn.executemany(
        """
        INSERT INTO attachments (
            message_id, external_id, filename, mime_type, size_bytes, sha256, source_path
        ) VALUES (
            :message_id, :external_id, :filename, :mime_type, :size_bytes, :sha256, :source_path
        )
        ON CONFLICT (message_id, external_id) DO UPDATE SET
            filename = excluded.filename,
            mime_type = COALESCE(excluded.mime_type, mime_type),
            size_bytes = COALESCE(excluded.size_bytes, size_bytes),
            sha256 = COALESCE(excluded.sha256, sha256),
            source_path = COALESCE(excluded.source_path, source_path)
        """,
        [{"message_id": message_id, **a.model_dump()} for a in attachments],
    )


# --- Source presence ------------------------------------------------------------------


def known_external_ids(conn: sqlite3.Connection, provider: str) -> set[str]:
    """Archived conversations, except those a migration wants to be read again."""
    rows = conn.execute(
        "SELECT external_id FROM conversations WHERE provider = ? AND content_hash != ''",
        (provider,),
    )
    return {row["external_id"] for row in rows}


def confirm_present(conn: sqlite3.Connection, provider: str, external_id: str) -> None:
    """Record that a conversation still exists at its source."""
    conn.execute(
        "UPDATE conversations SET source_missing = 0, missing_since = NULL, last_synced_at = ? "
        "WHERE provider = ? AND external_id = ?",
        (utc_now(), provider, external_id),
    )


def refresh(conn: sqlite3.Connection, provider: str, event: UnchangedConversation) -> bool:
    """Take over what changed although the content did not. Returns whether anything did.

    A project replaces the folder as workspace. The folder is kept as `cwd` in the metadata
    and comes back when the conversation leaves the project.
    """
    row = conn.execute(
        "SELECT id, title, category, workspace, metadata FROM conversations "
        "WHERE provider = ? AND external_id = ? AND origin = 'local'",
        (provider, event.external_id),
    ).fetchone()
    if row is None:
        return False
    category = event.category or row["category"]
    workspace = row["workspace"]
    old = json.loads(row["metadata"])
    metadata = dict(old)
    if event.workspace and event.workspace != workspace:
        folder = metadata.pop("scratch_cwd", None) or workspace
        if folder:
            metadata.setdefault("cwd", folder)
        workspace = event.workspace
    elif category != "project" and "cwd" in metadata:
        workspace = metadata.pop("cwd")
        if is_scratch_folder(workspace):
            metadata["scratch_cwd"] = workspace
            workspace = None
    metadata = {k: v for k, v in {**metadata, **event.metadata}.items() if v is not None}
    title = event.title or row["title"]
    if (title, category, workspace, metadata) == (
        row["title"],
        row["category"],
        row["workspace"],
        old,
    ):
        return False
    # The hash covers these fields. It is replaced, so that it cannot match a later state.
    conn.execute(
        "UPDATE conversations SET title = ?, category = ?, workspace = ?, metadata = ?, "
        "content_hash = 'refreshed' WHERE id = ?",
        (title, category, workspace, _json(metadata), row["id"]),
    )
    return True


def mark_missing_sources(
    conn: sqlite3.Connection, provider: str, present_external_ids: Iterable[str]
) -> int:
    """Flag local conversations that the source no longer has. Nothing is ever deleted.

    Conversations that came from a web export have no local source and are left alone.
    Returns how many conversations were newly flagged.
    """
    present = set(present_external_ids)
    missing = [
        (utc_now(), row["id"])
        for row in conn.execute(
            "SELECT id, external_id FROM conversations "
            "WHERE provider = ? AND origin = 'local' AND source_missing = 0",
            (provider,),
        )
        if row["external_id"] not in present
    ]
    conn.executemany(
        "UPDATE conversations SET source_missing = 1, missing_since = ? WHERE id = ?", missing
    )
    return len(missing)


# --- Reading conversations ------------------------------------------------------------

_SUMMARY_COLUMNS = """
    c.id, c.provider, c.external_id, c.origin, c.category, c.title, c.workspace, c.model,
    c.created_at, c.updated_at, c.starred, c.source_missing, c.missing_since,
    c.first_synced_at, c.last_synced_at, c.source_path, c.metadata,
    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
"""


_NOT_EMPTY = "EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.id)"

# Threads that an application started by itself: subagents, the approval reviews of Codex,
# workers of Claude projects, and local ones the user never wrote in. Imports are the user's
# own choice, and a star is a sign that the user cares anyway. What became part of another
# conversation is hidden in any case, because that one has taken over the star.
_INTERNAL = """
    SELECT i.id FROM conversations i
    WHERE json_extract(i.metadata, '$.superseded_by') IS NOT NULL OR i.starred = 0 AND (
        json_extract(i.metadata, '$.parent_thread_id') IS NOT NULL
        OR json_extract(i.metadata, '$.parent_session_id') IS NOT NULL
        OR json_extract(i.metadata, '$.coordinator_worker') = 1
        OR (i.provider = 'chatgpt' AND i.origin = 'local'
            AND i.title = 'Guardian review' COLLATE NOCASE)
        OR (i.origin = 'local'
            AND EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = i.id)
            AND NOT EXISTS (
                SELECT 1 FROM messages m WHERE m.conversation_id = i.id AND m.role = 'user'))
    )
"""


def _workspace_key(column: str) -> str:
    """SQL that makes spellings of one folder equal: slashes, and case on Windows."""
    path = f"RTRIM(REPLACE({column}, '\\', '/'), '/')"
    return (
        f"CASE WHEN {path} GLOB '[A-Za-z]:*' OR {path} GLOB '//*' "
        f"THEN LOWER({path}) ELSE {path} END"
    )


@dataclass(frozen=True)
class ConversationFilter:
    provider: str | None = None
    workspace: str | None = None
    tag: str | None = None
    starred: bool | None = None
    source_missing: bool | None = None
    hide_empty: bool = False
    hide_internal: bool = False
    category: str | None = None

    def where(self) -> tuple[str, list[Any]]:
        clauses, params = ["1 = 1"], []
        for column in ("provider", "category", "starred", "source_missing"):
            value = getattr(self, column)
            if value is not None:
                clauses.append(f"c.{column} = ?")
                params.append(value)
        if self.workspace is not None:
            clauses.append(f"{_workspace_key('c.workspace')} = {_workspace_key('?')}")
            params += [self.workspace] * _workspace_key("?").count("?")
        if self.tag is not None:
            clauses.append(
                "EXISTS (SELECT 1 FROM conversation_tags ct JOIN tags t ON t.id = ct.tag_id "
                "WHERE ct.conversation_id = c.id AND t.name = ?)"
            )
            params.append(self.tag)
        if self.hide_empty:
            clauses.append(_NOT_EMPTY)
        if self.hide_internal:
            clauses.append(f"c.id NOT IN ({_INTERNAL})")
        return " AND ".join(clauses), params


def _conversation(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    tags = conn.execute(
        "SELECT t.name FROM conversation_tags ct JOIN tags t ON t.id = ct.tag_id "
        "WHERE ct.conversation_id = ? ORDER BY t.name",
        (row["id"],),
    )
    metadata = json.loads(row["metadata"])
    return {
        **dict(row),
        "metadata": metadata,
        "is_side_conversation": bool(metadata.get("side_parent_id")),
        "tags": [tag["name"] for tag in tags],
    }


def list_conversations(
    conn: sqlite3.Connection, filters: ConversationFilter, *, limit: int, offset: int
) -> tuple[list[dict[str, Any]], int]:
    # Only fixed column names are interpolated; every value is a bound parameter.
    where, params = filters.where()
    total = conn.execute(
        f"SELECT COUNT(*) FROM conversations c WHERE {where}",  # noqa: S608
        params,
    ).fetchone()[0]
    rows = conn.execute(
        f"SELECT {_SUMMARY_COLUMNS} FROM conversations c WHERE {where} "  # noqa: S608
        "ORDER BY COALESCE(c.updated_at, c.created_at, c.first_synced_at) DESC, c.id DESC "
        "LIMIT ? OFFSET ?",
        [*params, limit, offset],
    ).fetchall()
    return [_conversation(conn, row) for row in rows], total


def get_conversation(conn: sqlite3.Connection, conversation_id: int) -> dict[str, Any] | None:
    """Return a conversation with its messages and attachments, or None."""
    row = conn.execute(
        f"SELECT {_SUMMARY_COLUMNS} FROM conversations c WHERE c.id = ?",  # noqa: S608
        (conversation_id,),
    ).fetchone()
    if row is None:
        return None
    attachments: dict[int, list[dict[str, Any]]] = {}
    for item in conn.execute(
        "SELECT a.* FROM attachments a JOIN messages m ON m.id = a.message_id "
        "WHERE m.conversation_id = ? ORDER BY a.id",
        (conversation_id,),
    ):
        attachments.setdefault(item["message_id"], []).append(dict(item))
    messages = [
        {
            **dict(message),
            "metadata": json.loads(message["metadata"]),
            "attachments": attachments.get(message["id"], []),
        }
        for message in conn.execute(
            "SELECT id, external_id, seq, role, kind, tool_name, model, content, created_at, "
            "metadata FROM messages WHERE conversation_id = ? ORDER BY seq, id",
            (conversation_id,),
        )
    ]
    conversation = _conversation(conn, row)
    return {**conversation, **_related(conn, conversation), "messages": messages}


def _related(conn: sqlite3.Connection, conversation: dict[str, Any]) -> dict[str, Any]:
    """The conversation that a side chat belongs to, and the side chats of a conversation."""
    parent = conn.execute(
        "SELECT id, title FROM conversations WHERE provider = ? AND external_id = ? AND id != ?",
        (
            conversation["provider"],
            conversation["metadata"].get("side_parent_id"),
            conversation["id"],
        ),
    ).fetchone()
    children = conn.execute(
        "SELECT c.id, c.title, "  # noqa: S608
        "(SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count "
        "FROM conversations c "
        "WHERE c.provider = ? AND json_extract(c.metadata, '$.side_parent_id') = ? "
        f"AND c.id != ? AND {_NOT_EMPTY} AND c.id NOT IN ({_INTERNAL}) "
        "ORDER BY COALESCE(c.created_at, c.first_synced_at), c.id",
        (conversation["provider"], conversation["external_id"], conversation["id"]),
    )
    return {
        "parent_conversation": dict(parent) if parent else None,
        "side_conversations": [dict(child) for child in children],
    }


def conversation_exists(conn: sqlite3.Connection, conversation_id: int) -> bool:
    row = conn.execute("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
    return row is not None


# --- User annotations -----------------------------------------------------------------


def set_starred(conn: sqlite3.Connection, conversation_id: int, starred: bool) -> None:
    conn.execute("UPDATE conversations SET starred = ? WHERE id = ?", (starred, conversation_id))


def set_tags(conn: sqlite3.Connection, conversation_id: int, tags: Iterable[str]) -> None:
    """Replace the conversation's tags."""
    conn.execute("DELETE FROM conversation_tags WHERE conversation_id = ?", (conversation_id,))
    for tag in tags:
        conn.execute("INSERT INTO tags (name) VALUES (?) ON CONFLICT DO NOTHING", (tag,))
        conn.execute(
            "INSERT INTO conversation_tags (conversation_id, tag_id) "
            "SELECT ?, id FROM tags WHERE name = ? ON CONFLICT DO NOTHING",
            (conversation_id, tag),
        )


# --- Search ---------------------------------------------------------------------------

_TRIGRAM_LENGTH = 3
_SNIPPET_TOKENS = 48
_SNIPPET_CONTEXT = 24
# Control characters stand in for the highlight tags until the text has been escaped.
_OPEN, _CLOSE = "\x02", "\x03"


def parse_query(query: str) -> list[str]:
    """Split on whitespace; a "quoted phrase" stays together."""
    terms = (quoted or word for quoted, word in re.findall(r'"([^"]+)"|(\S+)', query))
    return [term.strip() for term in terms if term.strip()]


def _highlight(snippet: str) -> str:
    return html.escape(snippet).replace(_OPEN, "<mark>").replace(_CLOSE, "</mark>")


def _plain_snippet(content: str, term: str) -> str:
    """Build a snippet for terms that are too short for the trigram index."""
    match = re.search(re.escape(term), content, re.IGNORECASE)
    if match is None:
        return _highlight(content[: 2 * _SNIPPET_CONTEXT])
    start, end = match.span()
    left, right = max(0, start - _SNIPPET_CONTEXT), end + _SNIPPET_CONTEXT
    return _highlight(
        ("…" if left else "")
        + content[left:start]
        + _OPEN
        + content[start:end]
        + _CLOSE
        + content[end:right]
        + ("…" if right < len(content) else "")
    )


def search_messages(
    conn: sqlite3.Connection,
    query: str,
    *,
    filters: ConversationFilter | None = None,
    include_tools: bool = True,
    limit: int,
    offset: int,
) -> tuple[list[dict[str, Any]], int]:
    """Find messages that contain every term of ``query``.

    Terms of three or more characters use the trigram index and are ranked by relevance.
    Two-character CJK words use an index of their own. Anything shorter falls back to a
    substring scan. Without a trigram term, the newest messages come first.
    """
    terms = parse_query(query)
    if not terms:
        return [], 0
    indexed = [term for term in terms if len(term) >= _TRIGRAM_LENGTH]
    pairs = [term for term in terms if is_cjk_pair(term)]
    scanned = [term for term in terms if len(term) < _TRIGRAM_LENGTH and not is_cjk_pair(term)]

    where, conditions = (filters or ConversationFilter()).where()
    clauses, params = [where], conditions
    if indexed:
        clauses.append("messages_fts MATCH ?")
        params.append(" AND ".join('"' + term.replace('"', '""') + '"' for term in indexed))
    if pairs:
        clauses.append(
            "m.id IN (SELECT rowid FROM messages_cjk_fts WHERE messages_cjk_fts MATCH ?)"
        )
        params.append(" AND ".join(f'"{term}"' for term in pairs))
    for term in scanned:
        clauses.append("m.content LIKE ? ESCAPE '\\'")
        params.append("%" + re.sub(r"([\\%_])", r"\\\1", term) + "%")
    if not include_tools:
        clauses.append("m.role != 'tool' AND m.kind NOT IN ('tool_call', 'tool_result')")

    if indexed:
        source = (
            "messages_fts JOIN messages m ON m.id = messages_fts.rowid "
            "JOIN conversations c ON c.id = m.conversation_id"
        )
        snippet = f"snippet(messages_fts, 0, char(2), char(3), '…', {_SNIPPET_TOKENS})"
        order = "messages_fts.rank, m.id DESC"
    else:
        # Walking this index in order touches the text of the returned messages only. The
        # planner cannot know how large message texts are, so the plan is spelled out.
        source = (
            "messages m INDEXED BY idx_messages_recent "
            "CROSS JOIN conversations c ON c.id = m.conversation_id"
        )
        snippet, order = "m.content", "m.created_at DESC, m.id DESC"
    condition = " AND ".join(clauses)

    # Only fixed fragments are interpolated; every value is a bound parameter.
    total = conn.execute(
        f"SELECT COUNT(*) FROM {source} WHERE {condition}",  # noqa: S608
        params,
    ).fetchone()[0]
    rows = conn.execute(
        "SELECT m.id AS message_id, m.conversation_id, c.provider, c.title, c.workspace, "  # noqa: S608
        f"m.role, m.kind, m.created_at, {snippet} AS snippet "
        f"FROM {source} WHERE {condition} ORDER BY {order} LIMIT ? OFFSET ?",
        [*params, limit, offset],
    ).fetchall()
    return [
        {
            **dict(row),
            "snippet": _highlight(row["snippet"])
            if indexed
            else _plain_snippet(row["snippet"], (pairs or scanned)[0]),
        }
        for row in rows
    ], total


# --- Statistics -----------------------------------------------------------------------


def _count_by(
    conn: sqlite3.Connection, column: str, filters: ConversationFilter
) -> list[dict[str, Any]]:
    where, params = filters.where()
    rows = conn.execute(
        f"SELECT c.{column}, COUNT(*) AS total, "  # noqa: S608
        f"COALESCE(SUM({_NOT_EMPTY}), 0) AS non_empty FROM conversations c "
        f"WHERE c.{column} IS NOT NULL AND {where} "
        f"GROUP BY c.{column} ORDER BY total DESC, c.{column}",
        params,
    )
    return [dict(row) for row in rows]


def _workspace_counts(
    conn: sqlite3.Connection, filters: ConversationFilter, selected: str | None, limit: int
) -> list[dict[str, Any]]:
    """Folders with their counts. Different spellings of one folder are added up.

    The selected folder keeps its spelling and is listed even beyond the limit, so that a
    caller can tell from its absence that it has no conversations.
    """
    keys = dict(
        conn.execute(
            f"SELECT DISTINCT c.workspace, {_workspace_key('c.workspace')} "  # noqa: S608
            "FROM conversations c WHERE c.workspace IS NOT NULL"
        ).fetchall()
    )
    merged: dict[str, dict[str, Any]] = {}
    for row in _count_by(conn, "workspace", filters):  # the most frequent spelling comes first
        known = merged.setdefault(keys[row["workspace"]], {**row, "total": 0, "non_empty": 0})
        known["total"] += row["total"]
        known["non_empty"] += row["non_empty"]
    ranked = sorted(merged.items(), key=lambda item: (-item[1]["total"], item[0]))
    key = None
    if selected is not None:
        expression = _workspace_key("?")
        key = conn.execute(
            f"SELECT {expression}",
            [selected] * expression.count("?"),
        ).fetchone()[0]
        if key in merged:
            merged[key]["workspace"] = selected
    return [row for rank, (name, row) in enumerate(ranked) if rank < limit or name == key]


def vault_stats(
    conn: sqlite3.Connection,
    filters: ConversationFilter | None = None,
    *,
    workspaces: int = 20,
) -> dict[str, Any]:
    """Counts for the overview. Conversations without messages are counted separately.

    ``filters`` narrows the lists only: platforms by everything except platform and category,
    categories by everything except the category, folders and tags by everything except
    folder and tag. The totals describe the whole vault, and ``view_counts`` what is left of
    it when hidden conversations are left out.
    """
    filters = filters or ConversationFilter()
    flags = conn.execute(
        f"SELECT COUNT(*) AS total, COALESCE(SUM({_NOT_EMPTY}), 0) AS non_empty, "  # noqa: S608
        "COALESCE(SUM(starred), 0) AS starred, "
        "COALESCE(SUM(source_missing), 0) AS missing FROM conversations c"
    ).fetchone()
    shown, shown_params = ConversationFilter(
        hide_empty=filters.hide_empty, hide_internal=filters.hide_internal
    ).where()
    views = conn.execute(
        'SELECT COUNT(*) AS "all", COALESCE(SUM(starred), 0) AS starred, '  # noqa: S608
        f"COALESCE(SUM(source_missing), 0) AS source_missing FROM conversations c WHERE {shown}",
        shown_params,
    ).fetchone()
    context = replace(filters, workspace=None, tag=None)
    tag_where, tag_params = context.where()
    return {
        "total_conversations": flags["total"],
        "non_empty_conversations": flags["non_empty"],
        "total_messages": conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0],
        "starred_count": flags["starred"],
        "tombstone_count": flags["missing"],
        "view_counts": dict(views),
        "provider_counts": _count_by(
            conn, "provider", replace(filters, provider=None, category=None)
        ),
        "category_counts": _count_by(conn, "category", replace(filters, category=None)),
        "top_workspaces": _workspace_counts(conn, context, filters.workspace, workspaces),
        "tags": [
            dict(row)
            for row in conn.execute(
                "SELECT t.name, COUNT(*) AS count FROM tags t "  # noqa: S608
                "JOIN conversation_tags ct ON ct.tag_id = t.id "
                f"JOIN conversations c ON c.id = ct.conversation_id WHERE {tag_where} "
                "GROUP BY t.id ORDER BY count DESC, t.name",
                tag_params,
            )
        ],
        "last_sync_at": conn.execute(
            "SELECT MAX(finished_at) FROM sync_runs WHERE status IN ('success', 'partial')"
        ).fetchone()[0],
        "last_runs": [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM sync_runs WHERE id IN (SELECT MAX(id) FROM sync_runs "
                "WHERE status NOT IN ('running', 'skipped') GROUP BY provider) ORDER BY provider"
            )
        ],
    }


# --- Sync runs ------------------------------------------------------------------------


@dataclass
class SyncCounts:
    seen: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    marked_missing: int = 0
    warnings: int = 0
    notes: list[str] = field(default_factory=list)


def start_sync_run(conn: sqlite3.Connection, provider: str) -> int:
    cursor = conn.execute(
        "INSERT INTO sync_runs (provider, status, started_at) VALUES (?, 'running', ?)",
        (provider, utc_now()),
    )
    return int(cursor.lastrowid or 0)


def finish_sync_run(
    conn: sqlite3.Connection, run_id: int, status: str, counts: SyncCounts
) -> dict[str, Any]:
    conn.execute(
        "UPDATE sync_runs SET status = ?, finished_at = ?, seen = ?, created = ?, updated = ?, "
        "unchanged = ?, marked_missing = ?, warnings = ?, detail = ? WHERE id = ?",
        (
            status,
            utc_now(),
            counts.seen,
            counts.created,
            counts.updated,
            counts.unchanged,
            counts.marked_missing,
            counts.warnings,
            "\n".join(counts.notes) or None,
            run_id,
        ),
    )
    return dict(conn.execute("SELECT * FROM sync_runs WHERE id = ?", (run_id,)).fetchone())


def last_successful_sync(conn: sqlite3.Connection, provider: str) -> datetime | None:
    """When the last complete scan of ``provider`` started."""
    row = conn.execute(
        "SELECT MAX(started_at) AS at FROM sync_runs WHERE provider = ? AND status = 'success'",
        (provider,),
    ).fetchone()
    return datetime.fromisoformat(row["at"]) if row["at"] else None
