import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { listConversations, searchMessages } from '../api/client';
import type { ConversationSummary, SearchHit } from '../api/types';
import { toQuery, type Filters } from '../lib/filters';
import { formatTime, kindName, workspaceName } from '../lib/format';
import { useDebounced } from '../lib/hooks';
import { errorMessage, useMessages } from '../lib/i18n';
import { Snippet } from '../lib/snippet';
import { Notice, ProviderDot, SideBadge, Skeleton, WebBadge } from './common';

const PAGE_SIZE = 50;

interface Page<T> {
  items: T[];
  total: number;
}

/** A list that loads page by page. Give it a new `key` to start over. */
function PagedList<T>({
  load,
  onLoaded,
  getId,
  describeTotal,
  empty,
  children,
}: {
  load: (offset: number, signal?: AbortSignal) => Promise<Page<T>>;
  onLoaded?: (items: T[]) => void;
  getId: (item: T) => number;
  describeTotal: (total: number) => string;
  empty: ReactNode;
  children: (item: T) => ReactNode;
}) {
  const { list } = useMessages();
  const [page, setPage] = useState<Page<T>>();
  const [error, setError] = useState<unknown>();
  const [loadingMore, setLoadingMore] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    load(0, controller.signal).then(
      (first) => {
        if (controller.signal.aborted) return;
        setPage(first);
        setError(undefined);
        onLoaded?.(first.items);
      },
      (reason: unknown) => {
        if (!controller.signal.aborted) setError(reason);
      },
    );
    return () => controller.abort();
  }, [load, onLoaded]);

  const loadMore = async () => {
    if (!page) return;
    setLoadingMore(true);
    try {
      const next = await load(page.items.length);
      // A sync in between can shift the pages, so drop what is already there.
      const known = new Set(page.items.map(getId));
      setPage({
        total: next.total,
        items: [...page.items, ...next.items.filter((item) => !known.has(getId(item)))],
      });
      setError(undefined);
    } catch (reason) {
      setError(reason);
    } finally {
      setLoadingMore(false);
    }
  };

  const problem = error === undefined ? undefined : errorMessage(error);
  if (!page) {
    return problem ? <Notice title={list.loadFailed}>{problem}</Notice> : <Skeleton rows={8} />;
  }
  return (
    <>
      <p role="status" className="border-border text-muted border-b px-3 py-1.5 text-xs">
        {describeTotal(page.total)}
      </p>
      {page.items.length === 0 && empty}
      <ul>
        {page.items.map((item) => (
          <li key={getId(item)}>{children(item)}</li>
        ))}
      </ul>
      {problem && <p className="text-error p-3 text-xs">{problem}</p>}
      {page.items.length < page.total && (
        <div className="p-3 text-center">
          <button
            type="button"
            className="btn w-full"
            onClick={() => void loadMore()}
            disabled={loadingMore}
          >
            {loadingMore ? list.loadingMore : list.loadMore(page.total - page.items.length)}
          </button>
        </div>
      )}
    </>
  );
}

function Row({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-current={active || undefined}
      onClick={onClick}
      className={`border-border flex w-full flex-col gap-1.5 border-b p-3 text-left ${
        active ? 'bg-accent' : 'hover:bg-background'
      }`}
    >
      {children}
    </button>
  );
}

function ConversationRow({ conversation }: { conversation: ConversationSummary }) {
  const t = useMessages();
  const { provider, tags } = conversation;
  return (
    <>
      <span className="text-muted flex w-full items-center justify-between gap-2 text-xs">
        <span className="text-foreground flex items-center gap-1.5 font-medium">
          <ProviderDot provider={provider} />
          {kindName(conversation)}
          {conversation.origin === 'web_export' && <WebBadge />}
          {conversation.is_side_conversation && <SideBadge />}
        </span>
        <span>{formatTime(conversation.updated_at ?? conversation.created_at)}</span>
      </span>
      <span className="line-clamp-2 font-semibold wrap-anywhere">
        {conversation.title ?? t.untitled}
      </span>
      <span className="flex w-full items-end justify-between gap-2">
        <span className="flex min-w-0 flex-wrap gap-1">
          {conversation.source_missing && (
            <span className="badge badge-warn">{t.deletedAtSource}</span>
          )}
          {tags.slice(0, 2).map((tag) => (
            <span key={tag} className="badge">
              <span className="truncate">#{tag}</span>
            </span>
          ))}
          {tags.length > 2 && <span className="badge">+{tags.length - 2}</span>}
        </span>
        <span className="text-muted shrink-0 text-xs">
          {conversation.starred && <span aria-label={t.list.starred}>★ </span>}
          {t.list.messages(conversation.message_count)}
        </span>
      </span>
    </>
  );
}

function HitRow({ hit }: { hit: SearchHit }) {
  const t = useMessages();
  const kind = t.list.kinds[hit.kind];
  return (
    <>
      <span className="text-muted flex w-full items-center justify-between gap-2 text-xs">
        <span className="text-foreground flex min-w-0 items-center gap-1.5 font-medium">
          <ProviderDot provider={hit.provider} />
          <span className="truncate">{hit.title ?? t.untitled}</span>
        </span>
        <span className="shrink-0">{formatTime(hit.created_at)}</span>
      </span>
      <span className="line-clamp-3 text-xs leading-relaxed wrap-anywhere">
        <Snippet text={hit.snippet} />
      </span>
      <span className="text-muted truncate text-xs">
        {kind || t.list.roles[hit.role]}
        {hit.workspace && ` · #${workspaceName(hit.workspace)}`}
      </span>
    </>
  );
}

