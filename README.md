# AI Chat Backup Manager

把 Claude、ChatGPT、Gemini 的聊天记录集中备份到你自己的电脑上，统一检索、标注和导出。

*A local-first, append-only vault for your Claude, ChatGPT and Gemini chat history.*

> **当前状态：M3（开发中）。** 已支持增量备份 Codex、Claude Code 和 Antigravity 的本地会话，
> 并提供检索、阅读、标注和导出界面。也可以导入 ChatGPT、Claude 和 Gemini 网页端的官方导出包。

## 设计原则

- **数据留在本地。** 后端只监听 `127.0.0.1`，不上传任何内容。
- **只增不删。** 源端的对话消失后，保险库只会把它标记为 `source_missing`，内容完整保留。
  数据库触发器会拒绝删除对话、消息和附件记录。
- **对源数据只读。** 同步不会修改源目录，也不会在里面留下文件。
- **不碰凭据。** `auth.json`、`.credentials.json`、`.env`、私钥等文件不会被读取。
- **分享前可脱敏。** 生成续聊内容时，默认遮盖 API Key、Token 和本机绝对路径。脱敏基于规则匹配，
  不能保证找出所有敏感信息，分享前请自己再检查一遍。

## 快速开始

需要 Python 3.11+ 和 Node.js 22.12+。

```bash
git clone https://github.com/chy1145141919810/ai-chat-backup-manager.git
cd ai-chat-backup-manager
```

先构建界面：

```bash
cd frontend
npm install
npm run build
cd ..
```

再安装并启动：

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e .
ai-chat-backup serve
```

打开 <http://127.0.0.1:8765>，点击“立即增量同步”。API 文档在 <http://127.0.0.1:8765/docs>。

开发前端时，保持后端运行，另开一个终端执行 `npm run dev`，然后打开 <http://127.0.0.1:5173>。

### 用合成数据试用

设置环境变量 `AI_CHAT_ENABLE_MOCK=1` 后会多出一个 `mock` 来源。把它的路径指向
`backend/tests/fixtures/mock_source` 的绝对路径（见下方配置），再运行
`ai-chat-backup sync --provider mock`，就能得到两段虚构的对话。

## 支持的数据源

| 来源 | 读取的文件 |
| --- | --- |
| `chatgpt` | Codex 的 `sessions/` 和 `archived_sessions/`，包括 `.jsonl.zst` |
| `claude` | Claude Code 的 `projects/**/*.jsonl`，子代理会话单独成为一段对话 |
| `gemini` | Antigravity 的 `brain/<对话 ID>/`，包括产物文件的元数据 |

### 网页端导出包

在界面点击“导入网页导出”，或运行 `ai-chat-backup import <文件>`。平台默认自动识别。

| 平台 | 获取方式 | 可导入的文件 |
| --- | --- | --- |
| ChatGPT | 设置 → 数据管理 → 导出数据 | `.zip`、`conversations.json`（含拆分的 `conversations-000.json`） |
| Claude | 设置 → 隐私 → 导出数据 | `.zip`、`conversations.json` |
| Gemini | [Google Takeout](https://takeout.google.com) → 我的活动 → Gemini 应用 | `.zip`、`MyActivity.json`、`MyActivity.html` |

- 重复导入不会产生重复对话，也不会改动星标和标签。旧导出包不会覆盖新内容，只补充缺少的消息。
- 压缩包不会解压到磁盘。界面上传上限为 512 MB，更大的包请用命令行；包内单个文件解压后同样不能超过
  512 MB。
- ChatGPT 只导入当前显示的分支，编辑前的旧版本不导入。
- Claude 可能先提供 `manifest-*.json` 清单。请打开其中 `category` 为 `conversations` 的链接，再导入下载到的
  `conversations-*.zip`。
- Claude 的附件只记录文件名等信息，不导入附件文字。
- Google Takeout 记录的是一问一答，不是完整对话。只有记录里带有对话链接时才会合并，否则每次问答单独成为
  一段对话。

### 备份范围

目前只备份文字内容。图片只留下 `[image]` 占位，附件只记录文件名、大小等元数据，不复制文件本身。

首次同步需要解析全部历史，数据多时可能要几分钟。之后只读取有变化的会话。

## 命令行

| 命令 | 作用 |
| --- | --- |
| `ai-chat-backup init` | 创建保险库，或升级已有保险库的结构 |
| `ai-chat-backup serve` | 启动 API，并托管已构建的界面 |
| `ai-chat-backup sources` | 查看同步时会读取哪些目录 |
| `ai-chat-backup sync` | 执行增量同步，可用 `--provider` 指定来源 |
| `ai-chat-backup import <文件>` | 导入网页端导出包，可用 `--provider` 指定平台 |

`aicbm` 是同一命令的简写。

## 配置

配置文件 `config.toml` 是可选的，默认位置：

- Windows：`%APPDATA%\ai-chat-backup-manager\config.toml`
- macOS：`~/Library/Application Support/ai-chat-backup-manager/config.toml`
- Linux：`~/.config/ai-chat-backup-manager/config.toml`

```toml
vault_dir = "~/AIChatVault"

