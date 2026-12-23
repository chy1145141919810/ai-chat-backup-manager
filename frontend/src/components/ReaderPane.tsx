import { useCallback, useState, type FormEvent } from 'react';
import { exportUrl, getConversation, updateConversation } from '../api/client';
import type { ConversationDetail, ConversationUpdate } from '../api/types';
import { formatCount, formatFullTime, providerName, UNTITLED, workspaceName } from '../lib/format';
import { errorMessage, useAsync } from '../lib/hooks';
import { ContinueContextModal } from './ContinueContextModal';
import { MessageItem } from './MessageItem';
import { Notice, ProviderDot, Skeleton, WebBadge } from './common';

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

function MessageStream({
  conversation,
  messageId,
}: {
  conversation: ConversationDetail;
  messageId: number | undefined;
}) {
  const { messages, provider, origin } = conversation;
  const target = messages.findIndex((message) => message.id === messageId);
  const [start, setStart] = useState(Math.max(0, target - 10));
  const [end, setEnd] = useState(Math.max(0, target - 10) + WINDOW);
  const remaining = messages.length - end;
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-[860px] flex-col gap-3.5 px-4 py-5 sm:px-6">
        {messages.length === 0 && (
          <Notice title="这段对话没有可读的消息">
            Codex 子代理线程有时只包含加密内容，因此没有可以备份的文字。
          </Notice>
        )}
        {start > 0 && (
          <button
            type="button"
            className="btn"
            onClick={() => setStart(Math.max(0, start - WINDOW))}
          >
            显示更早的消息（还有 {formatCount(start)}）
          </button>
        )}
        {messages.slice(start, end).map((message) => (
          <MessageItem
            key={message.id}
            message={message}
            assistant={providerName(provider, origin)}
            highlighted={message.id === messageId}
          />
        ))}
        {remaining > 0 && (
          <div className="flex gap-2">
            <button type="button" className="btn flex-1" onClick={() => setEnd(end + WINDOW)}>
              显示后续消息（还有 {formatCount(remaining)}）
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => {
                setStart(Math.max(0, messages.length - WINDOW));
                setEnd(messages.length);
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

function Reader({
  id,
  messageId,
  version,
  onEdited,
  onBack,
}: {
  id: number;
  messageId: number | undefined;
  version: number;
  onEdited: (conversation: ConversationDetail) => void;
  onBack: () => void;
}) {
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
              {providerName(conversation.provider, conversation.origin)}
            </span>
            {conversation.origin === 'web_export' && <WebBadge />}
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
          <TagEditor tags={conversation.tags} onSave={(tags) => void save({ tags })} />
          {saveError && <p className="text-error text-xs">保存失败：{saveError}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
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
      <MessageStream key={messageId} conversation={conversation} messageId={messageId} />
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
  onEdited: (conversation: ConversationDetail) => void;
  onBack: () => void;
  className: string;
}) {
  return (
    <main className={`bg-background min-w-0 flex-1 flex-col ${className}`}>
      {id === undefined ? (
        <Notice title="选择一段对话开始阅读">左侧可以按平台、工作区和标签筛选</Notice>
      ) : (
        <Reader key={id} id={id} {...props} />
      )}
    </main>
  );
}
