-- Titles of archived Claude Code sessions that begin with markup of the application. Files
-- that have not changed are not read again, and some no longer exist, so the archived
-- messages are used. `prompt_title` and `fallback_title` come from app/titles.py.
UPDATE conversations SET title = COALESCE(
    (
        SELECT found FROM (
            SELECT prompt_title(content) AS found, seq, id FROM messages
            WHERE conversation_id = conversations.id AND role = 'user' AND kind = 'text'
        ) WHERE found IS NOT NULL ORDER BY seq, id LIMIT 1
    ),
    (
        SELECT found FROM (
            SELECT fallback_title(content) AS found, seq, id FROM messages
            WHERE conversation_id = conversations.id AND role = 'user' AND kind = 'text'
        ) WHERE found IS NOT NULL ORDER BY seq, id LIMIT 1
    )
)
WHERE provider = 'claude' AND origin = 'local'
    AND (title GLOB '<[a-z]*' OR title LIKE '%<system-reminder>%');
