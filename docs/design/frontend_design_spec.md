# AI Chat Backup Manager — M2 前端设计规范与接口补充契约

本规范配合同目录下的静态交互原型 [ui_prototype.html](./ui_prototype.html) 使用，面向 M2 阶段正式三栏前端落地与后端配套优化。

---

## 1. 视觉风格与主题 Token

* **美学定位**：沉静、高信息密度的本地知识保险库（Linear / Raycast / Obsidian 风格），强调长文代码阅读体验与“数据安全感”。
* **明暗主题**：使用 Tailwind CSS v4 + CSS 语义变量，支持**跟随系统**与顶部手动切换 Light / Dark（将当前 `frontend/src/index.css` 中的硬编码 `bg-slate-50` 替换为语义变量）。
* **平台识别色**（仅用于 8px 圆点与徽标点缀，不大面积铺色）：
  * `claude`：`#D97757`（暖陶土橙）
  * `chatgpt`：`#10A37F`（翠绿）
  * `gemini`：`#4285F4`（谷歌蓝）
* **状态语义色**：
  * 同步正常：`--success`
  * 源端已删但本地保底（`source_missing === true`）：`--warning`（徽标：`源端已删 · 已保底`）
  * 警告/失败：`--error`
* **字体与尺寸**：正文 `14px`，标签/元信息最小 `12px`，代码与路径等宽字体；阅读区消息流最大宽度 `max-w-3xl`（约 `768px–860px`）居中。

---

## 2. 三栏界面结构与核心交互

桌面端三栏布局，窄屏（`< 640px`）自动降级为列表/详情切换（Master-Detail）：

### 顶部全局栏 (`TopGlobalBar`)
* 左侧：品牌 Logo + 名称 + 当前 `vault_dir` 路径提示（脱敏/缩略展示）。
* 右侧：
  * 同步状态胶囊（总对话数、上次同步时间，有告警时提示查看）；
  * 主题切换按钮（Light / Dark）；
  * **源目录设置**按钮（打开 `SourcesSettingsModal`，对接 `GET/PUT /api/v1/settings/sources`）；
  * **立即增量同步**按钮（调用 `POST /api/v1/sync`，同步中禁用防重入，完成后展示新增/更新/未变计数并刷新列表与统计）。

### 左栏 (`LeftSidebar`, 228px, `md+`)
* **视图**：全部对话、星标收藏（`starred=true`）、源端已删已保底（`source_missing=true`），每项右侧带实时计数。
* **AI 平台来源**：全部平台 / Claude / ChatGPT / Gemini，带平台圆点与实时计数。
* **工作区**：展示 Top 工作区列表（点击按 `workspace` 筛选，支持清空）。
* **标签**：展示已有标签列表（点击按 `tag` 筛选）。
* **底部安全卡片**：Append-Only 状态、凭据黑名单状态、已保底对话数。

### 中栏 (`ConversationListPane`, 320px–384px)
* **搜索框**：输入防抖（200ms）。
  * 当搜索词非空时，调用 `GET /api/v1/search` 展示命中结果列表（含对话标题、平台、角色及高亮片段 `snippet`）；安全渲染 `<mark>`（仅解析 `<mark>` 与 `</mark>` 为 React 元素，禁止直接 `dangerouslySetInnerHTML` 未校验内容）。
  * 搜索词为空时，调用 `GET /api/v1/conversations` 展示对话列表，支持“加载更多”分页（默认 `limit=50`，流畅支撑 1,500+ 条对话）。
* **快捷开关**：
  * `仅看源端已删`（`source_missing=true`）
  * `显示空对话`（默认关闭，即默认传 `hide_empty=true` 隐藏 0 消息的空子代理线程）
* **列表项信息**：平台圆点与名称、更新时间、标题（空标题兜底显示 `未命名对话`）、`源端已删 · 已保底` 徽标、前 2 个标签、星标与消息条数。

