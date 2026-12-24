import { useCallback, useRef, useState } from 'react';
import { createContext } from '../api/client';
import { useAsync, useCopy } from '../lib/hooks';
import { useMessages } from '../lib/i18n';
import { Modal } from './common';

export function ContinueContextModal({ id, onClose }: { id: number; onClose: () => void }) {
  const { context, ...t } = useMessages();
  const [sanitize, setSanitize] = useState(true);
  const [includeTools, setIncludeTools] = useState(false);
  const [lastN, setLastN] = useState('');
  const [copyFailed, setCopyFailed] = useState(false);
  const preview = useRef<HTMLTextAreaElement>(null);
  const { copied, copy } = useCopy();

  const load = useCallback(
    (signal: AbortSignal) =>
      createContext(
        id,
        { sanitize, include_tools: includeTools, last_n: lastN ? Number(lastN) : undefined },
        signal,
      ),
    [id, sanitize, includeTools, lastN],
  );
  const { data, error, loading } = useAsync(load);

  const copyPreview = async () => {
    const done = await copy(data?.markdown ?? '');
    setCopyFailed(!done);
    if (!done) preview.current?.select();
  };

  return (
    <Modal
      title={context.title}
      subtitle={context.subtitle}
      onClose={onClose}
    >
      <div className="space-y-3 p-4">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
          <label className="flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={sanitize}
              onChange={(event) => setSanitize(event.target.checked)}
            />
            {context.sanitize}
          </label>
          <label className="flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={includeTools}
              onChange={(event) => setIncludeTools(event.target.checked)}
            />
            {context.includeTools}
          </label>
          <label className="flex items-center gap-1.5">
            {context.range}
            <select
              className="field w-auto"
              value={lastN}
              onChange={(event) => setLastN(event.target.value)}
            >
              <option value="">{context.all}</option>
              <option value="10">{context.last(10)}</option>
              <option value="20">{context.last(20)}</option>
            </select>
          </label>
        </div>
        <textarea
          ref={preview}
          readOnly
          rows={14}
          aria-label={context.preview}
          aria-busy={loading}
          className={`field font-mono ${loading ? 'opacity-60' : ''}`}
          value={error ? '' : (data?.markdown ?? '')}
        />
        {!sanitize && (
          <p className="text-warning-text text-xs">{context.notSanitized}</p>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p role="status" className="text-muted text-xs">
            {error ? (
              <span className="text-error">{error}</span>
            ) : copyFailed ? (
              <span className="text-error">{context.copyRefused}</span>
            ) : copied ? (
              <span className="text-success">{context.copied}</span>
            ) : loading ? (
              context.creating
            ) : (
              data && context.size(data.message_count, data.markdown.length)
            )}
          </p>
          <div className="flex gap-2">
            <button type="button" className="btn" onClick={onClose}>
              {t.close}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={loading || Boolean(error)}
              onClick={() => void copyPreview()}
            >
              {context.copy}
            </button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
