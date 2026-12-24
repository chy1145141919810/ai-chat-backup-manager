import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type RefObject,
} from 'react';
import { exportUrl, getConversation, updateConversation } from '../api/client';
import type { ConversationDetail, ConversationUpdate } from '../api/types';
import {
  assistantName,
  formatFullTime,
  kindName,
  workspaceName,
} from '../lib/format';
import { useAsync } from '../lib/hooks';
import { errorMessage, useMessages } from '../lib/i18n';
import { contains, toItems, type StepMode } from '../lib/steps';
import { ContinueContextModal } from './ContinueContextModal';
import { MessageItem } from './MessageItem';
import { StepGroup } from './StepGroup';
import { Notice, ProviderDot, SideBadge, Skeleton, WebBadge } from './common';

/** Long sessions hold thousands of messages, so only a part is rendered at a time. */
const WINDOW = 60;

function TagEditor({ tags, onSave }: { tags: string[]; onSave: (tags: string[]) => void }) {
  const { reader } = useMessages();
  const [draft, setDraft] = useState('');
  const add = (event: FormEvent) => {
    event.preventDefault();
    const tag = draft.trim().replace(/^#/, '');
    if (tag) onSave([...tags, tag]);
    setDraft('');
  };
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {tags.map((tag) => (
        <span key={tag} className="badge">
          <span className="truncate">#{tag}</span>
          <button
            type="button"
            className="hover:text-foreground ml-1"
            aria-label={reader.removeTag(tag)}
            onClick={() => onSave(tags.filter((other) => other !== tag))}
          >
            ✕
          </button>
        </span>
      ))}
      <form onSubmit={add}>
        <input
          className="field w-28 py-0.5"
          placeholder={reader.addTagPlaceholder}
          aria-label={reader.addTag}
          maxLength={64}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
      </form>
    </div>
  );
}

function ExportMenu({ id }: { id: number }) {
  const { reader } = useMessages();
  const [sanitize, setSanitize] = useState(true);
  return (
    <details
      className="relative"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
      }}
    >
      <summary className="btn list-none">{reader.export}</summary>
      <div
        tabIndex={-1}
        className="border-border bg-card absolute right-0 z-10 mt-1 w-52 space-y-2 rounded-lg border p-3 shadow-lg"
      >
        <label className="flex items-center gap-1.5 text-xs">
          <input
            type="checkbox"
            checked={sanitize}
            onChange={(event) => setSanitize(event.target.checked)}
          />
          {reader.sanitize}
        </label>
        <a className="btn w-full" href={exportUrl(id, 'markdown', sanitize)} download>
          {reader.exportMarkdown}
        </a>
        <a className="btn w-full" href={exportUrl(id, 'json', sanitize)} download>
          {reader.exportJson}
        </a>
      </div>
    </details>
  );
}

const MODES: StepMode[] = ['collapsed', 'hidden', 'expanded'];

function StepSwitch({ mode, onChange }: { mode: StepMode; onChange: (mode: StepMode) => void }) {
  const { reader } = useMessages();
  return (
    <div
      role="group"
      aria-label={reader.stepsLabel}
      title={reader.stepsHint}
      className="border-border text-muted flex items-center gap-0.5 rounded-md border p-0.5 text-xs"
    >
      <span className="px-1.5">{reader.steps}</span>
      {MODES.map((value) => (
        <button
          key={value}
          type="button"
          aria-pressed={mode === value}
          onClick={() => onChange(value)}
          className={`rounded px-2 py-1 ${
            mode === value ? 'bg-accent text-foreground font-semibold' : 'hover:text-foreground'
          }`}
        >
          {reader.stepModes[value]}
        </button>
      ))}
    </div>
  );
}

/** A message of the user or the assistant and where it is on the screen. */
interface Anchor {
  id: number;
  top: number;
}

/** The first such message in view. It exists in every mode, unlike the steps around it. */
function spokenInView(scroller: HTMLElement | null): Anchor | undefined {
  if (!scroller || scroller.scrollTop === 0) return undefined;
  const { top } = scroller.getBoundingClientRect();
  const spoken = [...scroller.querySelectorAll<HTMLElement>('[data-spoken]')];
  const found = spoken.find((e) => e.getBoundingClientRect().bottom > top) ?? spoken.at(-1);
  return found && { id: Number(found.dataset.spoken), top: found.getBoundingClientRect().top };
}

