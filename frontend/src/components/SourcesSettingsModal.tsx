import { useState, type FormEvent } from 'react';
import { getSources, putSources } from '../api/client';
import type { ProviderId, SourcesResponse, SourceStatus } from '../api/types';
import { PROVIDERS } from '../lib/format';
import { errorMessage, useAsync } from '../lib/hooks';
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
        {!draft.enabled && <span className="text-muted text-xs font-normal">已停用</span>}
      </label>
      <div className="space-y-1 text-xs">
        <p className="text-muted">自动探测{draft.paths.length > 0 && '（已被下方的自定义路径替代）'}</p>
        {source.detected.length === 0 && <p>无</p>}
        {source.detected.map((found) => (
          <p key={found.path} className="flex flex-wrap items-center gap-x-2 wrap-anywhere">
            <code className="font-mono">{found.path}</code>
            <span className={found.exists ? 'text-success' : 'text-muted'}>
              {found.exists ? '✓ 存在' : '不存在'}
            </span>
            {found.origin !== 'default' && (
              <span className="text-muted">{found.origin.replace('env:', '来自环境变量 ')}</span>
            )}
          </p>
        ))}
      </div>
      <div className="space-y-1.5 text-xs">
        <p className="text-muted">自定义路径（填写后替代自动探测）</p>
        {draft.paths.map((path, index) => (
          <div key={index} className="flex gap-2">
            <input
              className="field font-mono"
              aria-label={`${label} 自定义路径 ${index + 1}`}
              placeholder="绝对路径，或以 ~ 开头"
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
              移除
            </button>
          </div>
        ))}
        <button
          type="button"
          className="btn"
          onClick={() => onChange({ ...draft, paths: [...draft.paths, ''] })}
        >
          ＋ 添加路径
        </button>
      </div>
    </fieldset>
  );
}

function SourcesForm({ initial, onClose }: { initial: SourcesResponse; onClose: () => void }) {
  const [current, setCurrent] = useState(initial);
  const [draft, setDraft] = useState(() => toDraft(initial.sources));
  const [status, setStatus] = useState<{ ok: boolean; text: string }>();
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
      setStatus({ ok: true, text: '✓ 已保存，下次同步时生效' });
    } catch (error) {
      setStatus({ ok: false, text: errorMessage(error) });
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
        配置文件：<code className="font-mono">{current.config_file}</code>
      </p>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p role="status" className={`text-xs ${status?.ok ? 'text-success' : 'text-error'}`}>
          {status?.text}
        </p>
        <div className="flex gap-2">
          <button type="button" className="btn" onClick={onClose}>
            关闭
          </button>
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? '正在保存…' : '保存'}
          </button>
        </div>
      </div>
    </form>
  );
}

export function SourcesSettingsModal({ onClose }: { onClose: () => void }) {
  const { data, error } = useAsync(getSources);
  return (
    <Modal title="源目录设置" subtitle="同步只读取这些目录，不会修改其中的文件" onClose={onClose}>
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
