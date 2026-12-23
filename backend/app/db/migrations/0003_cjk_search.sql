-- Index for two-character CJK words, see app/db/cjk.py. `cjk_bigrams` is registered by
-- app.db.connect(). The table stores no text of its own and no positions.
CREATE VIRTUAL TABLE messages_cjk_fts USING fts5 (
    pairs,
    content = '',
    detail = none,
    columnsize = 0,
    tokenize = 'unicode61 remove_diacritics 0'
);

CREATE TRIGGER messages_cjk_insert AFTER INSERT ON messages
BEGIN
    INSERT INTO messages_cjk_fts (rowid, pairs)
    SELECT new.id, pairs FROM (SELECT cjk_bigrams(new.content) AS pairs) WHERE pairs != '';
END;

CREATE TRIGGER messages_cjk_update AFTER UPDATE OF content ON messages
WHEN old.content IS NOT new.content
BEGIN
    INSERT INTO messages_cjk_fts (messages_cjk_fts, rowid, pairs)
    SELECT 'delete', old.id, pairs
    FROM (SELECT cjk_bigrams(old.content) AS pairs) WHERE pairs != '';
    INSERT INTO messages_cjk_fts (rowid, pairs)
    SELECT new.id, pairs FROM (SELECT cjk_bigrams(new.content) AS pairs) WHERE pairs != '';
END;

-- Fill the index for messages that are already archived.
INSERT INTO messages_cjk_fts (rowid, pairs)
SELECT id, pairs FROM (SELECT id, cjk_bigrams(content) AS pairs FROM messages) WHERE pairs != '';

-- Lets a search list its newest hits without reading the text of all the others.
CREATE INDEX idx_messages_recent ON messages (created_at, id, kind, role, conversation_id);
