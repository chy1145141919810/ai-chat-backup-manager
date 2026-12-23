import type { ProviderId, Timestamp } from '../api/types';

export const PROVIDERS: Record<ProviderId, { short: string; label: string; dot: string }> = {
  claude: { short: 'Claude', label: 'Claude Code', dot: 'bg-claude' },
  chatgpt: { short: 'ChatGPT / Codex', label: 'Codex / ChatGPT', dot: 'bg-chatgpt' },
  gemini: { short: 'Gemini / Antigravity', label: 'Antigravity / Gemini', dot: 'bg-gemini' },
  mock: { short: 'Mock', label: 'Mock', dot: 'bg-muted' },
};

export const UNTITLED = '未命名对话';

export const formatCount = (value: number) => value.toLocaleString('zh-CN');

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export const formatFullTime = (value: Timestamp) => new Date(value).toLocaleString('zh-CN');

/** 今天 12:40 / 昨天 18:12 / 3月5日 / 2025-03-05 */
export function formatTime(value: Timestamp | null): string {
  if (!value) return '';
  const date = new Date(value);
  const now = new Date();
  const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const clock = date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
  if (date.getTime() >= midnight) return `今天 ${clock}`;
  if (date.getTime() >= midnight - 86_400_000) return `昨天 ${clock}`;
  if (date.getFullYear() === now.getFullYear()) return `${date.getMonth() + 1}月${date.getDate()}日`;
  return date.toLocaleDateString('sv-SE');
}

/** Hide the user name in a path: C:\Users\name\Vault becomes ~\Vault. */
export const shortenHome = (path: string) =>
  path.replace(/^(?:[A-Za-z]:[\\/]Users[\\/][^\\/]+|\/(?:home|Users)\/[^/]+)/i, '~');

/** The last folder of a workspace path. */
export const workspaceName = (path: string) =>
  path.split(/[\\/]+/).filter(Boolean).at(-1) ?? path;
