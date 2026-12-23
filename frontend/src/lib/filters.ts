import type { Category, ConversationFilters, ProviderId } from '../api/types';

export type View = 'all' | 'starred' | 'missing';

export interface Filters {
  view: View;
  provider?: ProviderId;
  /** Only together with a provider. */
  category?: Category;
  workspace?: string;
  tag?: string;
  onlyMissing: boolean;
  /** Also list empty conversations and those an application started by itself. */
  showHidden: boolean;
}

export const INITIAL_FILTERS: Filters = { view: 'all', onlyMissing: false, showHidden: false };

/** How many filters are narrowing the list, not counting the checkboxes above it. */
export const activeFilters = (filters: Filters) =>
  [
    filters.view !== 'all',
    filters.provider,
    filters.category,
    filters.workspace,
    filters.tag,
  ].filter(Boolean).length;

export const toQuery = (filters: Filters): ConversationFilters => ({
  provider: filters.provider,
  category: filters.category,
  workspace: filters.workspace,
  tag: filters.tag,
  starred: filters.view === 'starred' || undefined,
  source_missing: filters.view === 'missing' || filters.onlyMissing || undefined,
  hide_empty: !filters.showHidden,
  hide_internal: !filters.showHidden,
});
