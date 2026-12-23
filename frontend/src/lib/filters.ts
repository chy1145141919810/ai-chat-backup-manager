import type { ConversationFilters, ProviderId } from '../api/types';

export type View = 'all' | 'starred' | 'missing';

export interface Filters {
  view: View;
  provider?: ProviderId;
  workspace?: string;
  tag?: string;
  onlyMissing: boolean;
  showEmpty: boolean;
}

export const INITIAL_FILTERS: Filters = { view: 'all', onlyMissing: false, showEmpty: false };

export const toQuery = (filters: Filters): ConversationFilters => ({
  provider: filters.provider,
  workspace: filters.workspace,
  tag: filters.tag,
  starred: filters.view === 'starred' || undefined,
  source_missing: filters.view === 'missing' || filters.onlyMissing || undefined,
});
