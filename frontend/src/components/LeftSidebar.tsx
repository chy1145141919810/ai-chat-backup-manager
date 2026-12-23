import type { ReactNode } from 'react';
import type { ProviderId, Stats } from '../api/types';
import type { Filters, View } from '../lib/filters';
import { formatCount, PROVIDERS, workspaceName } from '../lib/format';
import { Modal, ProviderDot } from './common';

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title}>
      <h2 className="text-muted px-2 pb-1.5 text-xs font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Item({
  active,
  count,
  title,
  onClick,
  children,
}: {
  active: boolean;
  count?: number;
  title?: string;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      title={title}
      onClick={onClick}
      className={`flex w-full items-center justify-between gap-2 rounded-md px-2.5 py-1.5 text-left text-xs ${
        active
          ? 'bg-accent text-foreground font-semibold'
          : 'text-muted hover:bg-card hover:text-foreground'
      }`}
    >
      <span className="flex min-w-0 items-center gap-2 truncate">{children}</span>
      {count !== undefined && <span className="font-mono">{formatCount(count)}</span>}
    </button>
  );
}

const PLATFORMS: ProviderId[] = ['claude', 'chatgpt', 'gemini'];

interface Props {
  stats: Stats | undefined;
  filters: Filters;
  onChange: (change: Partial<Filters>) => void;
}

export function LeftSidebar(props: Props) {
  return (
    <aside
      aria-label="筛选"
      className="border-border bg-sidebar hidden w-57 shrink-0 flex-col justify-between gap-4 overflow-y-auto border-r p-3 md:flex"
    >
      <SidebarContent {...props} />
    </aside>
  );
}

/** The same filters for screens that are too narrow for the sidebar. */
export function FilterDrawer({ onClose, ...props }: Props & { onClose: () => void }) {
  return (
    <Modal title="筛选" drawer onClose={onClose}>
      <div className="space-y-4 p-3">
        <SidebarContent {...props} />
        <button type="button" className="btn btn-primary w-full" onClick={onClose}>
          查看结果
        </button>
      </div>
    </Modal>
  );
}

function SidebarContent({ stats, filters, onChange }: Props) {
  // The numbers match the list, which leaves out empty conversations unless asked.
  const visible = (count: { total: number; non_empty: number } | undefined) =>
    count ? (filters.showEmpty ? count.total : count.non_empty) : 0;
  const all = stats && {
    total: stats.total_conversations,
    non_empty: stats.non_empty_conversations,
  };
  const views: [View, string, number | undefined][] = [
    ['all', '全部对话', all && visible(all)],
    ['starred', '星标收藏', stats?.starred_count],
    ['missing', '源端已删（已保底）', stats?.tombstone_count],
  ];
  const providers = [
    ...PLATFORMS,
    ...(stats?.provider_counts.map((c) => c.provider).filter((p) => !PLATFORMS.includes(p)) ?? []),
  ];
  const workspaces = stats?.top_workspaces.filter((workspace) => visible(workspace) > 0) ?? [];

  return (
    <>
      <div className="space-y-4.5">
        <Group title="视图">
          {views.map(([view, name, count]) => (
            <Item
              key={view}
              active={filters.view === view}
              count={count}
              onClick={() => onChange({ view, onlyMissing: false })}
            >
              {name}
            </Item>
          ))}
        </Group>
        <Group title="AI 平台来源">
          <Item
            active={!filters.provider}
            count={all && visible(all)}
            onClick={() => onChange({ provider: undefined })}
          >
            全部平台
          </Item>
          {providers.map((provider) => (
            <Item
              key={provider}
              active={filters.provider === provider}
              count={
                stats && visible(stats.provider_counts.find((c) => c.provider === provider))
              }
              onClick={() => onChange({ provider })}
            >
              <ProviderDot provider={provider} />
              {PROVIDERS[provider].short}
            </Item>
          ))}
        </Group>
        <Group title="工作区">
          <Item
            active={!filters.workspace}
            onClick={() => onChange({ workspace: undefined })}
          >
            全部工作区
          </Item>
          {workspaces.map((workspace) => (
            <Item
              key={workspace.workspace}
              active={filters.workspace === workspace.workspace}
              count={visible(workspace)}
              title={workspace.workspace}
              onClick={() =>
                onChange({
                  workspace:
                    filters.workspace === workspace.workspace ? undefined : workspace.workspace,
                })
              }
            >
              <span className="truncate"># {workspaceName(workspace.workspace)}</span>
            </Item>
          ))}
        </Group>
        <Group title="标签">
          {stats?.tags.length === 0 && (
            <p className="text-muted px-2.5 text-xs">还没有标签，可在对话顶部添加</p>
          )}
          {stats?.tags.map((tag) => (
            <Item
              key={tag.name}
              active={filters.tag === tag.name}
              count={tag.count}
              onClick={() => onChange({ tag: filters.tag === tag.name ? undefined : tag.name })}
            >
              <span className="truncate">#{tag.name}</span>
            </Item>
          ))}
        </Group>
      </div>
      <div className="border-border bg-card space-y-1 rounded-lg border p-2.5 text-xs">
        <div className="flex justify-between">
          <strong>保险库状态</strong>
          <span className="text-success">Append-Only</span>
        </div>
        <div className="text-muted flex justify-between">
          <span>凭据黑名单</span>
          <span>已启用</span>
        </div>
        <div className="text-muted flex justify-between">
          <span>已保底（源删）</span>
          <span className="font-mono">{formatCount(stats?.tombstone_count ?? 0)}</span>
        </div>
      </div>
    </>
  );
}
