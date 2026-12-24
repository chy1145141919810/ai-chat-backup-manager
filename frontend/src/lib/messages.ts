/**
 * Every text of the interface. `en` must have the same keys as `zh`, and its functions the same
 * parameters: anything else is a compile error, see the end of the file.
 */

const count = (value: number) => value.toLocaleString('en-US');
/** For example "1 message" and "1,200 messages". */
const plural = (value: number, one: string, many = `${one}s`) =>
  `${count(value)} ${value === 1 ? one : many}`;

export const zh = {
  locale: 'zh-CN',
  documentTitle: 'AI Chat Backup Manager · 本地 AI 聊天保险库',

  close: '关闭',
  loading: '正在加载',
  untitled: '未命名对话',
  copy: '复制',
  copied: '已复制',
  deletedAtSource: '源端已删 · 已保底',
  syncNow: '立即增量同步',

  // Dates
  today: (clock: string) => `今天 ${clock}`,
  yesterday: (clock: string) => `昨天 ${clock}`,
  dayOfYear: (date: Date) => `${date.getMonth() + 1}月${date.getDate()}日`,

  // Platforms and kinds of conversations. The filters name many, a badge names one.
  chatsOf: (name: string) => `${name} 聊天`,
  projectsOf: (name: string) => `${name} 项目`,
  chatOf: (name: string) => `${name} 聊天`,
  projectOf: (name: string) => `${name} 项目`,
  webBadge: 'Web',
  webBadgeHint: '从网页端导出包导入',
  sideBadge: '侧栏',
  sideBadgeHint: '从另一段对话旁边打开的侧栏聊天',

  errors: {
    unknown: '未知错误',
    offline: '无法连接后端，请确认 ai-chat-backup serve 正在运行',
    http: (status: number) => `请求失败（HTTP ${status}）`,
  },

  bar: {
    tagline: '本地只增不删保险库',
    readingVault: '正在读取保险库…',
    protected: (total: number) => `已保护 ${count(total)} 条对话`,
    listed: (shown: number) => `（列表显示 ${count(shown)}）`,
    syncedAt: (time: string) => `${time} 同步`,
    neverSynced: '尚未同步',
    allListed: (total: number) => `保险库共 ${count(total)} 条对话，全部显示在列表中。`,
    someHidden: (total: number, shown: number, hidden: number) =>
      `保险库共 ${count(total)} 条对话，列表显示 ${count(shown)} 条。另外 ${count(hidden)} 条是空对话或内部对话，` +
      '同样已备份，勾选「显示空/内部对话」即可查看。',
    lastSyncFailed: '上次同步有失败',
    warnings: (total: number) => `${count(total)} 条告警`,
    syncingStatus: '正在同步…',
    syncing: '同步中…',
    toLight: '切换到浅色主题',
    toDark: '切换到深色主题',
    light: '☀ 浅色',
    dark: '☾ 深色',
    otherLanguage: 'EN',
    switchLanguage: '切换到英文界面（EN）',
    filters: '筛选',
    importExport: '导入网页导出',
    sources: '源目录设置',
  },

  report: {
    failed: (reason: string) => `同步失败：${reason}`,
    status: {
      running: '进行中',
      success: '完成',
      partial: '部分完成',
      failed: '失败',
      skipped: '已跳过',
    },
    counts: (created: number, updated: number, unchanged: number) =>
      `：新增 ${count(created)} · 更新 ${count(updated)} · 未变 ${count(unchanged)}`,
    missing: (total: number) => ` · 新发现源端已删 ${count(total)}`,
    close: '关闭同步结果',
  },

  sidebar: {
    title: '筛选',
    showResults: '查看结果',
    views: '视图',
    all: '全部对话',
    starred: '星标收藏',
    missing: '源端已删（已保底）',
    platforms: 'AI 平台来源',
    allPlatforms: '全部平台',
    categoriesOf: (name: string) => `${name} 子分类`,
    workspaces: '工作区',
    allWorkspaces: '全部工作区',
    tags: '标签',
    noTagsHere: '当前条件下没有标签',
    noTags: '还没有标签，可在对话顶部添加',
    vaultStatus: '保险库状态',
    appendOnly: 'Append-Only',
    blocklist: '凭据黑名单',
    enabled: '已启用',
    keptCount: '已保底（源删）',
  },

  list: {
    title: '对话列表',
    searchPlaceholder: '全文检索正文与代码（支持中英文）…',
    search: '全文检索',
    onlyMissing: '仅看源端已删',
    showHidden: '显示空/内部对话',
    showHiddenHint: '空对话没有可读的消息；内部对话由应用自己发起，例如子代理和 Codex 的审批检查',
    includeTools: '包含工具输出',
    tagFilter: (tag: string) => `标签 #${tag}`,
    clear: '✕ 清除',
    conversations: (total: number) => `匹配 ${count(total)} 条对话`,
    hits: (total: number) => `匹配 ${count(total)} 条消息`,
    loadFailed: '加载失败',
    loadingMore: '正在加载…',
    loadMore: (left: number) => `加载更多（还有 ${count(left)}）`,
    starred: '已收藏',
    messages: (total: number) => `${count(total)} 条`,
    kinds: { text: '', thinking: '思考', tool_call: '工具调用', tool_result: '工具结果' },
    roles: { user: '用户', assistant: '助手', system: '系统', tool: '工具' },
    noHits: '没有命中',
    noHitsHint: '换个词，或放宽左侧的筛选条件',
    noMatch: '无匹配对话',
    noMatchHint: '试试放宽筛选条件',
    emptyVault: '保险库还是空的',
    emptyVaultHint: '首次同步会读取全部本地历史，可能需要几分钟。',
  },

  reader: {
    back: '← 返回列表',
    openFailed: '无法打开对话',
    choose: '选择一段对话开始阅读',
    chooseHint: '左侧可以按平台、工作区和标签筛选',
    messages: (total: number) => `${count(total)} 条消息`,
    missingSince: (time: string) => `${time} 发现源端缺失`,
    saveFailed: (reason: string) => `保存失败：${reason}`,
    star: '☆ 收藏',
    starred: '★ 已收藏',
    continue: '复制续聊 Context',
    removeTag: (tag: string) => `删除标签 ${tag}`,
    addTag: '添加标签',
    addTagPlaceholder: '＋ 添加标签',
    export: '导出 ▾',
    sanitize: '自动脱敏（路径与密钥）',
    exportMarkdown: '导出 Markdown',
    exportJson: '导出 JSON',
    steps: '过程',
    stepsLabel: '思考与工具过程',
    stepsHint: '思考、工具调用和系统消息的显示方式，不影响备份与导出',
    stepModes: { collapsed: '折叠', hidden: '隐藏', expanded: '展开' },
    noMessages: '这段对话没有可读的消息',
    noMessagesHint: 'Codex 子代理线程有时只包含加密内容，因此没有可以备份的文字。',
    onlySteps: '这段对话只有内部过程',
    onlyStepsHint: '把上方的「过程」切换为「折叠」即可查看',
    showEarlier: (left: number) => `显示更早的内容（还有 ${count(left)} 项）`,
    showLater: (left: number) => `显示后续内容（还有 ${count(left)} 项）`,
    toEnd: '跳到最后',
    openParent: '打开所属的对话',
    parent: (title: string) => `↳ 侧栏 · 属于《${title}》`,
    sideChats: '侧栏聊天：',
  },

  message: {
    you: '你 (User)',
    system: '系统 (System)',
    tool: '工具',
    thinking: '思考过程 (Thinking)',
    toolCall: '工具调用：',
    toolResult: '工具结果：',
    characters: (total: number) => `${count(total)} 字符`,
    showAll: (total: number) => `展开全文（${count(total)} 字符）`,
    attachments: '附件',
    image: (alt: string) => (alt ? `图片：${alt}` : '图片'),
  },

  /** What a folded group of steps contains. Numbers can be 0. */
  steps: {
    summary: (total: number, parts: string) => `${count(total)} 步内部过程（${parts}）`,
    thoughts: (total: number) => `${count(total)} 次思考`,
    calls: (total: number) => `${count(total)} 次工具调用`,
    results: (total: number) => `${count(total)} 条工具结果`,
    others: (total: number) => `${count(total)} 条系统消息`,
  },

  context: {
    title: '一键跨平台续聊打包器',
    subtitle: '生成上下文 Markdown，粘贴到任意 AI 工具继续对话',
    sanitize: '自动脱敏（隐藏路径与密钥）',
    includeTools: '包含工具调用',
    range: '消息范围',
    all: '全部',
    last: (total: number) => `最近 ${total} 条`,
    preview: '续聊内容预览',
    notSanitized: '未脱敏：内容可能包含本机路径和密钥。',
    copyRefused: '浏览器不允许自动复制，已选中内容，请按 Ctrl+C',
    copied: '✓ 已复制到剪贴板',
    creating: '正在生成…',
    size: (messages: number, characters: number) =>
      `${count(messages)} 条消息 · ${count(characters)} 字符`,
    copy: '复制到剪贴板',
  },

  sources: {
    title: '源目录设置',
    subtitle: '同步只读取这些目录，不会修改其中的文件',
    disabled: '已停用',
    detected: '自动探测',
    replaced: '（已被下方的自定义路径替代）',
    none: '无',
    exists: '✓ 存在',
    notFound: '不存在',
    fromVariable: (name: string) => `来自环境变量 ${name}`,
    custom: '自定义路径（填写后替代自动探测）',
    customPath: (platform: string, position: number) => `${platform} 自定义路径 ${position}`,
    placeholder: '绝对路径，或以 ~ 开头',
    remove: '移除',
    add: '＋ 添加路径',
    saved: '✓ 已保存，下次同步时生效',
    configFile: '配置文件：',
    saving: '正在保存…',
    save: '保存',
  },

  import: {
    title: '导入网页导出',
    subtitle: '导入 ChatGPT、Claude、Gemini 网页端的官方导出包，重复导入不会产生重复对话',
    auto: '自动识别',
    guide: '如何从 ChatGPT / Claude / Gemini 导出数据',
    chatgptGuide: '设置 → 数据管理 → 导出数据。收到邮件后下载 .zip，直接拖到这里，不需要解压。',
    claudeGuide:
      '设置 → 隐私 → 导出数据。如果先下载到 manifest-*.json 清单，请打开其中的链接，再分别导入 ' +
      'conversations-*.zip（常规聊天）和 claude_code_cloud-*.zip（项目协调者与讨论串）。',
    geminiGuide:
      '打开 takeout.google.com，取消全选，只勾选“我的活动”，在其中只选 Gemini 应用；' +
      '格式建议选 JSON，文件类型选 .zip。',
    found: (platform: string, total: number) => `${platform}：共 ${count(total)} 条对话`,
    created: '新增',
    updated: '更新',
    unchanged: '重复，已跳过',
    warnings: (total: number) => `${count(total)} 条告警`,
    wrongType: '只支持 .zip、.json 和 .html 文件',
    tooLarge: '文件超过 512 MB，请改用命令行 ai-chat-backup import 导入',
    drop: '把导出文件拖到这里，或点击选择',
    fileTypes: '.zip、.json 或 .html，最大 512 MB',
    file: '导出文件',
    platform: '平台',
    done: '完成',
    again: '继续导入',
    importing: '正在导入…',
    start: '开始导入',
  },
};

