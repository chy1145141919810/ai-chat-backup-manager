-- What a conversation is: a chat, a session of a coding tool, or part of a project.
ALTER TABLE conversations ADD COLUMN category TEXT NOT NULL DEFAULT 'code'
    CHECK (category IN ('chat', 'code', 'project'));

UPDATE conversations SET category = CASE WHEN external_id LIKE 'cloud:%' THEN 'project' ELSE 'chat' END
WHERE origin = 'web_export';

CREATE INDEX idx_conversations_category ON conversations (provider, category);

-- Folders that Claude Desktop creates for a single session are not workspaces. The path moves
-- to the metadata. `is_scratch_folder` comes from app/workspaces.py.
UPDATE conversations
SET metadata = json_set(metadata, '$.scratch_cwd', workspace), workspace = NULL
WHERE provider = 'claude' AND origin = 'local' AND is_scratch_folder(workspace);