export function ConversationListPane({
  filters,
  onChange,
  version,
  edited,
  selectedId,
  selectedMessageId,
  onSelect,
  onFirstLoad,
  onSync,
  hasData,
  className,
}: {
  filters: Filters;
  onChange: (change: Partial<Filters>) => void;
  /** Changes when a sync brought new data. */
  version: number;
  /** Conversations whose star or tags changed since the list was loaded. */
  edited: ReadonlyMap<number, ConversationSummary>;
  selectedId: number | undefined;
  selectedMessageId: number | undefined;
  onSelect: (conversationId: number, messageId?: number) => void;
  onFirstLoad: (conversationId: number) => void;
  onSync: () => void;
  hasData: boolean;
  className: string;
}) {
  const { list, ...t } = useMessages();
  const [input, setInput] = useState('');
  const [includeTools, setIncludeTools] = useState(true);
  const query = useDebounced(input.trim(), 200);

  const loadHits = useCallback(
    (offset: number, signal?: AbortSignal) =>
      searchMessages(
        {
          ...toQuery(filters),
          q: query,
          include_tools: includeTools,
          limit: PAGE_SIZE,
          offset,
        },
        signal,
      ),
    [filters, query, includeTools],
  );
  const loadList = useCallback(
    (offset: number, signal?: AbortSignal) =>
      listConversations(
        { ...toQuery(filters), limit: PAGE_SIZE, offset },
        signal,
      ),
    [filters],
  );
  const reportFirst = useCallback(
    (items: ConversationSummary[]) => {
      if (items[0]) onFirstLoad(items[0].id);
    },
    [onFirstLoad],
  );
  const key = JSON.stringify([filters, version]);
  const narrowed = [
    filters.workspace && `#${workspaceName(filters.workspace)}`,
    filters.tag && list.tagFilter(filters.tag),
  ].filter(Boolean);

  return (
    <section
      aria-label={list.title}
      className={`border-border bg-content w-full shrink-0 flex-col border-r sm:w-80 lg:w-90 ${className}`}
    >
      <div className="border-border bg-card space-y-2 border-b p-3">
        <input
          type="search"
          className="field"
          placeholder={list.searchPlaceholder}
          aria-label={list.search}
          maxLength={500}
          value={input}
          onChange={(event) => setInput(event.target.value)}
        />
        <div className="text-muted flex flex-wrap gap-x-3 gap-y-1 text-xs">
          <label className="flex items-center gap-1">
            <input
              type="checkbox"
              checked={filters.view === 'missing' || filters.onlyMissing}
              onChange={(event) =>
                onChange(
                  event.target.checked
                    ? { onlyMissing: true }
                    : {
                        onlyMissing: false,
                        view: filters.view === 'missing' ? 'all' : filters.view,
                      },
                )
              }
            />
            {list.onlyMissing}
          </label>
          <label
            className="flex items-center gap-1"
            title={list.showHiddenHint}
          >
            <input
              type="checkbox"
              checked={filters.showHidden}
              onChange={(event) => onChange({ showHidden: event.target.checked })}
            />
            {list.showHidden}
          </label>
          {query && (
            <label className="flex items-center gap-1">
              <input
                type="checkbox"
                checked={includeTools}
                onChange={(event) => setIncludeTools(event.target.checked)}
              />
              {list.includeTools}
            </label>
          )}
        </div>
        {narrowed.length > 0 && (
          <button
            type="button"
            className="badge"
            title={filters.workspace}
            onClick={() => onChange({ workspace: undefined, tag: undefined })}
          >
            <span className="truncate">{narrowed.join(' · ')}</span>
            <span className="ml-1 shrink-0">{list.clear}</span>
          </button>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {query ? (
          <PagedList
            key={`${key}${includeTools}${query}`}
            load={loadHits}
            getId={(hit) => hit.message_id}
            describeTotal={list.hits}
            empty={<Notice title={list.noHits}>{list.noHitsHint}</Notice>}
          >
            {(hit) => (
              <Row
                active={hit.message_id === selectedMessageId}
                onClick={() => onSelect(hit.conversation_id, hit.message_id)}
              >
                <HitRow hit={hit} />
              </Row>
            )}
          </PagedList>
        ) : (
          <PagedList
            key={key}
            load={loadList}
            onLoaded={reportFirst}
            getId={(conversation) => conversation.id}
            describeTotal={list.conversations}
            empty={
              hasData ? (
                <Notice title={list.noMatch}>{list.noMatchHint}</Notice>
              ) : (
                <Notice title={list.emptyVault}>
                  <p>{list.emptyVaultHint}</p>
                  <button type="button" className="btn btn-primary" onClick={onSync}>
                    {t.syncNow}
                  </button>
                </Notice>
              )
            }
          >
            {(conversation) => (
              <Row
                active={conversation.id === selectedId}
                onClick={() => onSelect(conversation.id)}
              >
                <ConversationRow conversation={edited.get(conversation.id) ?? conversation} />
              </Row>
            )}
          </PagedList>
        )}
      </div>
    </section>
  );
}
