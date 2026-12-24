import { useSyncExternalStore } from 'react';
import { en, zh, type Messages } from './messages';

type Language = 'zh' | 'en';

const STORAGE_KEY = 'language';
const MESSAGES: Record<Language, Messages> = { zh, en };
const listeners = new Set<() => void>();

function initialLanguage(): Language {
  const stored = localStorage.getItem(STORAGE_KEY);
  if (stored === 'zh' || stored === 'en') return stored;
  return navigator.language.toLowerCase().startsWith('zh') ? 'zh' : 'en';
}

let language = initialLanguage();

/**
 * The texts in the current language, for code outside of components. A component that shows the
 * result has to call `useMessages` itself, or it keeps the old language after a switch.
 */
export const messages = () => MESSAGES[language];

export function applyLanguage() {
  document.documentElement.lang = language === 'zh' ? 'zh-CN' : 'en';
  document.title = messages().documentTitle;
}

export function toggleLanguage() {
  language = language === 'zh' ? 'en' : 'zh';
  localStorage.setItem(STORAGE_KEY, language);
  applyLanguage();
  listeners.forEach((listener) => listener());
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

export const useMessages = () => useSyncExternalStore(subscribe, messages);

/** An error with a text of this interface, in contrast to one from the API. */
export class InterfaceError extends Error {
  readonly describe: (t: Messages) => string;

  constructor(describe: (t: Messages) => string, options?: ErrorOptions) {
    super(describe(en), options);
    this.describe = describe;
  }
}

/** Call this while rendering, so that the text follows the language. */
export function errorMessage(error: unknown): string {
  const t = messages();
  if (error instanceof InterfaceError) return error.describe(t);
  return error instanceof Error ? error.message : t.errors.unknown;
}
