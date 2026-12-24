import type {
  ContextRequest,
  ContextResponse,
  ConversationDetail,
  ConversationFilters,
  ConversationPage,
  ConversationQuery,
  ConversationUpdate,
  ExportFormat,
  ImportProvider,
  ImportResponse,
  SearchPage,
  SearchQuery,
  SourcesResponse,
  SourcesUpdate,
  Stats,
  SyncResponse,
} from './types';
import { InterfaceError } from '../lib/i18n';

const BASE_URL = '/api/v1';

/** FastAPI reports either a message or a list of validation errors. */
function describe(body: unknown): string | null {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map((item: { msg?: string }) => item.msg?.replace('Value error, ', '') ?? '').join('; ');
  }
  return null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${BASE_URL}${path}`, init);
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new InterfaceError((t) => t.errors.offline, { cause: error });
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const detail = describe(body);
    throw detail ? new Error(detail) : new InterfaceError((t) => t.errors.http(response.status));
  }
  return (await response.json()) as T;
}

function send<T>(method: string, path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  return request<T>(path, {
    method,
    signal,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
}

function queryString(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) search.set(key, String(value));
  }
  return search.toString();
}

export const getStats = (filters: ConversationFilters, signal?: AbortSignal) =>
  request<Stats>(`/stats?${queryString(filters)}`, { signal });

export const listConversations = (query: ConversationQuery, signal?: AbortSignal) =>
  request<ConversationPage>(`/conversations?${queryString(query)}`, { signal });

export const searchMessages = (query: SearchQuery, signal?: AbortSignal) =>
  request<SearchPage>(`/search?${queryString(query)}`, { signal });

export const getConversation = (id: number, signal?: AbortSignal) =>
  request<ConversationDetail>(`/conversations/${id}`, { signal });

export const updateConversation = (id: number, update: ConversationUpdate) =>
  send<ConversationDetail>('PATCH', `/conversations/${id}`, update);

export const createContext = (id: number, options: ContextRequest, signal?: AbortSignal) =>
  send<ContextResponse>('POST', `/conversations/${id}/context`, options, signal);

export const runSync = () => send<SyncResponse>('POST', '/sync', {});

export function importWebExport(file: File, provider: ImportProvider) {
  const body = new FormData();
  body.set('provider', provider);
  body.set('file', file);
  return request<ImportResponse>('/import/web', { method: 'POST', body });
}

export const getSources = (signal?: AbortSignal) =>
  request<SourcesResponse>('/settings/sources', { signal });

export const putSources = (update: SourcesUpdate) =>
  send<SourcesResponse>('PUT', '/settings/sources', update);

export const exportUrl = (id: number, format: ExportFormat, sanitize: boolean) =>
  `${BASE_URL}/conversations/${id}/export?${queryString({ format, sanitize })}`;
