# AI Chat Backup Manager

[English](README.md) | **简体中文**

[![CI](https://github.com/chy1145141919810/ai-chat-backup-manager/actions/workflows/ci.yml/badge.svg)](https://github.com/chy1145141919810/ai-chat-backup-manager/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](backend/pyproject.toml)

**防封号、只增不删的 AI 聊天记录本地保险库。**

你和 Claude、ChatGPT、Gemini 的对话存在别人的服务器上，或者存在会自动清理的工具目录里。账号可能被封，
会话可能被删。这个项目把聊天记录集中保存到你电脑上的一个 SQLite 文件里，并且从不删除其中的内容。

![主界面，打开的对话在源端已被删除](docs/screenshots/main-dark.webp)

*截图中的对话全部是虚构的。*

## 有什么不同

多数聊天记录工具只是查看器：源文件没了，能看的内容也就没了。

- **只增不删。** 源端的对话消失后，保险库会保留内容并加上标记。数据库触发器会拒绝删除对话、消息和附件记录。
- **编程工具和网页对话放在一起。** 既归档 Claude Code、Codex、Antigravity 的本地会话，也能导入
  Claude、ChatGPT、Gemini 的官方导出包。
- **中文检索好用。** 支持中英文全文检索，通常远不到一秒就有结果，两个字的词和代码片段也能搜。
- **换个平台接着聊。** 把对话打包成 Markdown，粘贴到另一个 AI 里继续。默认遮盖 API Key、Token 和本机路径。
- **自动运行。** 自带定时静默同步、完整性校验和在线热备份。
- **中英文界面。** 默认跟随浏览器语言，点一下即可切换。

| 跨平台续聊，自动脱敏 | 导入官方网页导出包 |
| --- | --- |
| ![续聊打包器，密钥和路径已遮盖](docs/screenshots/continue-context.webp) | ![导入弹窗](docs/screenshots/import-light.webp) |

## 快速开始

只需要 Python 3.11 或更高版本，不需要 Node.js。
[Releases 页面](https://github.com/chy1145141919810/ai-chat-backup-manager/releases)的安装包已经包含网页界面。

**1. 安装。** 推荐使用 [pipx](https://pipx.pypa.io) 或 [uv](https://docs.astral.sh/uv/)：

```bash
pipx install https://github.com/chy1145141919810/ai-chat-backup-manager/releases/download/v0.1.0/ai_chat_backup_manager-0.1.0-py3-none-any.whl
```

```bash
uv tool install https://github.com/chy1145141919810/ai-chat-backup-manager/releases/download/v0.1.0/ai_chat_backup_manager-0.1.0-py3-none-any.whl
```

也可以直接用 pip，建议装在虚拟环境里：

```bash
python -m venv ai-chat-backup
source ai-chat-backup/bin/activate   # Windows PowerShell: ai-chat-backup\Scripts\Activate.ps1
pip install https://github.com/chy1145141919810/ai-chat-backup-manager/releases/download/v0.1.0/ai_chat_backup_manager-0.1.0-py3-none-any.whl
```

**2. 启动。** 浏览器会自动打开 <http://127.0.0.1:8765>：

```bash
ai-chat-backup serve --open
```

**3. 点击“立即增量同步”。** 首次同步要读取全部历史，可能需要几分钟，之后只读取有变化的会话。

想修改代码或自己构建，见[从源码开发](#从源码开发)。

## 支持的平台

| | 本地来源，自动读取 | 网页导出，手动导入 |
| --- | --- | --- |
| **Claude** | Claude Code：`~/.claude` 或 `CLAUDE_CONFIG_DIR` | `.zip`（常规聊天或项目）或 `conversations.json` |
| **ChatGPT** | Codex：`~/.codex` 或 `CODEX_HOME`，包括 `.jsonl.zst` | `.zip`、`conversations.json` 或 `conversations-000.json` |
| **Gemini** | Antigravity：`~/.gemini/antigravity` | Google Takeout 的 `.zip`、`MyActivity.json` 或 `MyActivity.html` |

可以在界面里导入，也可以运行 `ai-chat-backup import <文件>`。平台根据内容自动识别。重复导入不会产生重复对话，
也不会改动星标和标签。

获取导出包：

- **ChatGPT：** 设置 → 数据管理 → 导出数据。
- **Claude：** 设置 → 隐私 → 导出数据。如果先拿到 `manifest-*.json`，请打开其中的链接，再分别导入
  `conversations-*.zip`（常规聊天）和 `claude_code_cloud-*.zip`（项目的协调者对话与讨论串）。
- **Gemini：** [Google Takeout](https://takeout.google.com) → 我的活动 → 只选 Gemini 应用，格式建议选 JSON。

以下内容不会归档：

- 文件和图片本身。保险库只记录名称、大小等信息。
- ChatGPT 中编辑前的旧消息。只导入 ChatGPT 当前显示的分支。
- Google Takeout 中少数记录的对话归属。它记录的是一问一答，带有会话链接的问答会自动合并为多轮对话，
  没有会话链接的记录（如独立的 Canvas）各自保留为一条。

Claude 和 Gemini（Google Takeout）的导入已用真实导出包验证，ChatGPT 的导入目前只用合成文件测试过。如果你的导出包无法导入，欢迎
[提交 Issue](https://github.com/chy1145141919810/ai-chat-backup-manager/issues/new/choose)，但请不要附上导出包。

## 备份指南

### 定时静默同步

```bash
ai-chat-backup schedule show               # 只显示任务内容，不做任何修改
ai-chat-backup schedule install --every 60 # 每 60 分钟同步一次
ai-chat-backup schedule status
ai-chat-backup schedule remove
```

任务只属于当前用户。Windows 使用任务计划程序（不会弹出黑框），macOS 使用 launchd，Linux 使用
`systemd --user`。任务在你登录期间运行，日志写入保险库目录的 `sync.log`，新旧两个文件合计约 2 MB 封顶。

任务会记住安装时生效的保险库目录和来源路径。移动保险库或本项目后，请重新运行 `schedule install`。

### 校验和热备份

```bash
ai-chat-backup verify                      # 发现问题时退出码为 1
ai-chat-backup snapshot /path/to/folder    # 在该目录生成 vault-<日期>-<时间>.db
ai-chat-backup verify /path/to/folder/vault-20260101-120000.db
```

程序运行时不要手动复制 `vault.db`，因为最近的改动可能还在 `vault.db-wal` 里。`snapshot` 在同步过程中也能生成
一份完整的单文件副本，并且不会覆盖已有文件。恢复时先关闭程序，移走旧的 `vault.db`、`vault.db-wal` 和
`vault.db-shm`，再把副本放进保险库目录并命名为 `vault.db`。

**副本没有加密。** 请放在加密的硬盘上，或者先加密再放进网盘同步目录。

## 工作原理

```mermaid
flowchart LR
    subgraph Sources["数据来源（只读）"]
        A[Claude Code]
        B[Codex]
        C[Antigravity]
        D[网页导出包<br/>zip / json / html]
    end
    subgraph Local["你的电脑"]
        E[Provider Adapter<br/>跳过凭据文件]
        F[(只增不删的保险库<br/>SQLite + FTS5)]
        G[127.0.0.1 上的 API]
        H[网页界面]
        I[热备份文件]
    end
    A & B & C -->|定时或手动同步| E
    D -->|导入| E
    E --> F
    F --> G --> H
    F -->|snapshot| I
    H -->|脱敏后的 Markdown| J[其他 AI]
```

## 安全与隐私

- **零遥测。** 程序不会向互联网发送任何请求，服务只监听 `127.0.0.1`。
- **只读采集。** 同步不会修改源目录，也不会在里面留下文件。
- **凭据黑名单。** `auth.json`、`.credentials.json`、`.env`、私钥等文件不会被打开。
- **界面防护。** 内容安全策略（CSP）会拦截外来脚本，归档的 HTML 只当作文字显示。来自其他网站的上传会被拒绝。
- **安全导入。** 压缩包不会解压到磁盘，大小限制可以防止压缩炸弹。
- **没有加密。** 能读取你文件的人也能读取保险库，建议开启磁盘加密。

脱敏基于规则匹配，不能保证找出所有敏感信息，分享前请自己再检查一遍。威胁模型和漏洞上报方式见
[SECURITY.md](SECURITY.md)。

## 命令与配置

| 命令 | 作用 |
| --- | --- |
| `ai-chat-backup serve [--port 8765] [--open]` | 启动程序，加 `--open` 会自动打开浏览器 |
| `ai-chat-backup sync [--provider claude]` | 立即同步 |
| `ai-chat-backup import <文件>` | 导入网页导出包 |
| `ai-chat-backup sources` | 查看同步时会读取哪些目录 |
| `ai-chat-backup schedule …` | 定时同步，见上文 |
| `ai-chat-backup verify [文件]` | 校验保险库或备份文件 |
| `ai-chat-backup snapshot <路径>` | 把保险库备份成一个文件 |
| `ai-chat-backup init` | 创建或升级保险库 |

`aicbm` 是同一命令的简写。

保险库默认在 `~/AIChatVault`，可以用环境变量 `AI_CHAT_VAULT_DIR` 或可选的 `config.toml` 修改：

```toml
vault_dir = "~/AIChatVault"

[sources.claude]
enabled = true
paths = []                       # 留空表示自动探测

[sources.chatgpt]
paths = ["~/some-other-folder"]  # 填写后会替代自动探测
```

配置文件的位置：Windows 为 `%APPDATA%\ai-chat-backup-manager\`，macOS 为
`~/Library/Application Support/ai-chat-backup-manager/`，Linux 为 `~/.config/ai-chat-backup-manager/`。
也可以用 `AI_CHAT_CONFIG_FILE` 指定其他文件。

HTTP API 的说明见 [docs/api.md](docs/api.md)（英文）。

## 从源码开发

需要 Python 3.11+ 和 Node.js 22.12+。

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

如果要自己打出和 Release 相同的安装包，在项目根目录运行下面的命令，产物在 `backend/dist/`：

```bash
python -m pip install build
python scripts/build_wheel.py
```

## 贡献新的 Provider Adapter

Adapter 负责把某个平台的文件转换成统一格式，存储、检索和界面都不需要改动。

1. 继承 [`backend/app/adapters/base.py`](backend/app/adapters/base.py) 中的 `BaseProviderAdapter`，并在
   `backend/app/adapters/__init__.py` 注册。
2. 本地文件实现 `scan_incremental()`，导出包实现 `parse_web_export()`，也可以两个都实现。
3. 打开任何文件之前先调用 `is_sensitive_path()`，并且绝不写入源目录。
4. 每段对话和每条消息都要有稳定的 `external_id`，否则会重复入库。
5. 用虚构数据写测试，放在 `backend/tests/fixtures/`。不要使用真实聊天，编辑过的也不行。

最小的完整示例是 `mock.py`，完整规则见 [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md)。你也可以
[提出想支持的平台](https://github.com/chy1145141919810/ai-chat-backup-manager/issues/new/choose)。

## 许可证

[MIT](LICENSE)
