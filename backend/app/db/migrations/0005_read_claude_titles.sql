-- Titles that the user gave a Claude Code session are now read as well. They can be in files
-- that have not changed since the last sync, so an empty hash asks the next sync to read
-- those sessions once more. Titles and messages are left alone here.
UPDATE conversations SET content_hash = '' WHERE provider = 'claude' AND origin = 'local';
