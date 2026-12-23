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
  formatCount,
  formatFullTime,
  kindName,
  UNTITLED,
  workspaceName,
} from '../lib/format';
import { errorMessage, useAsync } from '../lib/hooks';
import { contains, toItems, type StepMode } from '../lib/steps';
import { ContinueContextModal } from './ContinueContextModal';
import { MessageItem } from './MessageItem';
import { StepGroup } from './StepGroup';
import { Notice, ProviderDot, SideBadge, Skeleton, WebBadge } from './common';

/** Long sessions hold thousands of messages, so only a part is rendered at a time. */
const WINDOW = 60;

function TagEditor({ tags, onSave }: { tags: string[]; onSave: (tags: string[]) => void }) {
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
            aria-label={`删除标签 ${tag}`}
            onClick={() => onSave(tags.filter((other) => other !== tag))}
          >
            ✕
          </button>
        </span>
      ))}
      <form onSubmit={add}>
        <input
          className="field w-28 py-0.5"
          placeholder="＋ 添加标签"
          aria-label="添加标签"
          maxLength={64}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
      </form>
    </div>
  );
}

function ExportMenu({ id }: { id: number }) {
  const [sanitize, setSanitize] = useState(true);
  return (
    <details
      className="relative"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
      }}
    >
      <summary className="btn list-none">导出 ▾</summary>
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
          自动脱敏（路径与密钥）
        </label>
        <a className="btn w-full" href={exportUrl(id, 'markdown', sanitize)} download>
          导出 Markdown
        </a>
        <a className="btn w-full" href={exportUrl(id, 'json', sanitize)} download>
          导出 JSON
        </a>
      </div>
    </details>
  );
}

const MODES: [StepMode, string][] = [
  ['collapsed', '折叠'],
  ['hidden', '隐藏'],
  ['expanded', '展开'],
];

function StepSwitch({ mode, onChange }: { mode: StepMode; onChange: (mode: StepMode) => void }) {
  return (
    <div
      role="group"
      aria-label="思考与工具过程"
      title="思考、工具调用和系统消息的显示方式，不影响备份与导出"
      className="border-border text-muted flex items-center gap-0.5 rounded-md border p-0.5 text-xs"
    >
      <span className="px-1.5">过程</span>
      {MODES.map(([value, name]) => (
        <button
          key={value}
          type="button"
          aria-pressed={mode === value}
          onClick={() => onChange(value)}
          className={`rounded px-2 py-1 ${
            mode === value ? 'bg-accent text-foreground font-semibold' : 'hover:text-foreground'
          }`}
        >
          {name}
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
          <Notice title="这段对话没有可读的消息">
            Codex 子代理线程有时只包含加密内容，因此没有可以备份的文字。
          </Notice>
        )}
        {messages.length > 0 && items.length === 0 && (
          <Notice title="这段对话只有内部过程">把上方的「过程」切换为「折叠」即可查看</Notice>
        )}
        {start > 0 && (
          <button
            type="button"
            className="btn"
            onClick={() => setStart(Math.max(0, start - WINDOW))}
          >
            显示更早的内容（还有 {formatCount(start)} 项）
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
              显示后续内容（还有 {formatCount(remaining)} 项）
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => {
                setStart(Math.max(0, items.length - WINDOW));
                setEnd(items.length);
              }}
            >
              跳到最后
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
  const { parent_conversation: parent, side_conversations: chats } = conversation;
  return (
    <>
      {parent && (
        <button
          type="button"
          className="text-link block max-w-full truncate text-left text-xs hover:underline"
          title="打开所属的对话"
          onClick={() => onSelect(parent.id)}
        >
          ↳ 侧栏 · 属于《{parent.title ?? UNTITLED}》
        </button>
      )}
      {chats.length > 0 && (
        <div className="flex max-h-20 flex-wrap items-center gap-1.5 overflow-y-auto text-xs">
          <span className="text-muted">侧栏聊天：</span>
          {chats.map((chat) => (
            <button
              key={chat.id}
              type="button"
              className="badge hover:text-foreground max-w-60"
              title={chat.title ?? UNTITLED}
              onClick={() => onSelect(chat.id)}
            >
              <span className="truncate">{chat.title ?? UNTITLED}</span>
              <span className="ml-1 shrink-0">· {formatCount(chat.message_count)} 条</span>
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
  const scroller = useRef<HTMLDivElement>(null);
  const [anchor, setAnchor] = useState<{ messageId?: number; at?: Anchor }>({});
  const load = useCallback((signal: AbortSignal) => getConversation(id, signal), [id]);
  const { data, error } = useAsync(load, version);
  const [saved, setSaved] = useState<Pick<ConversationDetail, 'starred' | 'tags'>>();
  const [saveError, setSaveError] = useState<string>();
  const [packing, setPacking] = useState(false);

  const back = (
    <button type="button" className="btn sm:hidden" onClick={onBack}>
      ← 返回列表
    </button>
  );
  if (!data) {
    return error ? (
      <Notice title="无法打开对话">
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
      setSaveError(errorMessage(reason));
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
            <span>· {formatCount(conversation.message_count)} 条消息</span>
            {conversation.source_missing && (
              <span
                className="badge badge-warn"
                title={
                  conversation.missing_since
                    ? `${formatFullTime(conversation.missing_since)} 发现源端缺失`
                    : undefined
                }
              >
                源端已删 · 已保底
              </span>
            )}
          </div>
          <h2 className="line-clamp-2 text-base font-semibold wrap-anywhere">
            {conversation.title ?? UNTITLED}
          </h2>
          <RelatedChats conversation={conversation} onSelect={onSelect} />
          <TagEditor tags={conversation.tags} onSave={(tags) => void save({ tags })} />
          {saveError && <p className="text-error text-xs">保存失败：{saveError}</p>}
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
            {conversation.starred ? '★ 已收藏' : '☆ 收藏'}
          </button>
          <ExportMenu id={id} />
          <button type="button" className="btn btn-primary" onClick={() => setPacking(true)}>
            复制续聊 Context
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
  const [mode, setMode] = useState<StepMode>('collapsed');
  return (
    <main className={`bg-background min-w-0 flex-1 flex-col ${className}`}>
      {id === undefined ? (
        <Notice title="选择一段对话开始阅读">左侧可以按平台、工作区和标签筛选</Notice>
      ) : (
        <Reader key={id} id={id} mode={mode} onMode={setMode} {...props} />
      )}
    </main>
  );
}
