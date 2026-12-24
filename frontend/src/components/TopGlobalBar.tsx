import type { Stats } from '../api/types';
import { formatTime, shortenHome } from '../lib/format';
import { toggleTheme, useTheme } from '../lib/hooks';
import { toggleLanguage, useMessages } from '../lib/i18n';

export function TopGlobalBar({
  stats,
  syncing,
  onSync,
  onOpenSettings,
  onOpenImport,
  onOpenFilters,
  filterCount,
  onShowWarnings,
}: {
  stats: Stats | undefined;
  syncing: boolean;
  onSync: () => void;
  onOpenSettings: () => void;
  onOpenImport: () => void;
  onOpenFilters: () => void;
  filterCount: number;
  onShowWarnings: () => void;
}) {
  const { bar, ...t } = useMessages();
  const theme = useTheme();
  const runs = stats?.last_runs ?? [];
  const failed = runs.some((run) => run.status === 'failed');
  const warnings = runs.reduce((sum, run) => sum + run.warnings, 0);
  const attention = failed || warnings > 0;
  const hidden = stats ? stats.total_conversations - stats.view_counts.all : 0;
  const summary = stats
    ? bar.protected(stats.total_conversations) +
      (hidden > 0 ? bar.listed(stats.view_counts.all) : '') +
      ' · ' +
      (stats.last_sync_at ? bar.syncedAt(formatTime(stats.last_sync_at)) : bar.neverSynced)
    : bar.readingVault;
  const explanation =
    stats &&
    (hidden > 0
      ? bar.someHidden(stats.total_conversations, stats.view_counts.all, hidden)
      : bar.allListed(stats.total_conversations));
  const dot = syncing ? 'bg-link animate-pulse' : attention ? 'bg-warning' : 'bg-success';
  const pill =
    'border-border bg-card text-muted inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs';
  return (
    <header className="border-border bg-sidebar flex flex-wrap items-center justify-between gap-3 border-b px-4 py-2.5">
      <div className="flex min-w-0 items-center gap-2.5">
        <div
          aria-hidden
          className="bg-primary text-primary-foreground flex size-7 shrink-0 items-center justify-center rounded-lg text-xs font-bold"
        >
          AC
        </div>
        <div className="min-w-0">
          <h1 className="font-semibold">AI Chat Backup Manager</h1>
          <p className="text-muted truncate text-xs">
            {bar.tagline}
            {stats && ` · ${shortenHome(stats.vault_dir)}`}
          </p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {attention && !syncing ? (
          <button type="button" className={pill} title={explanation} onClick={onShowWarnings}>
            <span aria-hidden className={`size-2 rounded-full ${dot}`} />
            {summary} ·{' '}
            <span className="text-warning-text">
              {failed ? bar.lastSyncFailed : bar.warnings(warnings)}
            </span>
          </button>
        ) : (
          <span role="status" className={pill} title={explanation}>
            <span aria-hidden className={`size-2 rounded-full ${dot}`} />
            {syncing ? bar.syncingStatus : summary}
          </span>
        )}
        <button
          type="button"
          className="btn"
          onClick={toggleTheme}
          aria-label={theme === 'dark' ? bar.toLight : bar.toDark}
        >
          {theme === 'dark' ? bar.light : bar.dark}
        </button>
        <button
          type="button"
          className="btn"
          onClick={toggleLanguage}
          aria-label={bar.switchLanguage}
          title={bar.switchLanguage}
        >
          {bar.otherLanguage}
        </button>
        <button type="button" className="btn md:hidden" onClick={onOpenFilters}>
          {bar.filters}
          {filterCount > 0 && ` (${filterCount})`}
        </button>
        <button type="button" className="btn" onClick={onOpenImport}>
          {bar.importExport}
        </button>
        <button type="button" className="btn" onClick={onOpenSettings}>
          {bar.sources}
        </button>
        <button type="button" className="btn btn-primary" onClick={onSync} disabled={syncing}>
          {syncing ? bar.syncing : t.syncNow}
        </button>
      </div>
    </header>
  );
}
