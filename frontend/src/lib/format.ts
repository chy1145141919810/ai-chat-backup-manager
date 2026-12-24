import type { Category, Origin, ProviderId, Timestamp } from '../api/types';
import { messages } from './i18n';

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

export const CATEGORIES: Category[] = ['chat', 'code', 'project'];

/** The product that the conversations of a category come from. */
const PRODUCTS: Record<ProviderId, Record<Category, string>> = {
  claude: { chat: 'Claude', code: 'Claude Code', project: 'Claude' },
  chatgpt: { chat: 'ChatGPT', code: 'Codex', project: 'Codex' },
  gemini: { chat: 'Gemini', code: 'Antigravity', project: 'Antigravity' },
  mock: { chat: 'Mock', code: 'Mock', project: 'Mock' },
};

/** The name of a category in the filters, for example "Claude Projects". */
export function categoryName(provider: ProviderId, category: Category): string {
  const t = messages();
  const product = PRODUCTS[provider][category];
  return { chat: t.chatsOf(product), code: product, project: t.projectsOf(product) }[category];
}

interface Source {
  provider: ProviderId;
  origin: Origin;
  category: Category;
}

/** What kind of conversation it is, for example "Claude Project". */
export function kindName({ provider, origin, category }: Source): string {
  const t = messages();
  // Projects on the website are not those of the coding tool.
  const product =
    origin === 'web_export' && category === 'project'
      ? PROVIDERS[provider].webLabel
      : PRODUCTS[provider][category];
  return { chat: t.chatOf(product), code: product, project: t.projectOf(product) }[category];
}

/** Who answers: the chat of the website or the coding tool of the same company. */
export const assistantName = ({ provider, origin }: Source) =>
  origin === 'web_export' ? PROVIDERS[provider].webLabel : PRODUCTS[provider].code;

export const formatCount = (value: number) => value.toLocaleString('en-US');

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export const formatFullTime = (value: Timestamp) => new Date(value).toLocaleString(messages().locale);

/** Today 5:40 PM / Yesterday 6:12 PM / Mar 5 / 2025-03-05, or 今天 17:40 / 昨天 18:12 / 3月5日 */
export function formatTime(value: Timestamp | null): string {
  if (!value) return '';
  const t = messages();
  const date = new Date(value);
  const now = new Date();
  const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const clock = date.toLocaleTimeString(t.locale, { hour: 'numeric', minute: '2-digit' });
  if (date.getTime() >= midnight) return t.today(clock);
  if (date.getTime() >= midnight - 86_400_000) return t.yesterday(clock);
  if (date.getFullYear() === now.getFullYear()) return t.dayOfYear(date);
  return date.toLocaleDateString('sv-SE');
}

/** Hide the user name in a path: C:\Users\name\Vault becomes ~\Vault. */
export const shortenHome = (path: string) =>
  path.replace(/^(?:[A-Za-z]:[\\/]Users[\\/][^\\/]+|\/(?:home|Users)\/[^/]+)/i, '~');

/** A workspace is a path or the name of a project, which can contain a slash as well. */
const folders = (workspace: string) =>
  /^(?:[A-Za-z]:)?[\\/]/.test(workspace) ? workspace.split(/[\\/]+/).filter(Boolean) : [workspace];

/** The last folder of a workspace path, or the name of the project. */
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
