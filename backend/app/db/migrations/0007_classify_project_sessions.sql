-- Local sessions that the coordinator of a Claude project started belong to a project.
-- `is_envelope` comes from app/titles.py.
UPDATE conversations SET category = 'project'
WHERE provider = 'claude' AND origin = 'local' AND category = 'code' AND is_envelope((
    SELECT m.content FROM messages m
    WHERE m.conversation_id = conversations.id AND m.role = 'user' AND m.kind = 'text'
    ORDER BY m.seq LIMIT 1
));

-- Codex creates a dated folder for each thread without a folder. See app/workspaces.py.
UPDATE conversations
SET metadata = json_set(metadata, '$.scratch_cwd', workspace), workspace = NULL
WHERE provider = 'chatgpt' AND origin = 'local' AND category = 'code'
    AND is_scratch_folder(workspace);
