import type { Origin, ProviderId, Timestamp } from '../api/types';

interface ProviderStyle {
  short: string;
  label: string;
  webLabel: string;
  dot: string;
}

export const PROVIDERS: Record<ProviderId, ProviderStyle> = {
  claude: {
    short: 'Claude',
    label: 'Claude Code',
    webLabel: 'Claude',
    dot: 'bg-claude',
  },
  chatgpt: {
    short: 'ChatGPT / Codex',
    label: 'Codex / ChatGPT',
    webLabel: 'ChatGPT',
    dot: 'bg-chatgpt',
  },
  gemini: {
    short: 'Gemini / Antigravity',
    label: 'Antigravity / Gemini',
    webLabel: 'Gemini',
    dot: 'bg-gemini',
  },
  mock: {
    short: 'Mock',
    label: 'Mock',
    webLabel: 'Mock',
    dot: 'bg-muted',
  },
};

/** A web export comes from the chat itself, not from the coding tool of the same company. */
export const providerName = (provider: ProviderId, origin: Origin) =>
  origin === 'web_export' ? PROVIDERS[provider].webLabel : PROVIDERS[provider].label;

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

const folders = (path: string) => path.split(/[\\/]+/).filter(Boolean);

/** The last folder of a workspace path. */
export const workspaceName = (path: string) => folders(path).at(-1) ?? path;

/** Names for a list of workspaces, with as many parent folders as it takes to tell them apart. */
export function workspaceLabels(paths: string[]): Map<string, string> {
  const label = (path: string, depth: number) => folders(path).slice(-depth).join('/') || path;
  return new Map(
    paths.map((path) => {
      let depth = 1;
      const isShared = () =>
        paths.some(
          (other) =>
            other !== path &&
            label(other, depth).toLowerCase() === label(path, depth).toLowerCase(),
        );
      while (depth < folders(path).length && isShared()) depth += 1;
      return [path, label(path, depth)];
    }),
  );
}
