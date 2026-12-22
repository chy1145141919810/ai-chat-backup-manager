-- Timestamps are UTC text in the form 2026-01-31T08:15:00.000000Z, so they sort correctly.

CREATE TABLE conversations (
    id              INTEGER PRIMARY KEY,
    provider        TEXT    NOT NULL,
    external_id     TEXT    NOT NULL,
    origin          TEXT    NOT NULL DEFAULT 'local' CHECK (origin IN ('local', 'web_export')),
    title           TEXT,
    workspace       TEXT,
    model           TEXT,
    source_path     TEXT,
    created_at      TEXT,
    updated_at      TEXT,
    content_hash    TEXT    NOT NULL,
    metadata        TEXT    NOT NULL DEFAULT '{}',
    starred         INTEGER NOT NULL DEFAULT 0 CHECK (starred IN (0, 1)),
    source_missing  INTEGER NOT NULL DEFAULT 0 CHECK (source_missing IN (0, 1)),
    missing_since   TEXT,
    first_synced_at TEXT    NOT NULL,
    last_synced_at  TEXT    NOT NULL,
    UNIQUE (provider, external_id)
);

CREATE INDEX idx_conversations_updated ON conversations (updated_at DESC);
CREATE INDEX idx_conversations_workspace ON conversations (workspace);

CREATE TABLE messages (
    id              INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations (id),
    external_id     TEXT    NOT NULL,
    seq             INTEGER NOT NULL,
    role            TEXT    NOT NULL CHECK (role IN ('system', 'user', 'assistant', 'tool')),
    kind            TEXT    NOT NULL DEFAULT 'text'
                    CHECK (kind IN ('text', 'thinking', 'tool_call', 'tool_result')),
    tool_name       TEXT,
    model           TEXT,
    content         TEXT    NOT NULL,
    created_at      TEXT,
    content_hash    TEXT    NOT NULL,
    metadata        TEXT    NOT NULL DEFAULT '{}',
    UNIQUE (conversation_id, external_id)
);

CREATE INDEX idx_messages_order ON messages (conversation_id, seq);

-- M0 records attachment metadata only; files are not copied into the vault yet.
CREATE TABLE attachments (
    id              INTEGER PRIMARY KEY,
    message_id      INTEGER NOT NULL REFERENCES messages (id),
    external_id     TEXT    NOT NULL,
    filename        TEXT    NOT NULL,
    mime_type       TEXT,
    size_bytes      INTEGER,
    sha256          TEXT,
    source_path     TEXT,
    UNIQUE (message_id, external_id)
);

CREATE TABLE tags (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);

CREATE TABLE conversation_tags (
    conversation_id INTEGER NOT NULL REFERENCES conversations (id),
    tag_id          INTEGER NOT NULL REFERENCES tags (id),
    PRIMARY KEY (conversation_id, tag_id)
) WITHOUT ROWID;

CREATE INDEX idx_conversation_tags_tag ON conversation_tags (tag_id);

CREATE TABLE sync_runs (
    id              INTEGER PRIMARY KEY,
    provider        TEXT    NOT NULL,
    status          TEXT    NOT NULL
                    CHECK (status IN ('running', 'success', 'partial', 'failed', 'skipped')),
    started_at      TEXT    NOT NULL,
    finished_at     TEXT,
    seen            INTEGER NOT NULL DEFAULT 0,
    created         INTEGER NOT NULL DEFAULT 0,
    updated         INTEGER NOT NULL DEFAULT 0,
    unchanged       INTEGER NOT NULL DEFAULT 0,
    marked_missing  INTEGER NOT NULL DEFAULT 0,
    detail          TEXT
);

CREATE INDEX idx_sync_runs_provider ON sync_runs (provider, started_at DESC);

-- Append-only guarantee: archived history cannot be deleted, not even by accident.
CREATE TRIGGER conversations_no_delete BEFORE DELETE ON conversations
BEGIN
    SELECT RAISE(ABORT, 'conversations are append-only');
END;

CREATE TRIGGER messages_no_delete BEFORE DELETE ON messages
BEGIN
    SELECT RAISE(ABORT, 'messages are append-only');
END;

CREATE TRIGGER attachments_no_delete BEFORE DELETE ON attachments
BEGIN
    SELECT RAISE(ABORT, 'attachments are append-only');
END;

-- Full-text index. The trigram tokenizer matches substrings, which suits both Chinese
-- text (no word boundaries) and code fragments.
CREATE VIRTUAL TABLE messages_fts USING fts5 (
    content,
    content = 'messages',
    content_rowid = 'id',
    tokenize = 'trigram'
);

CREATE TRIGGER messages_fts_insert AFTER INSERT ON messages
BEGIN
    INSERT INTO messages_fts (rowid, content) VALUES (new.id, new.content);
END;

CREATE TRIGGER messages_fts_update AFTER UPDATE OF content ON messages
BEGIN
    INSERT INTO messages_fts (messages_fts, rowid, content)
    VALUES ('delete', old.id, old.content);
    INSERT INTO messages_fts (rowid, content) VALUES (new.id, new.content);
END;
