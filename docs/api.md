# HTTP API

All routes start with `/api/v1`. While the application runs, the OpenAPI schema is at
<http://127.0.0.1:8765/openapi.json>. There is no `/docs` page, because the usual one loads scripts
from the internet, and they could read the vault.

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Health check |
| `GET /stats` | Counts per platform, workspace and tag, and the latest sync runs. Accepts the filters of `/conversations`: platforms are counted within all other filters except `category`, categories within all other filters, workspaces and tags within everything except workspace and tag. The totals always describe the whole vault |
| `GET /conversations` | List with filters and paging; `category` is `chat`, `code` or `project`, `hide_empty=true` hides empty conversations, `hide_internal=true` those an application started by itself (subagents, Codex approval reviews, local workers of Claude projects), unless they are starred, and single Gemini exchanges that are part of an imported chat |
| `GET /conversations/{id}` | One conversation with its messages, the conversation it is a side chat of, and its own side chats |
| `PATCH /conversations/{id}` | Change the star and the tags |
| `GET /search?q=` | Full-text search with the same filters; `include_tools=false` leaves out tool output |
| `POST /sync` | Incremental sync |
| `POST /import/web` | Upload a web export: form field `file`, optionally `provider` |
| `POST /conversations/{id}/context` | Markdown for continuing elsewhere; `last_n` limits the messages |
| `GET /conversations/{id}/export?format=` | Export as `markdown` or `json`; `sanitize=true` masks secrets |
| `GET`, `PUT /settings/sources` | Read and change the source settings |

Several search words must all occur. Double quotes search for a phrase with spaces. Words of three
or more characters, and Chinese, Japanese and Korean words of two, use the index. Shorter terms are
searched message by message, which is slower in a large vault.

## Try it with synthetic data

With `AI_CHAT_ENABLE_MOCK=1` there is an additional source `mock`. Point its path in `config.toml`
to the absolute path of `backend/tests/fixtures/mock_source`, then run
`ai-chat-backup sync --provider mock`.