### 右栏 (`ReaderPane`, `flex-1`)
* **Sticky 头部**：平台徽标、模型名、工作区、`source_missing` 保底提示、星标切换按钮（`PATCH /api/v1/conversations/{id}`）、标签增删编辑（`PATCH`）、导出按钮（Markdown / JSON，支持脱敏选项）、**复制续聊 Context** 主按钮。
* **消息流**：
  * `kind === 'text'`：按 `role`（`user` / `assistant` / `system`）区分底色渲染；使用 Markdown 渲染（支持 GFM 表格、代码块语法高亮与一键复制代码）。
  * `kind === 'thinking'`：默认折叠手风琴（`思考过程 (Thinking)`），点击展开。
  * `kind === 'tool_call'` / `kind === 'tool_result'`：紧凑折叠卡片，默认折叠（标题展示 `tool_name` 与字符长度），点击展开查看入参/输出，防止大段工具日志淹没正文。
  * `attachments`：在对应消息底部展示文件名与大小徽标。
* **空状态与加载态**：清晰的 Skeleton / 空状态引导（例如尚无数据时提示点击“立即增量同步”）。

### 两个弹窗组件
1. **跨平台续聊打包器 (`ContinueContextModal`)**：
   * 选项：`自动脱敏 (sanitize)` 默认勾选、`包含工具调用 (include_tools)` 默认不勾选、`仅最近 N 条消息 (last_n)` 可选（如全部 / 最近 10 条 / 最近 20 条）。
   * 变更选项时调用 `POST /api/v1/conversations/{id}/context` 实时刷新预览文本，一键复制到剪贴板。
2. **源目录设置弹窗 (`SourcesSettingsModal`)**：
   * 对接 `GET/PUT /api/v1/settings/sources`，展示每个平台的开关、自动探测路径（标记是否存在）、以及自定义覆盖路径增删保存。

---

## 3. M2 配套后端增量需求（严格保持现有契约向后兼容）

1. **2 字中文词检索提速（必须完成，目标 `< 300ms`）**
   * 在 17 万条消息（1.6 GB 库）下，目前 2 字中文词全表 `LIKE` 耗时约 11 秒。
   * 建议新增数据库迁移 `0003_cjk_search.sql`：建立一张轻量 CJK Bigram 倒排索引（如独立 FTS5 虚表 `messages_cjk_fts` 配合 `unicode61`，将 CJK 连续字符拆成 2 字 bigram 词项写入；并在迁移或同步写入时同步维护）。
   * 查询包含 2 字 CJK 词时走 `messages_cjk_fts MATCH`，同时可保留精确子串校验确保零误召回；1 字单字符继续走 `LIKE` 兜底。
   * 同时支持 `GET /api/v1/search` 可选参数 `include_tools: bool = True`（方便前端可选排除冗长的 `tool_result`）。
2. **新增只读聚合统计接口 `GET /api/v1/stats`**（保持 `/api/v1/health` 轻量不破坏旧测试）
   * 返回：`vault_dir`、`total_conversations`、`non_empty_conversations`、`total_messages`、`starred_count`、`tombstone_count`、`provider_counts`（各平台非空/全部计数）、`top_workspaces`（带计数）、`tags`（带计数）、`last_sync_at`。
3. **列表接口支持隐藏空对话**：
   * `GET /api/v1/conversations` 新增 `hide_empty: bool = False`（默认 `False` 保持向后兼容，前端列表默认传 `hide_empty=true` 隐藏 0 消息的 Codex 空子代理线程）。
4. **续聊 Context 与导出增强**：
   * `POST /api/v1/conversations/{id}/context` 新增可选字段 `last_n: int | None = None`（仅截取最近 N 条可见消息，避免超长对话爆上下文）。
   * `GET /api/v1/conversations/{id}/export` 新增可选参数 `sanitize: bool = False`。
5. **生产静态托管**：
   * 当 `frontend/dist/index.html` 存在时，FastAPI `create_app()` 自动托管前端静态资源与 SPA 路由回退（`/api/*` 除外），实现 `ai-chat-backup serve` 单进程一键访问。
