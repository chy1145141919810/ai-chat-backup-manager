# Changelog

## 0.1.0 (unreleased)

First public version.

### Archive

- Append-only SQLite vault. Conversations that disappear at the source are kept and marked.
- Incremental, read-only sync of Claude Code, Codex and Antigravity.
- Import of the official exports of ChatGPT, Claude and Gemini (Google Takeout), with automatic
  recognition of the platform.
- ChatGPT: the invisible reference marks of the web app are removed from answers, projects are
  recognised in exports from 2026, and group chats (`group_chats.json`) are imported.
- The importers of all three platforms have been checked with real exports.
- Google Takeout: entries that only log an action are left out, images are listed as attachments,
  and the notes about attachments no longer end up in the prompt. Questions and answers that link to
  the same chat become one conversation; entries without a link, such as a canvas, stay on their own.
  Exchanges that were imported one by one before are hidden, and the chat takes over their stars and
  tags.
- Import of Claude projects (`claude_code_cloud-*.zip`): one conversation for the timeline with the
  coordinator and one for each thread.
- Titles as shown in the apps: thread names of Codex and custom titles of Claude Code. A new name
  is taken over even if the conversation itself has not changed.

### Use

- Installs without Node.js: the wheel of a release contains the web interface. `serve --open` shows
  it in the browser.
- Web interface with three panes, light and dark themes, stars, tags and filters.
- The interface is available in English and Chinese. It follows the browser until you switch it.
- Categories within each platform: chats, sessions of the coding tool, and projects. Codex threads
  carry the name of their project, threads of Claude projects the title the coordinator gave them.
  Local sessions that only worked for a Claude project are hidden by default.
  Folders that Claude Desktop or Codex created for a single session are not listed as workspaces.
- Side chats of Codex and Antigravity are marked, with links to and from the conversation they
  belong to.
- Messages that an application sent in the user's name are folded with the other steps.
- Thinking and tool calls are summed up in one line and can be hidden or expanded.
- Empty and internal conversations (subagents, Codex approval reviews) stay in the vault but are
  hidden from the list by default.
- Titles of Claude Code sessions skip the markup that the application adds to prompts. Titles
  that are already in the vault are corrected once, from the archived messages.
- Full-text search in Chinese and English, including two-character words.
- Export as Markdown or JSON, and a context packer that masks secrets and local paths.

### Maintenance

- `schedule`: silent scheduled sync on Windows, macOS and Linux.
- `verify`: read-only health check of the vault or a snapshot.
- `snapshot`: complete copy of the vault while it is in use.

### Known limits

- Files and images are not copied, only their names and sizes.