function MessageStream({
  scroller,
  conversation,
  mode,
  messageId,
  anchor,
}: {
  scroller: RefObject<HTMLDivElement | null>;
  conversation: ConversationDetail;
  mode: StepMode;
  messageId: number | undefined;
  /** Where to continue reading after the mode was changed. */
  anchor: Anchor | undefined;
}) {
  const { reader } = useMessages();
  const { messages } = conversation;
  const assistant = assistantName(conversation);
  const items = useMemo(() => toItems(messages, mode, messageId), [messages, mode, messageId]);
  const target = items.findIndex((item) => contains(item, anchor?.id ?? messageId));
  const [start, setStart] = useState(Math.max(0, target - 10));
  const [end, setEnd] = useState(Math.max(0, target - 10) + WINDOW);
  const remaining = items.length - end;
  useEffect(() => {
    const element = anchor && scroller.current?.querySelector(`[data-spoken="${anchor.id}"]`);
    if (element) scroller.current?.scrollBy(0, element.getBoundingClientRect().top - anchor.top);
  }, [scroller, anchor]);
  return (
    <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-[860px] flex-col gap-3.5 px-4 py-5 sm:px-6">
        {messages.length === 0 && (
          <Notice title={reader.noMessages}>
            {reader.noMessagesHint}
          </Notice>
        )}
        {messages.length > 0 && items.length === 0 && (
          <Notice title={reader.onlySteps}>{reader.onlyStepsHint}</Notice>
        )}
        {start > 0 && (
          <button
            type="button"
            className="btn"
            onClick={() => setStart(Math.max(0, start - WINDOW))}
          >
            {reader.showEarlier(start)}
          </button>
        )}
        {items.slice(start, end).map((item) =>
          item.type === 'message' ? (
            <MessageItem
              key={item.message.id}
              message={item.message}
              assistant={assistant}
              highlighted={item.message.id === messageId}
            />
          ) : (
            <StepGroup
              key={item.messages[0].id}
              messages={item.messages}
              assistant={assistant}
              targetId={contains(item, messageId) ? messageId : undefined}
            />
          ),
        )}
        {remaining > 0 && (
          <div className="flex gap-2">
            <button type="button" className="btn flex-1" onClick={() => setEnd(end + WINDOW)}>
              {reader.showLater(remaining)}
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => {
                setStart(Math.max(0, items.length - WINDOW));
                setEnd(items.length);
              }}
            >
              {reader.toEnd}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

/** Links between a conversation and the side chats that were opened next to it. */
function RelatedChats({
  conversation,
  onSelect,
}: {
  conversation: ConversationDetail;
  onSelect: (id: number) => void;
}) {
  const t = useMessages();
  const { parent_conversation: parent, side_conversations: chats } = conversation;
  return (
    <>
      {parent && (
        <button
          type="button"
          className="text-link block max-w-full truncate text-left text-xs hover:underline"
          title={t.reader.openParent}
          onClick={() => onSelect(parent.id)}
        >
          {t.reader.parent(parent.title ?? t.untitled)}
        </button>
      )}
      {chats.length > 0 && (
        <div className="flex max-h-20 flex-wrap items-center gap-1.5 overflow-y-auto text-xs">
          <span className="text-muted">{t.reader.sideChats}</span>
          {chats.map((chat) => (
            <button
              key={chat.id}
              type="button"
              className="badge hover:text-foreground max-w-60"
              title={chat.title ?? t.untitled}
              onClick={() => onSelect(chat.id)}
            >
              <span className="truncate">{chat.title ?? t.untitled}</span>
              <span className="ml-1 shrink-0">· {t.list.messages(chat.message_count)}</span>
            </button>
          ))}
        </div>
      )}
    </>
  );
}

function Reader({
  id,
  messageId,
  version,
  mode,
  onMode,
  onSelect,
  onEdited,
  onBack,
}: {
  id: number;
  messageId: number | undefined;
  version: number;
  mode: StepMode;
  onMode: (mode: StepMode) => void;
  onSelect: (id: number) => void;
  onEdited: (conversation: ConversationDetail) => void;
  onBack: () => void;
}) {
  const t = useMessages();
  const scroller = useRef<HTMLDivElement>(null);
  const [anchor, setAnchor] = useState<{ messageId?: number; at?: Anchor }>({});
  const load = useCallback((signal: AbortSignal) => getConversation(id, signal), [id]);
  const { data, error } = useAsync(load, version);
  const [saved, setSaved] = useState<Pick<ConversationDetail, 'starred' | 'tags'>>();
  const [saveError, setSaveError] = useState<unknown>();
  const [packing, setPacking] = useState(false);

  const back = (
    <button type="button" className="btn sm:hidden" onClick={onBack}>
      {t.reader.back}
    </button>
  );
  if (!data) {
    return error ? (
      <Notice title={t.reader.openFailed}>
        {error}
        {back}
      </Notice>
    ) : (
      <Skeleton rows={4} />
    );
  }
  const conversation = { ...data, ...saved };
  const save = async (update: ConversationUpdate) => {
    // Show the change at once: the answer holds the whole conversation, which can be large.
    const { starred, tags } = conversation;
    setSaved({ starred, tags, ...update });
    try {
      const result = await updateConversation(id, update);
      setSaved({ starred: result.starred, tags: result.tags });
      setSaveError(undefined);
      onEdited(result);
    } catch (reason) {
      setSaved({ starred, tags });
      setSaveError(reason);
    }
  };

  return (
    <>
      <header className="border-border bg-card flex flex-wrap items-start justify-between gap-3 border-b px-4 py-3">
        <div className="min-w-0 flex-1 basis-72 space-y-1.5">
          {back}
          <div className="text-muted flex flex-wrap items-center gap-2 text-xs">
            <span className="border-border text-foreground inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5">
              <ProviderDot provider={conversation.provider} />
              {kindName(conversation)}
            </span>
            {conversation.origin === 'web_export' && <WebBadge />}
            {conversation.is_side_conversation && !conversation.parent_conversation && (
              <SideBadge />
            )}
            {conversation.model && <span className="font-mono">{conversation.model}</span>}
            {conversation.workspace && (
              <span title={conversation.workspace}>
                · #{workspaceName(conversation.workspace)}
              </span>
            )}
            <span>· {t.reader.messages(conversation.message_count)}</span>
            {conversation.source_missing && (
              <span
                className="badge badge-warn"
                title={
                  conversation.missing_since
                    ? t.reader.missingSince(formatFullTime(conversation.missing_since))
                    : undefined
                }
              >
                {t.deletedAtSource}
              </span>
            )}
          </div>
          <h2 className="line-clamp-2 text-base font-semibold wrap-anywhere">
            {conversation.title ?? t.untitled}
          </h2>
          <RelatedChats conversation={conversation} onSelect={onSelect} />
          <TagEditor tags={conversation.tags} onSave={(tags) => void save({ tags })} />
          {saveError !== undefined && (
            <p className="text-error text-xs">{t.reader.saveFailed(errorMessage(saveError))}</p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          <StepSwitch
            mode={mode}
            onChange={(next) => {
              setAnchor({ messageId, at: spokenInView(scroller.current) });
              onMode(next);
            }}
          />
          <button
            type="button"
            className="btn"
            aria-pressed={conversation.starred}
            onClick={() => void save({ starred: !conversation.starred })}
          >
            {conversation.starred ? t.reader.starred : t.reader.star}
          </button>
          <ExportMenu id={id} />
          <button type="button" className="btn btn-primary" onClick={() => setPacking(true)}>
            {t.reader.continue}
          </button>
        </div>
      </header>
      <MessageStream
        key={`${mode}-${messageId}`}
        scroller={scroller}
        conversation={conversation}
        mode={mode}
        messageId={messageId}
        anchor={anchor.messageId === messageId ? anchor.at : undefined}
      />
      {packing && <ContinueContextModal id={id} onClose={() => setPacking(false)} />}
    </>
  );
}

export function ReaderPane({
  id,
  className,
  ...props
}: {
  id: number | undefined;
  messageId: number | undefined;
  version: number;
  onSelect: (id: number) => void;
  onEdited: (conversation: ConversationDetail) => void;
  onBack: () => void;
  className: string;
}) {
  const { reader } = useMessages();
  const [mode, setMode] = useState<StepMode>('collapsed');
  return (
    <main className={`bg-background min-w-0 flex-1 flex-col ${className}`}>
      {id === undefined ? (
        <Notice title={reader.choose}>{reader.chooseHint}</Notice>
      ) : (
        <Reader key={id} id={id} mode={mode} onMode={setMode} {...props} />
      )}
    </main>
  );
}
