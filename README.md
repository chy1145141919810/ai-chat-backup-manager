# AI Chat Backup Manager

**English** | [简体中文](README.zh-CN.md)

[![CI](https://github.com/chy1145141919810/ai-chat-backup-manager/actions/workflows/ci.yml/badge.svg)](https://github.com/chy1145141919810/ai-chat-backup-manager/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](backend/pyproject.toml)

**Anti-ban, append-only local vault for AI chat history.**

Your chats with Claude, ChatGPT and Gemini live on someone else's server, or in a tool folder
that cleans up after itself. An account can be banned, a session can be deleted. This project
copies the history into one SQLite file on your own computer and never deletes anything from it.

![Main window with a conversation whose source has been deleted](docs/screenshots/en/main-dark.webp)

*All conversations in the screenshots are made up.*

## What makes it different

Most tools for chat history are viewers: when the source is gone, so is what they show.

- **Append-only.** When a conversation disappears at the source, the vault keeps it and marks it.
  Database triggers reject every attempt to delete conversations, messages or attachment records.
- **Coding agents and web chats together.** It archives the local sessions of Claude Code, Codex
  and Antigravity, and imports the official exports of Claude, ChatGPT and Gemini.
- **Search that works for Chinese.** Full-text search in Chinese and English, usually answered in
  well under a second, including two-character words and code fragments.
- **Continue anywhere.** Pack a conversation as Markdown and paste it into another AI. API keys,
  tokens and local paths are masked by default.
- **Runs by itself.** A silent scheduled sync, a health check and live backups are built in.
- **English and Chinese interface.** It follows your browser, and one click switches it.

| Continue a chat elsewhere, with secrets masked | Import an official web export |
| --- | --- |
| ![Context packer with masked key and path](docs/screenshots/en/continue-context.webp) | ![Import dialog](docs/screenshots/en/import-light.webp) |

## Quick start

You need Python 3.11 or newer, and nothing else. The package from the
[releases page](https://github.com/chy1145141919810/ai-chat-backup-manager/releases) already contains
the web interface.

**1. Install** it with [pipx](https://pipx.pypa.io) or [uv](https://docs.astral.sh/uv/):

```bash
pipx install https://github.com/chy1145141919810/ai-chat-backup-manager/releases/download/v0.1.0/ai_chat_backup_manager-0.1.0-py3-none-any.whl
```

```bash
uv tool install https://github.com/chy1145141919810/ai-chat-backup-manager/releases/download/v0.1.0/ai_chat_backup_manager-0.1.0-py3-none-any.whl
```

Plain pip works too. Use a virtual environment for it:

```bash
python -m venv ai-chat-backup
source ai-chat-backup/bin/activate   # Windows PowerShell: ai-chat-backup\Scripts\Activate.ps1
pip install https://github.com/chy1145141919810/ai-chat-backup-manager/releases/download/v0.1.0/ai_chat_backup_manager-0.1.0-py3-none-any.whl
```

**2. Start** it. This opens <http://127.0.0.1:8765> in your browser:

```bash
ai-chat-backup serve --open
```

**3. Click “Sync now”.** The first sync reads your whole history and can take minutes. Later ones
only read what changed.

To change the code or build it yourself, see [Build from source](#build-from-source).

## Supported platforms

| | Local source, read automatically | Web export, imported by you |
| --- | --- | --- |
| **Claude** | Claude Code: `~/.claude` or `CLAUDE_CONFIG_DIR` | `.zip` (chats or projects) or `conversations.json` |
| **ChatGPT** | Codex: `~/.codex` or `CODEX_HOME`, including `.jsonl.zst` | `.zip`, `conversations.json` or `conversations-000.json` |
| **Gemini** | Antigravity: `~/.gemini/antigravity` | Google Takeout `.zip`, `MyActivity.json` or `MyActivity.html` |

Import in the interface, or with `ai-chat-backup import <file>`. The platform is recognised from
the content. Importing the same export again adds nothing twice and keeps your stars and tags.

How to get an export:

- **ChatGPT:** Settings → Data controls → Export data.
- **Claude:** Settings → Privacy → Export data. If you get a `manifest-*.json` first, open its
  links and import `conversations-*.zip` (chats) and `claude_code_cloud-*.zip` (projects with their
  coordinator and threads).
- **Gemini:** [Google Takeout](https://takeout.google.com) → My Activity → only Gemini Apps.
  Choose JSON if you can.

What is not archived:

- Files and images. The vault stores their names and sizes, not their content.
- Older versions of edited ChatGPT messages. Only the branch that ChatGPT shows is imported.
- The chat of some entries in Google Takeout. It lists single questions with their answers. Those
  that link to a chat are put together again; the others, such as a canvas, are kept one by one.

The Claude and Gemini (Google Takeout) importers have been checked with real exports. The ChatGPT
importer has so far only been tested with synthetic files. If one of your exports does not work,
please [open an issue](https://github.com/chy1145141919810/ai-chat-backup-manager/issues/new/choose),
without attaching the export.

## Backup guide

### Sync on a schedule

```bash
ai-chat-backup schedule show               # print the job, change nothing
ai-chat-backup schedule install --every 60 # sync every 60 minutes
ai-chat-backup schedule status
ai-chat-backup schedule remove
```

The job belongs to your user account and uses the Windows Task Scheduler (without a console
window), launchd on macOS or `systemd --user` on Linux. It runs while you are logged in and writes
to `sync.log` in the vault folder, which is limited to about 2 MB in two files.

The job remembers the vault folder and the paths that were set when you installed it. Run
`schedule install` again after you move the vault or this project.

### Check and copy the vault

```bash
ai-chat-backup verify                      # exit code 1 if something is wrong
ai-chat-backup snapshot /path/to/folder    # creates vault-<date>-<time>.db there
ai-chat-backup verify /path/to/folder/vault-20260101-120000.db
```

Do not copy `vault.db` by hand while the application is running: recent changes may still be in
`vault.db-wal`. `snapshot` makes one complete file even during a sync, and never overwrites an
existing one. To restore, stop the application and put the snapshot in the vault folder as
`vault.db`, after moving away the old `vault.db`, `vault.db-wal` and `vault.db-shm`.

**A snapshot is not encrypted.** Put it on an encrypted drive, or encrypt it before it goes to a
cloud folder.

## How it works

```mermaid
flowchart LR
    subgraph Sources["Sources (read-only)"]
        A[Claude Code]
        B[Codex]
        C[Antigravity]
        D[Web exports<br/>zip / json / html]
    end
    subgraph Local["Your computer"]
        E[Provider adapters<br/>skip credential files]
        F[(Append-only vault<br/>SQLite + FTS5)]
        G[API on 127.0.0.1]
        H[Web interface]
        I[Snapshot file]
    end
    A & B & C -->|scheduled or manual sync| E
    D -->|import| E
    E --> F
    F --> G --> H
    F -->|snapshot| I
    H -->|masked Markdown| J[Any other AI]
```

## Security and privacy

- **Zero telemetry.** The application makes no requests to the internet. The server only listens on
  `127.0.0.1`.
- **Read-only collection.** A sync never changes or adds files in the source folders.
- **Credential blocklist.** `auth.json`, `.credentials.json`, `.env`, private keys and similar
  files are never opened.
- **Protected interface.** A Content Security Policy blocks foreign scripts, and archived HTML is
  shown as text. Uploads that come from other websites are rejected.
- **Careful imports.** Archives are never unpacked to disk, and size limits stop zip bombs.
- **Not encrypted.** Anyone who can read your files can read the vault. Use disk encryption.

Masking follows patterns and cannot find every secret, so read a text before you share it. The
threat model and how to report a problem are in [SECURITY.md](SECURITY.md).

## Commands and configuration

| Command | Purpose |
| --- | --- |
| `ai-chat-backup serve [--port 8765] [--open]` | Start the application, `--open` shows it in your browser |
| `ai-chat-backup sync [--provider claude]` | Sync now |
| `ai-chat-backup import <file>` | Import a web export |
| `ai-chat-backup sources` | Show which folders a sync reads |
| `ai-chat-backup schedule …` | Scheduled sync, see above |
| `ai-chat-backup verify [file]` | Check the vault or a snapshot |
| `ai-chat-backup snapshot <path>` | Copy the vault into one file |
| `ai-chat-backup init` | Create or upgrade the vault |

`aicbm` is a short form of the same command.

The vault is in `~/AIChatVault`. The variable `AI_CHAT_VAULT_DIR` or an optional `config.toml`
changes that:

```toml
vault_dir = "~/AIChatVault"

[sources.claude]
enabled = true
paths = []                       # empty means automatic

[sources.chatgpt]
paths = ["~/some-other-folder"]  # replaces the automatic path
```

It belongs in `%APPDATA%\ai-chat-backup-manager\` on Windows, in
`~/Library/Application Support/ai-chat-backup-manager/` on macOS and in
`~/.config/ai-chat-backup-manager/` on Linux. `AI_CHAT_CONFIG_FILE` points to another file.

The HTTP API is described in [docs/api.md](docs/api.md).

## Build from source

You need Python 3.11+ and Node.js 22.12+.

```bash
git clone https://github.com/chy1145141919810/ai-chat-backup-manager.git
cd ai-chat-backup-manager/frontend
npm ci
npm run build

cd ../backend
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e .
ai-chat-backup serve --open
```

To build the package that the releases contain, run this in the main folder. The result is in
`backend/dist/`:

```bash
python -m pip install build
python scripts/build_wheel.py
```

## Add a provider

An adapter turns the files of one platform into a common format. Storage, search and the interface
then work without changes.

1. Subclass `BaseProviderAdapter` from
   [`backend/app/adapters/base.py`](backend/app/adapters/base.py) and register it in
   `backend/app/adapters/__init__.py`.
2. Implement `scan_incremental()` for local files, `parse_web_export()` for exports, or both.
3. Call `is_sensitive_path()` before opening any file, and never write to the source.
4. Give every conversation and message a stable `external_id`, so that nothing is stored twice.
5. Test with invented data in `backend/tests/fixtures/`. Never use real chats, not even edited ones.

`mock.py` is the smallest complete example. The full rules are in [CONTRIBUTING.md](CONTRIBUTING.md).
You can also [request a platform](https://github.com/chy1145141919810/ai-chat-backup-manager/issues/new/choose).

## License

[MIT](LICENSE)
