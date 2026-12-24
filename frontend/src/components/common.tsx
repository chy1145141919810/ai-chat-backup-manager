import { useEffect, useRef, type ReactNode } from 'react';
import type { ProviderId } from '../api/types';
import { PROVIDERS } from '../lib/format';
import { useMessages } from '../lib/i18n';

export function ProviderDot({ provider }: { provider: ProviderId }) {
  return (
    <span aria-hidden className={`size-2 shrink-0 rounded-full ${PROVIDERS[provider].dot}`} />
  );
}

/** Marks conversations from a web export, as opposed to those of a local application. */
export function WebBadge() {
  const t = useMessages();
  return (
    <span className="badge" title={t.webBadgeHint}>
      {t.webBadge}
    </span>
  );
}

/** Marks a chat that was opened next to another conversation. */
export function SideBadge() {
  const t = useMessages();
  return (
    <span className="badge" title={t.sideBadgeHint}>
      {t.sideBadge}
    </span>
  );
}

export function Skeleton({ rows }: { rows: number }) {
  const t = useMessages();
  return (
    <div role="status" aria-label={t.loading} className="animate-pulse">
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="border-border space-y-2 border-b p-3">
          <div className="bg-accent h-3 w-1/3 rounded" />
          <div className="bg-accent h-4 w-5/6 rounded" />
          <div className="bg-accent h-3 w-1/2 rounded" />
        </div>
      ))}
    </div>
  );
}

export function Notice({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="text-muted flex flex-col items-center gap-2 px-6 py-10 text-center text-xs">
      <p className="text-foreground text-sm font-medium">{title}</p>
      {children}
    </div>
  );
}

/** A native dialog: it traps focus, closes on Escape and makes the page behind it inert. */
export function Modal({
  title,
  subtitle,
  onClose,
  drawer = false,
  children,
}: {
  title: string;
  subtitle?: string;
  onClose: () => void;
  /** Attach it to the left edge, over the full height. */
  drawer?: boolean;
  children: ReactNode;
}) {
  const t = useMessages();
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);
  return (
    <dialog
      ref={dialog}
      aria-label={title}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onMouseDown={(event) => {
        if (event.target === dialog.current) onClose();
      }}
      className={`border-border bg-card text-foreground p-0 backdrop:bg-black/50 ${
        drawer
          ? 'm-0 h-dvh max-h-none w-72 max-w-[85vw] border-r'
          : 'm-auto max-h-[90dvh] w-[calc(100%-2rem)] max-w-2xl rounded-xl border'
      }`}
    >
      <div className="border-border flex items-start justify-between gap-3 border-b px-4 py-3">
        <div>
          <h2 className="font-semibold">{title}</h2>
          {subtitle && <p className="text-muted text-xs">{subtitle}</p>}
        </div>
        <button type="button" className="btn" onClick={onClose} aria-label={t.close}>
          ✕
        </button>
      </div>
      {children}
    </dialog>
  );
}
