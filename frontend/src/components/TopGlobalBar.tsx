import type { Stats } from '../api/types';
import { formatCount, formatTime, shortenHome } from '../lib/format';
import { toggleTheme, useTheme } from '../lib/hooks';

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
  const theme = useTheme();
  const runs = stats?.last_runs ?? [];
  const failed = runs.some((run) => run.status === 'failed');
  const warnings = runs.reduce((sum, run) => sum + run.warnings, 0);
  const attention = failed || warnings > 0;
  const hidden = stats ? stats.total_conversations - stats.view_counts.all : 0;
  const summary = stats
    ? `已保护 ${formatCount(stats.total_conversations)} 条对话` +
      (hidden > 0 ? `（列表显示 ${formatCount(stats.view_counts.all)}）` : '') +
      ' · ' +
      (stats.last_sync_at ? `${formatTime(stats.last_sync_at)} 同步` : '尚未同步')
    : '正在读取保险库…';
  const explanation = stats
    ? `保险库共 ${formatCount(stats.total_conversations)} 条对话` +
      (hidden > 0
        ? `，列表显示 ${formatCount(stats.view_counts.all)} 条。另外 ${formatCount(hidden)} 条是空对话或内部对话，` +
          '同样已备份，勾选「显示空/内部对话」即可查看。'
        : '，全部显示在列表中。')
    : undefined;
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
            本地只增不删保险库{stats && ` · ${shortenHome(stats.vault_dir)}`}
          </p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {attention && !syncing ? (
          <button type="button" className={pill} title={explanation} onClick={onShowWarnings}>
            <span aria-hidden className={`size-2 rounded-full ${dot}`} />
            {summary} ·{' '}
            <span className="text-warning-text">
              {failed ? '上次同步有失败' : `${warnings} 条告警`}
            </span>
          </button>
        ) : (
          <span role="status" className={pill} title={explanation}>
            <span aria-hidden className={`size-2 rounded-full ${dot}`} />
            {syncing ? '正在同步…' : summary}
          </span>
        )}
        <button
          type="button"
          className="btn"
          onClick={toggleTheme}
          aria-label={theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'}
        >
          {theme === 'dark' ? '☀ 浅色' : '☾ 深色'}
        </button>
        <button type="button" className="btn md:hidden" onClick={onOpenFilters}>
          筛选{filterCount > 0 && ` (${filterCount})`}
        </button>
        <button type="button" className="btn" onClick={onOpenImport}>
          导入网页导出
        </button>
        <button type="button" className="btn" onClick={onOpenSettings}>
          源目录设置
        </button>
        <button type="button" className="btn btn-primary" onClick={onSync} disabled={syncing}>
          {syncing ? '同步中…' : '立即增量同步'}
        </button>
      </div>
    </header>
  );
}
