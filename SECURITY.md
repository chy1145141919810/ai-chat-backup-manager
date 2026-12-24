# Security

## Reporting a vulnerability

Please report it privately with
[“Report a vulnerability”](https://github.com/chy1145141919810/ai-chat-backup-manager/security/advisories/new)
on the Security tab, not in a public issue. Describe the steps with invented data. Never attach your
vault, an export or real conversations.

This is a volunteer project without guaranteed response times. Fixes go into the latest version.

请通过上面的链接私下上报漏洞，不要公开提交 Issue，也不要附上保险库、导出包或真实对话。

## Threat model

The application runs on your computer, for one user, and has no account or password.

**It protects against**

| Threat | Measure |
| --- | --- |
| Losing history when an account is banned or a session is deleted | Append-only vault, database triggers against deletion |
| Collecting credentials by accident | Blocklist checked before a file is opened, read-only access to sources |
| Access from the network | The server only listens on `127.0.0.1` and checks the `Host` header |
| Other websites using the local API | No CORS headers, every request that changes something is rejected if it has a foreign `Origin` |
| Scripts hidden in archived conversations | Content Security Policy, no raw HTML in the interface |
| Malicious archives | Nothing is unpacked to disk, limits for size and compression ratio |
| Sharing secrets by accident | API keys, tokens and local paths are masked by default when continuing a chat |

**It does not protect against**

- **Someone with access to your user account or disk.** The vault, its snapshots and `sync.log` are
  not encrypted. Use disk encryption.
- **Other programs of yours.** Any program that runs under your account can use the local API.
- **Secrets inside conversations.** They are archived as they are. Masking only applies to text that
  you export, follows patterns, and can miss something.
- **Deleting the file.** The triggers prevent deletion through the database, not of the database.
  Keep a snapshot in another place.

The application sends nothing to the internet and has no telemetry.
