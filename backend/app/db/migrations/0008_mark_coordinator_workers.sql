-- Local sessions that worked for a Claude project repeat what the project itself holds.
-- The mark keeps them out of the default list; nothing is deleted.
UPDATE conversations
SET metadata = json_set(metadata, '$.coordinator_worker', json('true'))
WHERE provider = 'claude' AND origin = 'local' AND category = 'project';