export type Messages = typeof zh;

export const en = {
  locale: 'en-US',
  documentTitle: 'AI Chat Backup Manager · Local vault for AI chats',

  close: 'Close',
  loading: 'Loading',
  untitled: 'Untitled conversation',
  copy: 'Copy',
  copied: 'Copied',
  deletedAtSource: 'Deleted at source',
  syncNow: 'Sync now',

  today: (clock) => `Today ${clock}`,
  yesterday: (clock) => `Yesterday ${clock}`,
  dayOfYear: (date) => date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }),

  chatsOf: (name) => `${name} Chats`,
  projectsOf: (name) => `${name} Projects`,
  chatOf: (name) => `${name} Chat`,
  projectOf: (name) => `${name} Project`,
  webBadge: 'Web',
  webBadgeHint: 'Imported from a web export',
  sideBadge: 'Side',
  sideBadgeHint: 'A side chat that was opened next to another conversation',

  errors: {
    unknown: 'Unknown error',
    offline: 'Cannot reach the backend. Check that ai-chat-backup serve is running.',
    http: (status) => `Request failed (HTTP ${status})`,
  },

  bar: {
    tagline: 'Local, append-only vault',
    readingVault: 'Reading the vault…',
    protected: (total) => `${plural(total, 'conversation')} protected`,
    listed: (shown) => ` (${count(shown)} listed)`,
    syncedAt: (time) => `Last sync: ${time}`,
    neverSynced: 'Never synced',
    allListed: (total) => `The vault holds ${plural(total, 'conversation')}, all of them listed.`,
    someHidden: (total, shown, hidden) =>
      `The vault holds ${plural(total, 'conversation')} and the list shows ${count(shown)}. ` +
      `The other ${count(hidden)} are empty or internal. They are backed up as well: ` +
      'tick “Show empty/internal” to see them.',
    lastSyncFailed: 'Last sync had failures',
    warnings: (total) => plural(total, 'warning'),
    syncingStatus: 'Syncing…',
    syncing: 'Syncing…',
    toLight: 'Switch to the light theme',
    toDark: 'Switch to the dark theme',
    light: '☀ Light',
    dark: '☾ Dark',
    otherLanguage: '中文',
    switchLanguage: 'Switch to Chinese (中文)',
    filters: 'Filters',
    importExport: 'Import web export',
    sources: 'Source folders',
  },

  report: {
    failed: (reason) => `Sync failed: ${reason}`,
    status: {
      running: 'running',
      success: 'done',
      partial: 'partly done',
      failed: 'failed',
      skipped: 'skipped',
    },
    counts: (created, updated, unchanged) =>
      `: ${count(created)} new · ${count(updated)} updated · ${count(unchanged)} unchanged`,
    missing: (total) => ` · ${count(total)} newly deleted at source`,
    close: 'Close the sync report',
  },

  sidebar: {
    title: 'Filters',
    showResults: 'Show results',
    views: 'Views',
    all: 'All conversations',
    starred: 'Starred',
    missing: 'Deleted at source',
    platforms: 'AI platforms',
    allPlatforms: 'All platforms',
    categoriesOf: (name) => `${name} categories`,
    workspaces: 'Workspaces',
    allWorkspaces: 'All workspaces',
    tags: 'Tags',
    noTagsHere: 'No tags for these filters',
    noTags: 'No tags yet. Add one at the top of a conversation.',
    vaultStatus: 'Vault status',
    appendOnly: 'Append-only',
    blocklist: 'Credential blocklist',
    enabled: 'On',
    keptCount: 'Kept after deletion',
  },

  list: {
    title: 'Conversations',
    searchPlaceholder: 'Search text and code…',
    search: 'Full-text search',
    onlyMissing: 'Deleted at source only',
    showHidden: 'Show empty/internal',
    showHiddenHint:
      'Empty conversations have no readable messages. Internal ones were started by an application itself, such as subagents and the approval reviews of Codex.',
    includeTools: 'Include tool output',
    tagFilter: (tag) => `Tag #${tag}`,
    clear: '✕ Clear',
    conversations: (total) => plural(total, 'conversation'),
    hits: (total) => plural(total, 'matching message'),
    loadFailed: 'Could not load the list',
    loadingMore: 'Loading…',
    loadMore: (left) => `Load more (${count(left)} left)`,
    starred: 'Starred',
    messages: (total) => plural(total, 'message'),
    kinds: { text: '', thinking: 'Thinking', tool_call: 'Tool call', tool_result: 'Tool result' },
    roles: { user: 'User', assistant: 'Assistant', system: 'System', tool: 'Tool' },
    noHits: 'No results',
    noHitsHint: 'Try another word, or loosen the filters',
    noMatch: 'No matching conversations',
    noMatchHint: 'Try loosening the filters',
    emptyVault: 'The vault is still empty',
    emptyVaultHint: 'The first sync reads your whole local history and can take a few minutes.',
  },

  reader: {
    back: '← Back to the list',
    openFailed: 'Could not open the conversation',
    choose: 'Choose a conversation to read',
    chooseHint: 'You can filter by platform, workspace and tag',
    messages: (total) => plural(total, 'message'),
    missingSince: (time) => `Found missing at the source on ${time}`,
    saveFailed: (reason) => `Could not save: ${reason}`,
    star: '☆ Star',
    starred: '★ Starred',
    continue: 'Continue elsewhere',
    removeTag: (tag) => `Remove tag ${tag}`,
    addTag: 'Add a tag',
    addTagPlaceholder: '+ Add tag',
    export: 'Export ▾',
    sanitize: 'Mask paths and secrets',
    exportMarkdown: 'Export Markdown',
    exportJson: 'Export JSON',
    steps: 'Steps',
    stepsLabel: 'Thinking and tool steps',
    stepsHint:
      'How thinking, tool calls and system messages are shown. Backups and exports are not affected.',
    stepModes: { collapsed: 'Fold', hidden: 'Hide', expanded: 'Expand' },
    noMessages: 'This conversation has no readable messages',
    noMessagesHint:
      'Codex subagent threads sometimes hold only encrypted content, so there is no text to back up.',
    onlySteps: 'This conversation has only internal steps',
    onlyStepsHint: 'Set “Steps” above to “Fold” to see them',
    showEarlier: (left) => `Show earlier (${count(left)} more)`,
    showLater: (left) => `Show later (${count(left)} more)`,
    toEnd: 'Jump to the end',
    openParent: 'Open the conversation it belongs to',
    parent: (title) => `↳ Side chat of “${title}”`,
    sideChats: 'Side chats:',
  },

  message: {
    you: 'You',
    system: 'System',
    tool: 'Tool',
    thinking: 'Thinking',
    toolCall: 'Tool call: ',
    toolResult: 'Tool result: ',
    characters: (total) => plural(total, 'character'),
    showAll: (total) => `Show all (${plural(total, 'character')})`,
    attachments: 'Attachments',
    image: (alt) => (alt ? `Image: ${alt}` : 'Image'),
  },

  steps: {
    summary: (total, parts) => `${plural(total, 'internal step')} (${parts})`,
    thoughts: (total) => plural(total, 'thought'),
    calls: (total) => plural(total, 'tool call'),
    results: (total) => plural(total, 'tool result'),
    others: (total) => plural(total, 'system message'),
  },

  context: {
    title: 'Continue in another AI',
    subtitle: 'Creates Markdown that you can paste into any AI tool to go on with this chat',
    sanitize: 'Mask paths and secrets',
    includeTools: 'Include tool calls',
    range: 'Messages',
    all: 'All',
    last: (total) => `Last ${total}`,
    preview: 'Preview of the context',
    notSanitized: 'Not masked: the text may contain local paths and secrets.',
    copyRefused: 'The browser refused to copy. The text is selected, press Ctrl+C.',
    copied: '✓ Copied to the clipboard',
    creating: 'Creating…',
    size: (messages, characters) =>
      `${plural(messages, 'message')} · ${plural(characters, 'character')}`,
    copy: 'Copy to clipboard',
  },

  sources: {
    title: 'Source folders',
    subtitle: 'A sync only reads these folders and never changes the files in them',
    disabled: 'Off',
    detected: 'Detected automatically',
    replaced: ' (replaced by the custom paths below)',
    none: 'None',
    exists: '✓ Found',
    notFound: 'Not found',
    fromVariable: (name) => `from the variable ${name}`,
    custom: 'Custom paths (used instead of the detected ones)',
    customPath: (platform, position) => `${platform} custom path ${position}`,
    placeholder: 'Absolute path, or one that starts with ~',
    remove: 'Remove',
    add: '+ Add path',
    saved: '✓ Saved. Takes effect with the next sync.',
    configFile: 'Configuration file: ',
    saving: 'Saving…',
    save: 'Save',
  },

  import: {
    title: 'Import web export',
    subtitle:
      'Official exports of ChatGPT, Claude and Gemini. Importing one again adds nothing twice.',
    auto: 'Detect automatically',
    guide: 'How to export your data from ChatGPT / Claude / Gemini',
    chatgptGuide:
      'Settings → Data controls → Export data. Download the .zip from the email and drop it here. There is no need to unpack it.',
    claudeGuide:
      'Settings → Privacy → Export data. If you get a manifest-*.json first, open the links in it, then import ' +
      'conversations-*.zip (chats) and claude_code_cloud-*.zip (projects with their coordinator and threads).',
    geminiGuide:
      'Open takeout.google.com, deselect all, tick only “My Activity” and choose only Gemini Apps in it. ' +
      'Pick JSON as the format if you can, and .zip as the file type.',
    found: (platform, total) => `${platform}: ${plural(total, 'conversation')}`,
    created: 'New',
    updated: 'Updated',
    unchanged: 'Already there',
    warnings: (total) => plural(total, 'warning'),
    wrongType: 'Only .zip, .json and .html files are supported',
    tooLarge: 'The file is larger than 512 MB. Use the command ai-chat-backup import instead.',
    drop: 'Drop the export here, or click to choose it',
    fileTypes: '.zip, .json or .html, up to 512 MB',
    file: 'Export file',
    platform: 'Platform',
    done: 'Done',
    again: 'Import another',
    importing: 'Importing…',
    start: 'Import',
  },
} satisfies Messages;

// TypeScript accepts a function that leaves out a parameter, for example a number that the
// translation forgot. So the parameter lists are compared as well.
type Signatures<T> = {
  [Key in keyof T]: T[Key] extends (...parameters: infer Parameters) => string
    ? Parameters
    : T[Key] extends string
      ? string
      : Signatures<T[Key]>;
};
type Same<A, B> = [A, B] extends [B, A] ? true : false;
true satisfies Same<Signatures<typeof zh>, Signatures<typeof en>>;