[sources.claude]
enabled = true
paths = []                       # 留空表示自动探测

[sources.chatgpt]
paths = ["~/some-other-folder"]  # 填写后会替代自动探测
```

| 环境变量 | 作用 |
| --- | --- |
| `AI_CHAT_VAULT_DIR` | 覆盖保险库目录，优先于配置文件 |
| `AI_CHAT_CONFIG_FILE` | 使用其他位置的配置文件 |
| `AI_CHAT_ENABLE_MOCK` | 设为 `1` 时启用 `mock` 来源 |

自动探测会检查以下位置：

| 来源 | 环境变量 | 默认位置 |
| --- | --- | --- |
| `claude` | `CLAUDE_CONFIG_DIR` | `~/.claude` |
| `chatgpt` | `CODEX_HOME` | `~/.codex` |
| `gemini` | 无 | `~/.gemini/antigravity` |

## API

所有路由都在 `/api/v1` 下。

| 方法与路径 | 作用 |
| --- | --- |
| `GET /health` | 健康检查 |
| `GET /stats` | 各平台、工作区和标签的数量，以及最近的同步记录 |
| `GET /conversations` | 对话列表，支持筛选和分页，`hide_empty=true` 隐藏空对话 |
| `GET /conversations/{id}` | 对话详情 |
| `PATCH /conversations/{id}` | 更新星标和标签 |
| `GET /search?q=` | 全文检索，筛选参数与列表相同，`include_tools=false` 排除工具输出 |
| `POST /sync` | 增量同步 |
| `POST /import/web` | 上传网页端导出包（表单字段 `file`，可选 `provider`） |
| `POST /conversations/{id}/context` | 生成跨平台续聊 Markdown，`last_n` 只取最近几条 |
| `GET /conversations/{id}/export?format=` | 导出 `markdown` 或 `json`，`sanitize=true` 时脱敏 |
| `GET`、`PUT /settings/sources` | 查看和修改来源设置 |

检索时，多个词之间是“且”的关系，用双引号可以搜索带空格的短语。三个字符及以上的词，以及两个字的
中文、日文、韩文词都走 FTS5 索引。单个字和两个字母的词会逐条扫描，数据量大时较慢。

从旧版本升级后，首次启动会为已有消息建立两字词索引。十几万条消息大约需要一分钟。

## 目录结构

```text
backend/app/adapters/   各平台的 Adapter 和统一数据模型
backend/app/api/        /api/v1 路由与请求、响应模型
backend/app/db/         连接、迁移脚本和读写方法
backend/app/services/   同步流程与 Markdown 生成
backend/app/config.py   配置和来源自动探测
backend/app/security.py 凭据文件拦截与文本脱敏
backend/app/frontend.py 托管构建好的界面
docs/design/            界面设计规范与原型
frontend/               React 前端
```

## 参与贡献

请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

[MIT](LICENSE)
