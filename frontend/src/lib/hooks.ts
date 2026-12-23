import { useCallback, useEffect, useState, useSyncExternalStore } from 'react';

export const errorMessage = (error: unknown) =>
  error instanceof Error ? error.message : '未知错误';

export function useDebounced<T>(value: T, delay: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

interface AsyncState<T> {
  load: unknown;
  version: number;
  data?: T;
  error?: string;
}

/**
 * Run `load`, again whenever it or `version` changes. `load` must be a stable callback.
 * `data` stays available during a reload; `loading` tells whether it is up to date.
 */
export function useAsync<T>(load: (signal: AbortSignal) => Promise<T>, version = 0) {
  const [state, setState] = useState<AsyncState<T>>();
  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) setState({ load, version, data });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) setState({ load, version, error: errorMessage(error) });
      },
    );
    return () => controller.abort();
  }, [load, version]);
  const loading = state?.load !== load || state.version !== version;
  return { data: state?.data, error: loading ? undefined : state.error, loading };
}

/** For browsers that refuse the clipboard API. Returns whether the text was copied. */
function copyBySelection(text: string): boolean {
  const area = document.createElement('textarea');
  area.value = text;
  area.style.position = 'fixed';
  area.style.opacity = '0';
  // Everything outside an open dialog is inert and cannot be selected.
  (document.querySelector('dialog[open]') ?? document.body).append(area);
  const focused = document.activeElement;
  area.select();
  try {
    return document.execCommand('copy');
  } finally {
    area.remove();
    if (focused instanceof HTMLElement) focused.focus();
  }
}

/** `copy` resolves to false when the browser does not allow it. */
export function useCopy() {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 2000);
    return () => clearTimeout(timer);
  }, [copied]);
  const copy = useCallback(async (text: string) => {
    const done = await navigator.clipboard.writeText(text).then(
      () => true,
      () => copyBySelection(text),
    );
    setCopied(done);
    return done;
  }, []);
  return { copied, copy };
}

// --- Theme: follows the system until the user picks the other one -------------------------

const STORAGE_KEY = 'theme';
const systemDark = window.matchMedia('(prefers-color-scheme: dark)');
const listeners = new Set<() => void>();
type Theme = 'light' | 'dark';

const systemTheme = (): Theme => (systemDark.matches ? 'dark' : 'light');

function currentTheme(): Theme {
  const stored = localStorage.getItem(STORAGE_KEY);
  return stored === 'light' || stored === 'dark' ? stored : systemTheme();
}

export function applyTheme() {
  document.documentElement.dataset.theme = currentTheme();
  listeners.forEach((listener) => listener());
}

systemDark.addEventListener('change', applyTheme);

export function toggleTheme() {
  const next: Theme = currentTheme() === 'dark' ? 'light' : 'dark';
  if (next === systemTheme()) localStorage.removeItem(STORAGE_KEY);
  else localStorage.setItem(STORAGE_KEY, next);
  applyTheme();
}

export const useTheme = () =>
  useSyncExternalStore((listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  }, currentTheme);
