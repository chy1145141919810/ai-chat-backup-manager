import { memo, useEffect, useRef, useState, type ReactNode } from 'react';
import type { Message } from '../api/types';
import { formatFullTime, formatSize, formatTime } from '../lib/format';
import { useMessages } from '../lib/i18n';
import { isInjected, isStep, spokenText } from '../lib/steps';
import { Markdown } from './Markdown';

/** Rendering this much Markdown at once would make scrolling stutter. */
const LONG_TEXT = 12_000;

function Fold({
  title,
  initiallyOpen,
  children,
}: {
  title: ReactNode;
  initiallyOpen: boolean;
  children: () => ReactNode;
}) {
  const [open, setOpen] = useState(initiallyOpen);
  return (
    <details className="fold" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="text-muted px-2.5 py-1.5 font-medium">{title}</summary>
      {open && <div className="border-border border-t p-3">{children()}</div>}
    </details>
  );
}

function LongText({ text }: { text: string }) {
  const { message } = useMessages();
  const [expanded, setExpanded] = useState(text.length <= LONG_TEXT);
  if (expanded) return <Markdown text={text} />;
  return (
    <div className="space-y-2">
      <p className="leading-relaxed wrap-anywhere whitespace-pre-wrap">{text.slice(0, 1500)}…</p>
      <button type="button" className="btn" onClick={() => setExpanded(true)}>
        {message.showAll(text.length)}
      </button>
    </div>
  );
}

function readable(content: string): string {
  try {
    return JSON.stringify(JSON.parse(content), null, 2);
  } catch {
    return content;
  }
}

function Body({
  message,
  assistant,
  open,
}: {
  message: Message;
  assistant: string;
  open: boolean;
}) {
  const { message: t } = useMessages();
  if (message.kind === 'thinking') {
    return (
      <Fold title={t.thinking} initiallyOpen={open}>
        {() => <Markdown text={message.content} />}
      </Fold>
    );
  }
  if (message.kind !== 'text') {
    const isCall = message.kind === 'tool_call';
    return (
      <Fold
        initiallyOpen={open}
        title={
          <>
            {isCall ? t.toolCall : t.toolResult}
            <span className="text-link font-mono">{message.tool_name ?? 'tool'}</span>
            <span className="ml-2 font-normal">{t.characters(message.content.length)}</span>
          </>
        }
      >
        {() => (
          <pre className="code max-h-[60vh] overflow-y-auto wrap-anywhere whitespace-pre-wrap">
            {readable(message.content)}
          </pre>
        )}
      </Fold>
    );
  }
  const role = isInjected(message) ? 'system' : message.role;
  const name = { user: t.you, system: t.system, tool: t.tool, assistant }[role];
  const look = {
    user: 'bg-accent/50',
    assistant: 'bg-content',
    system: 'bg-transparent border-dashed',
    tool: 'bg-content',
  }[role];
  return (
    <article className={`border-border space-y-2.5 rounded-[10px] border px-4 py-3.5 ${look}`}>
      <header className="text-muted flex items-center justify-between gap-2 text-xs">
        <strong className="text-foreground">{name}</strong>
        <span className="font-mono">
          #{message.seq + 1}
          {message.created_at && (
            <time dateTime={message.created_at} title={formatFullTime(message.created_at)}>
              {' · '}
              {formatTime(message.created_at)}
            </time>
          )}
        </span>
      </header>
      <LongText text={spokenText(message)} />
    </article>
  );
}

export const MessageItem = memo(function MessageItem({
  message,
  assistant,
  highlighted,
}: {
  message: Message;
  assistant: string;
  /** Opened from a search hit: scroll here and show the content. */
  highlighted: boolean;
}) {
  const t = useMessages();
  const element = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (highlighted) element.current?.scrollIntoView({ block: 'start' });
  }, [highlighted]);
  return (
    <div
      ref={element}
      data-spoken={isStep(message) ? undefined : message.id}
      className={`scroll-mt-4 ${highlighted ? 'ring-warning rounded-[10px] ring-2' : ''}`}
    >
      <Body message={message} assistant={assistant} open={highlighted} />
      {message.attachments.length > 0 && (
        <ul aria-label={t.message.attachments} className="mt-2 flex flex-wrap gap-1.5">
          {message.attachments.map((attachment) => (
            <li key={attachment.id} className="badge">
              <span className="truncate">📎 {attachment.filename}</span>
              {attachment.size_bytes !== null && (
                <span className="ml-1 shrink-0">· {formatSize(attachment.size_bytes)}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
});
