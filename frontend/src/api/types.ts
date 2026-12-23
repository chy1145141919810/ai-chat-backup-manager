// Mirrors backend/app/api/schemas.py. backend/tests/test_contract.py compares the two.

export type ProviderId = 'claude' | 'chatgpt' | 'gemini' | 'mock';
export type Role = 'system' | 'user' | 'assistant' | 'tool';
export type MessageKind = 'text' | 'thinking' | 'tool_call' | 'tool_result';
export type Origin = 'local' | 'web_export';
export type Category = 'chat' | 'code' | 'project';
export type SyncStatus = 'running' | 'success' | 'partial' | 'failed' | 'skipped';
export type ExportFormat = 'markdown' | 'json';

/** ISO 8601 timestamp in UTC. */
export type Timestamp = string;

export interface Health {
  status: 'ok';
  version: string;
  schema_version: number;
}

export interface ProviderCount {
  provider: ProviderId;
  total: number;
  non_empty: number;
}

export interface CategoryCount {
  category: Category;
  total: number;
  non_empty: number;
}

export interface WorkspaceCount {
  workspace: string;
  total: number;
  non_empty: number;
}

export interface ViewCounts {
  all: number;
  starred: number;
  source_missing: number;
}

export interface TagCount {
  name: string;
  count: number;
}

export interface Stats {
  vault_dir: string;
  total_conversations: number;
  non_empty_conversations: number;
  total_messages: number;
  starred_count: number;
  /** Conversations whose source has disappeared. */
  tombstone_count: number;
  /** Like the totals, without the conversations that `hide_empty` and `hide_internal` hide. */
  view_counts: ViewCounts;
  provider_counts: ProviderCount[];
  category_counts: CategoryCount[];
  top_workspaces: WorkspaceCount[];
  tags: TagCount[];
  last_sync_at: Timestamp | null;
  /** The latest finished run of each provider. */
  last_runs: SyncRun[];
}

export interface Attachment {
  id: number;
  external_id: string;
  filename: string;
  mime_type: string | null;
  size_bytes: number | null;
  sha256: string | null;
  source_path: string | null;
}

export interface Message {
  id: number;
  external_id: string;
  seq: number;
  role: Role;
  kind: MessageKind;
  tool_name: string | null;
  model: string | null;
  content: string;
  created_at: Timestamp | null;
  metadata: Record<string, unknown>;
  attachments: Attachment[];
}

export interface ConversationSummary {
  id: number;
  provider: ProviderId;
  external_id: string;
  origin: Origin;
  category: Category;
  title: string | null;
  workspace: string | null;
  model: string | null;
  created_at: Timestamp | null;
  updated_at: Timestamp | null;
  message_count: number;
  starred: boolean;
  tags: string[];
  source_missing: boolean;
  missing_since: Timestamp | null;
  first_synced_at: Timestamp;
  last_synced_at: Timestamp;
  is_side_conversation: boolean;
}

export interface ParentConversation {
  id: number;
  title: string | null;
}

export interface SideConversation {
  id: number;
  title: string | null;
  message_count: number;
}

export interface ConversationDetail extends ConversationSummary {
  source_path: string | null;
  metadata: Record<string, unknown>;
  parent_conversation: ParentConversation | null;
  side_conversations: SideConversation[];
  messages: Message[];
}

export interface ConversationPage {
  items: ConversationSummary[];
  total: number;
  limit: number;
  offset: number;
}

/** Filters shared by GET /conversations, GET /search and GET /stats. */
export interface ConversationFilters {
  provider?: ProviderId;
  category?: Category;
  workspace?: string;
  tag?: string;
  starred?: boolean;
  source_missing?: boolean;
  hide_empty?: boolean;
  hide_internal?: boolean;
}

/** Query parameters of GET /conversations. */
export interface ConversationQuery extends ConversationFilters {
  limit?: number;
  offset?: number;
}

/** Query parameters of GET /search. */
export interface SearchQuery extends ConversationFilters {
  q: string;
  /** Defaults to true. */
  include_tools?: boolean;
  limit?: number;
  offset?: number;
}

/** Fields that are left out stay as they are; `tags` replaces the whole set. */
export interface ConversationUpdate {
  starred?: boolean;
  tags?: string[];
}

export interface SearchHit {
  message_id: number;
  conversation_id: number;
  provider: ProviderId;
  title: string | null;
  workspace: string | null;
  role: Role;
  kind: MessageKind;
  created_at: Timestamp | null;
  /** HTML-escaped text with matches wrapped in <mark>. */
  snippet: string;
}

export interface SearchPage {
  query: string;
  items: SearchHit[];
  total: number;
  limit: number;
  offset: number;
}

export interface SyncRequest {
  /** All providers when omitted. */
  providers?: ProviderId[];
}

export interface SyncRun {
  id: number;
  provider: ProviderId;
  status: SyncStatus;
  started_at: Timestamp;
  finished_at: Timestamp | null;
  seen: number;
  created: number;
  updated: number;
  unchanged: number;
  marked_missing: number;
  warnings: number;
  detail: string | null;
}

export interface SyncResponse {
  runs: SyncRun[];
}

/** Form field `provider` of POST /import/web. */
export type ImportProvider = 'auto' | 'chatgpt' | 'claude' | 'gemini';

export interface ImportResponse {
  provider: ProviderId;
  seen: number;
  created: number;
  updated: number;
  unchanged: number;
  warnings: number;
  detail: string | null;
}

export interface ContextRequest {
  /** Defaults to true. */
  sanitize?: boolean;
  /** Defaults to false. */
  include_tools?: boolean;
  /** Only the latest messages; all of them when omitted. */
  last_n?: number;
}

export interface ContextResponse {
  conversation_id: number;
  markdown: string;
  message_count: number;
  sanitized: boolean;
}

export interface DetectedPath {
  path: string;
  /** `env:<NAME>` or `default`. */
  origin: string;
  exists: boolean;
}

export interface SourceConfig {
  enabled?: boolean;
  /** Replaces detection when not empty. */
  paths?: string[];
}

export interface SourceStatus {
  provider: ProviderId;
  enabled: boolean;
  paths: string[];
  detected: DetectedPath[];
  effective_paths: string[];
}

export interface SourcesResponse {
  vault_dir: string;
  config_file: string;
  sources: SourceStatus[];
}

/** Providers that are left out keep their settings. */
export interface SourcesUpdate {
  sources: Partial<Record<ProviderId, SourceConfig>>;
}
