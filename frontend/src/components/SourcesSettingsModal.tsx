import { useState, type FormEvent } from 'react';
import { getSources, putSources } from '../api/client';
import type { ProviderId, SourcesResponse, SourceStatus } from '../api/types';
import { PROVIDERS } from '../lib/format';
import { useAsync } from '../lib/hooks';
import { errorMessage, useMessages } from '../lib/i18n';
import { Modal, ProviderDot, Skeleton } from './common';

type Draft = Record<string, { enabled: boolean; paths: string[] }>;

const toDraft = (sources: SourceStatus[]): Draft =>
  Object.fromEntries(sources.map(({ provider, enabled, paths }) => [provider, { enabled, paths }]));

function SourceCard({
  source,
  draft,
  onChange,
}: {
  source: SourceStatus;
  draft: Draft[string];
  onChange: (draft: Draft[string]) => void;
}) {
  const { sources: t } = useMessages();
  const { label } = PROVIDERS[source.provider];
  return (
    <fieldset className="border-border space-y-2.5 rounded-lg border p-3">
      <legend className="sr-only">{label}</legend>
      <label className="flex items-center gap-2 font-medium">
        <input
          type="checkbox"
          checked={draft.enabled}
          onChange={(event) => onChange({ ...draft, enabled: event.target.checked })}
        />
        <ProviderDot provider={source.provider} />
        {label}
        {!draft.enabled && <span className="text-muted text-xs font-normal">{t.disabled}</span>}
      </label>
      <div className="space-y-1 text-xs">
        <p className="text-muted">{t.detected}
          {draft.paths.length > 0 && t.replaced}</p>
        {source.detected.length === 0 && <p>{t.none}</p>}
        {source.detected.map((found) => (
          <p key={found.path} className="flex flex-wrap items-center gap-x-2 wrap-anywhere">
            <code className="font-mono">{found.path}</code>
            <span className={found.exists ? 'text-success' : 'text-muted'}>
              {found.exists ? t.exists : t.notFound}
            </span>
            {found.origin !== 'default' && (
              <span className="text-muted">{found.origin.startsWith('env:')
                  ? t.fromVariable(found.origin.slice(4))
                  : found.origin}</span>
            )}
          </p>
        ))}
      </div>
      <div className="space-y-1.5 text-xs">
        <p className="text-muted">{t.custom}</p>
        {draft.paths.map((path, index) => (
          <div key={index} className="flex gap-2">
            <input
              className="field font-mono"
              aria-label={t.customPath(label, index + 1)}
              placeholder={t.placeholder}
              value={path}
              onChange={(event) =>
                onChange({
                  ...draft,
                  paths: draft.paths.map((old, i) => (i === index ? event.target.value : old)),
                })
              }
            />
            <button
              type="button"
              className="btn"
              onClick={() =>
                onChange({ ...draft, paths: draft.paths.filter((_, i) => i !== index) })
              }
            >
              {t.remove}
            </button>
          </div>
        ))}
        <button
          type="button"
          className="btn"
          onClick={() => onChange({ ...draft, paths: [...draft.paths, ''] })}
        >
          {t.add}
        </button>
      </div>
    </fieldset>
  );
}

function SourcesForm({ initial, onClose }: { initial: SourcesResponse; onClose: () => void }) {
  const t = useMessages();
  const [current, setCurrent] = useState(initial);
  const [draft, setDraft] = useState(() => toDraft(initial.sources));
  const [status, setStatus] = useState<{ ok: true } | { ok: false; error: unknown }>();
  const [saving, setSaving] = useState(false);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    try {
      const sources = Object.fromEntries(
        Object.entries(draft).map(([provider, { enabled, paths }]) => [
          provider,
          { enabled, paths: paths.map((path) => path.trim()).filter(Boolean) },
        ]),
      ) as Partial<Record<ProviderId, Draft[string]>>;
      const saved = await putSources({ sources });
      setCurrent(saved);
      setDraft(toDraft(saved.sources));
      setStatus({ ok: true });
    } catch (error) {
      setStatus({ ok: false, error });
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={(event) => void save(event)} className="space-y-3 p-4">
      {current.sources.map((source) => (
        <SourceCard
          key={source.provider}
          source={source}
          draft={draft[source.provider] ?? { enabled: source.enabled, paths: source.paths }}
          onChange={(change) => {
            setDraft({ ...draft, [source.provider]: change });
            setStatus(undefined);
          }}
        />
      ))}
      <p className="text-muted text-xs wrap-anywhere">
        {t.sources.configFile}
        <code className="font-mono">{current.config_file}</code>
      </p>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p role="status" className={`text-xs ${status?.ok ? 'text-success' : 'text-error'}`}>
          {status && (status.ok ? t.sources.saved : errorMessage(status.error))}
        </p>
        <div className="flex gap-2">
          <button type="button" className="btn" onClick={onClose}>
            {t.close}
          </button>
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? t.sources.saving : t.sources.save}
          </button>
        </div>
      </div>
    </form>
  );
}

export function SourcesSettingsModal({ onClose }: { onClose: () => void }) {
  const { sources } = useMessages();
  const { data, error } = useAsync(getSources);
  return (
    <Modal title={sources.title} subtitle={sources.subtitle} onClose={onClose}>
      {data ? (
        <SourcesForm initial={data} onClose={onClose} />
      ) : error ? (
        <p className="text-error p-4 text-xs">{error}</p>
      ) : (
        <Skeleton rows={3} />
      )}
    </Modal>
  );
}
