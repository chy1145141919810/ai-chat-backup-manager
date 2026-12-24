import { useCallback, useEffect, useState } from 'react';
import { getStats, runSync } from './api/client';
import type { ConversationDetail, ConversationSummary, SyncRun } from './api/types';
import { ConversationListPane } from './components/ConversationListPane';
import { FilterDrawer, LeftSidebar } from './components/LeftSidebar';
import { ReaderPane } from './components/ReaderPane';
import { SourcesSettingsModal } from './components/SourcesSettingsModal';
import { TopGlobalBar } from './components/TopGlobalBar';
import { WebImportModal } from './components/WebImportModal';
import { activeFilters, INITIAL_FILTERS, toQuery, type Filters } from './lib/filters';
import { PROVIDERS } from './lib/format';
import { useAsync } from './lib/hooks';
import { errorMessage, useMessages } from './lib/i18n';

interface Selection {
  id: number;
  messageId?: number;
}

function selectionFromUrl(): Selection | undefined {
  const match = /^\/conversations\/(\d+)$/.exec(window.location.pathname);
  return match ? { id: Number(match[1]) } : undefined;
}

function SyncReport({
  runs,
  error,
  onClose,
}: {
  runs: SyncRun[];
  error: unknown;
  onClose: () => void;
}) {
  const t = useMessages();
  return (
    <div
      role="status"
      className="border-border bg-card flex items-start justify-between gap-3 border-b px-4 py-2.5 text-xs"
    >
      <div className="max-h-40 min-w-0 flex-1 space-y-1 overflow-y-auto">
        {error !== undefined && (
          <p className="text-error">{t.report.failed(errorMessage(error))}</p>
        )}
        {runs.map((run) => (
          <div key={run.id}>
            <span className="font-medium">{PROVIDERS[run.provider].label}</span>{' '}
            <span className={run.status === 'success' ? 'text-success' : 'text-warning-text'}>
              {t.report.status[run.status]}
            </span>
            {t.report.counts(run.created, run.updated, run.unchanged)}
            {run.marked_missing > 0 && t.report.missing(run.marked_missing)}
            {run.detail && (
              <p className="text-muted wrap-anywhere whitespace-pre-wrap">{run.detail}</p>
            )}
          </div>
        ))}
      </div>
      <button type="button" className="btn" onClick={onClose} aria-label={t.report.close}>
        ✕
      </button>
    </div>
  );
}

export default function App() {
  useMessages(); // everything below follows the language, also what is not a component
  const [filters, setFilters] = useState<Filters>(INITIAL_FILTERS);
  const [selection, setSelection] = useState(selectionFromUrl);
  const [firstId, setFirstId] = useState<number>();
  const [edited, setEdited] = useState<ReadonlyMap<number, ConversationSummary>>(new Map());
  const [dialog, setDialog] = useState<'settings' | 'import' | 'filters'>();
  const [syncing, setSyncing] = useState(false);
  const [report, setReport] = useState<{ runs: SyncRun[]; error?: unknown }>();
  /** Raised after a sync, which can change everything. */
  const [version, setVersion] = useState(0);
  /** Raised after an edit, which only changes the counts. */
  const [edits, setEdits] = useState(0);
  const loadStats = useCallback(
    (signal: AbortSignal) => getStats(toQuery(filters), signal),
    [filters],
  );
  const {
    data: stats,
    error: statsError,
    loading: statsLoading,
  } = useAsync(loadStats, version + edits);
  /** Set until it is known whether the workspace and the tag exist in the new source. */
  const [sourceChanged, setSourceChanged] = useState(false);
  if (sourceChanged && stats && !statsLoading) {
    setSourceChanged(false);
    const { workspace, tag } = filters;
    const noWorkspace =
      workspace && !stats.top_workspaces.some((count) => count.workspace === workspace);
    const noTag = tag && !stats.tags.some((count) => count.name === tag);
    if (noWorkspace || noTag) {
      setFilters({
        ...filters,
        workspace: noWorkspace ? undefined : workspace,
        tag: noTag ? undefined : tag,
      });
    }
  }

  useEffect(() => {
    const restore = () => setSelection(selectionFromUrl());
    window.addEventListener('popstate', restore);
    return () => window.removeEventListener('popstate', restore);
  }, []);

  const select = useCallback((id: number, messageId?: number) => {
    const path = `/conversations/${id}`;
    if (window.location.pathname !== path) window.history.pushState(null, '', path);
    setSelection({ id, messageId });
  }, []);
  const showList = () => {
    window.history.pushState(null, '', '/');
    setSelection(undefined);
  };
  const change = useCallback((update: Partial<Filters>) => {
    setFilters((current) => ({ ...current, ...update }));
    if ('provider' in update || 'category' in update) setSourceChanged(true);
  }, []);
  const onEdited = useCallback((conversation: ConversationDetail) => {
    setEdited((current) => new Map(current).set(conversation.id, conversation));
    setEdits((count) => count + 1);
  }, []);

  const reload = useCallback(() => {
    setEdited(new Map());
    setVersion((current) => current + 1);
  }, []);
  const closeDialog = useCallback(() => setDialog(undefined), []);

  const sync = async () => {
    if (syncing) return;
    setSyncing(true);
    setReport(undefined);
    try {
      const { runs } = await runSync();
      setReport({ runs });
      reload();
    } catch (error) {
      setReport({ runs: [], error });
    } finally {
      setSyncing(false);
    }
  };

  // On wide screens the first conversation is shown until another one is chosen.
  const shownId = selection?.id ?? firstId;
  return (
    <div className="border-border mx-auto flex h-dvh max-w-[1480px] flex-col min-[1480px]:border-x">
      <TopGlobalBar
        stats={stats}
        syncing={syncing}
        onSync={() => void sync()}
        onOpenSettings={() => setDialog('settings')}
        onOpenImport={() => setDialog('import')}
        onOpenFilters={() => setDialog('filters')}
        filterCount={activeFilters(filters)}
        onShowWarnings={() => setReport({ runs: stats?.last_runs ?? [] })}
      />
      {statsError && (
        <p role="alert" className="border-border bg-card text-error border-b px-4 py-2 text-xs">
          {statsError}
        </p>
      )}
      {report && <SyncReport {...report} error={report.error} onClose={() => setReport(undefined)} />}
      <div className="flex min-h-0 flex-1">
        <LeftSidebar stats={stats} filters={filters} onChange={change} />
        <ConversationListPane
          filters={filters}
          onChange={change}
          version={version}
          edited={edited}
          selectedId={shownId}
          selectedMessageId={selection?.messageId}
          onSelect={select}
          onFirstLoad={setFirstId}
          onSync={() => void sync()}
          hasData={(stats?.total_conversations ?? 1) > 0}
          className={selection ? 'hidden sm:flex' : 'flex'}
        />
        <ReaderPane
          id={shownId}
          messageId={selection?.messageId}
          version={version}
          onSelect={select}
          onEdited={onEdited}
          onBack={showList}
          className={selection ? 'flex' : 'hidden sm:flex'}
        />
      </div>
      {dialog === 'settings' && <SourcesSettingsModal onClose={closeDialog} />}
      {dialog === 'import' && <WebImportModal onClose={closeDialog} onImported={reload} />}
      {dialog === 'filters' && (
        <FilterDrawer stats={stats} filters={filters} onChange={change} onClose={closeDialog} />
      )}
    </div>
  );
}
