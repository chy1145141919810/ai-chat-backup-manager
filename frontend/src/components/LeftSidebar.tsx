import { Fragment, type ReactNode } from 'react';
import type { ProviderId, Stats } from '../api/types';
import type { Filters, View } from '../lib/filters';
import { CATEGORIES, categoryName, formatCount, PROVIDERS, workspaceLabels } from '../lib/format';
import { useMessages } from '../lib/i18n';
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
  const t = useMessages();
  return (
    <aside
      aria-label={t.sidebar.title}
      className="border-border bg-sidebar hidden w-57 shrink-0 flex-col justify-between gap-4 overflow-y-auto border-r p-3 md:flex"
    >
      <SidebarContent {...props} />
    </aside>
  );
}

/** The same filters for screens that are too narrow for the sidebar. */
export function FilterDrawer({ onClose, ...props }: Props & { onClose: () => void }) {
  const t = useMessages();
  return (
    <Modal title={t.sidebar.title} drawer onClose={onClose}>
      <div className="space-y-4 p-3">
        <SidebarContent {...props} />
        <button type="button" className="btn btn-primary w-full" onClick={onClose}>
          {t.sidebar.showResults}
        </button>
      </div>
    </Modal>
  );
}

function SidebarContent({ stats, filters, onChange }: Props) {
  const { sidebar } = useMessages();
  // The platforms are counted within the other filters, workspaces and tags within the source.
  const views: [View, string, number | undefined][] = [
    ['all', sidebar.all, stats?.view_counts.all],
    ['starred', sidebar.starred, stats?.view_counts.starred],
    ['missing', sidebar.missing, stats?.view_counts.source_missing],
  ];
  const providers = [
    ...PLATFORMS,
    ...(stats?.provider_counts.map((c) => c.provider).filter((p) => !PLATFORMS.includes(p)) ?? []),
  ];
  const workspaces = stats?.top_workspaces ?? [];
  const labels = workspaceLabels(workspaces.map(({ workspace }) => workspace));

  return (
    <>
      <div className="space-y-4.5">
        <Group title={sidebar.views}>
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
        <Group title={sidebar.platforms}>
          <Item
            active={!filters.provider}
            count={stats?.provider_counts.reduce((sum, { total }) => sum + total, 0)}
            onClick={() => onChange({ provider: undefined, category: undefined })}
          >
            {sidebar.allPlatforms}
          </Item>
          {providers.map((provider) => (
            <Fragment key={provider}>
              <Item
                active={filters.provider === provider}
                count={
                  stats && (stats.provider_counts.find((c) => c.provider === provider)?.total ?? 0)
                }
                onClick={() => onChange({ provider, category: undefined })}
              >
                <ProviderDot provider={provider} />
                {PROVIDERS[provider].short}
              </Item>
              {filters.provider === provider && (
                <div
                  role="group"
                  aria-label={sidebar.categoriesOf(PROVIDERS[provider].short)}
                  className="border-border my-0.5 ml-3.5 border-l pl-1.5"
                >
                  {CATEGORIES.map((category) => (
                    <Item
                      key={category}
                      active={filters.category === category}
                      count={
                        stats &&
                        (stats.category_counts.find((c) => c.category === category)?.total ?? 0)
                      }
                      onClick={() =>
                        onChange({ category: filters.category === category ? undefined : category })
                      }
                    >
                      {categoryName(provider, category)}
                    </Item>
                  ))}
                </div>
              )}
            </Fragment>
          ))}
        </Group>
        <Group title={sidebar.workspaces}>
          <Item
            active={!filters.workspace}
            onClick={() => onChange({ workspace: undefined })}
          >
            {sidebar.allWorkspaces}
          </Item>
          {workspaces.map((workspace) => (
            <Item
              key={workspace.workspace}
              active={filters.workspace === workspace.workspace}
              count={workspace.total}
              title={workspace.workspace}
              onClick={() =>
                onChange({
                  workspace:
                    filters.workspace === workspace.workspace ? undefined : workspace.workspace,
                })
              }
            >
              <span className="truncate"># {labels.get(workspace.workspace)}</span>
            </Item>
          ))}
        </Group>
        <Group title={sidebar.tags}>
          {stats?.tags.length === 0 && (
            <p className="text-muted px-2.5 text-xs">
              {filters.provider || filters.view !== 'all' || filters.onlyMissing
                ? sidebar.noTagsHere
                : sidebar.noTags}
            </p>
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
          <strong>{sidebar.vaultStatus}</strong>
          <span className="text-success">{sidebar.appendOnly}</span>
        </div>
        <div className="text-muted flex justify-between">
          <span>{sidebar.blocklist}</span>
          <span>{sidebar.enabled}</span>
        </div>
        <div className="text-muted flex justify-between">
          <span>{sidebar.keptCount}</span>
          <span className="font-mono">{formatCount(stats?.tombstone_count ?? 0)}</span>
        </div>
      </div>
    </>
  );
}
