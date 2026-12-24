import { useEffect, useRef, useState, type DragEvent } from 'react';
import { importWebExport } from '../api/client';
import type { ImportProvider, ImportResponse } from '../api/types';
import { formatCount, formatSize, PROVIDERS } from '../lib/format';
import { errorMessage, InterfaceError, useMessages } from '../lib/i18n';
import { Modal, ProviderDot } from './common';

/** The limit of POST /import/web. Checking here avoids uploading for nothing. */
const MAX_BYTES = 512 * 1024 * 1024;

const PLATFORMS: [ImportProvider, string][] = [
  ['chatgpt', 'ChatGPT'],
  ['claude', 'Claude'],
  ['gemini', 'Gemini (Google Takeout)'],
];

type State =
  | { step: 'choose'; error?: unknown }
  | { step: 'importing' }
  | { step: 'done'; result: ImportResponse };

function Guide() {
  const { import: t } = useMessages();
  return (
    <details className="fold">
      <summary className="text-muted px-2.5 py-1.5 font-medium">
        {t.guide}
      </summary>
      <dl className="border-border space-y-2.5 border-t p-3 leading-relaxed">
        <div>
          <dt className="font-medium">ChatGPT</dt>
          <dd className="text-muted">
            {t.chatgptGuide}
          </dd>
        </div>
        <div>
          <dt className="font-medium">Claude</dt>
          <dd className="text-muted">
            {t.claudeGuide}
          </dd>
        </div>
        <div>
          <dt className="font-medium">Gemini</dt>
          <dd className="text-muted">
            {t.geminiGuide}
          </dd>
        </div>
      </dl>
    </details>
  );
}

function Result({ result }: { result: ImportResponse }) {
  const { import: t } = useMessages();
  const counts = [
    [t.created, result.created],
    [t.updated, result.updated],
    [t.unchanged, result.unchanged],
  ] as const;
  return (
    <div role="status" className="space-y-3">
      <p className="flex items-center gap-2 font-medium">
        <ProviderDot provider={result.provider} />
        {t.found(PROVIDERS[result.provider].webLabel, result.seen)}
      </p>
      <dl className="grid grid-cols-3 gap-2 text-center">
        {counts.map(([label, count]) => (
          <div key={label} className="border-border bg-background rounded-md border p-2">
            <dd className="text-base font-semibold">{formatCount(count)}</dd>
            <dt className="text-muted text-xs">{label}</dt>
          </div>
        ))}
      </dl>
      {result.warnings > 0 && (
        <div className="text-xs">
          <p className="text-warning-text font-medium">{t.warnings(result.warnings)}</p>
          <p className="text-muted max-h-32 overflow-y-auto wrap-anywhere whitespace-pre-wrap">
            {result.detail}
          </p>
        </div>
      )}
    </div>
  );
}

export function WebImportModal({
  onClose,
  onImported,
}: {
  onClose: () => void;
  onImported: () => void;
}) {
  const { import: t, close } = useMessages();
  const [file, setFile] = useState<File>();
  const [provider, setProvider] = useState<ImportProvider>('auto');
  const [state, setState] = useState<State>({ step: 'choose' });
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const importing = state.step === 'importing';

  // A file dropped next to the dialog would otherwise replace the page.
  useEffect(() => {
    const ignore = (event: Event) => event.preventDefault();
    window.addEventListener('dragover', ignore);
    window.addEventListener('drop', ignore);
    return () => {
      window.removeEventListener('dragover', ignore);
      window.removeEventListener('drop', ignore);
    };
  }, []);

  const choose = (chosen: File | undefined) => {
    if (!chosen) return;
    const error = !/\.(zip|json|html?)$/i.test(chosen.name)
      ? new InterfaceError((all) => all.import.wrongType)
      : chosen.size > MAX_BYTES
        ? new InterfaceError((all) => all.import.tooLarge)
        : undefined;
    setFile(error ? undefined : chosen);
    setState({ step: 'choose', error });
  };
  const drop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    if (!importing) choose(event.dataTransfer.files[0]);
  };
  const start = async () => {
    if (!file) return;
    setState({ step: 'importing' });
    try {
      const result = await importWebExport(file, provider);
      setState({ step: 'done', result });
      onImported();
    } catch (error) {
      setState({ step: 'choose', error });
    }
  };

  return (
    <Modal
      title={t.title}
      subtitle={t.subtitle}
      onClose={onClose}
    >
      <div
        className="space-y-3 p-4"
        onDrop={drop}
      >
        {state.step === 'done' ? (
          <Result result={state.result} />
        ) : (
          <>
            <button
              type="button"
              disabled={importing}
              onClick={() => input.current?.click()}
              onDragEnter={() => setDragging(true)}
              onDragLeave={() => setDragging(false)}
              className={`flex w-full flex-col items-center gap-1 rounded-lg border-2 border-dashed px-4 py-8 text-center ${
                dragging ? 'border-link bg-accent' : 'border-border bg-background'
              }`}
            >
              <span className="font-medium wrap-anywhere">
                {file ? file.name : t.drop}
              </span>
              <span className="text-muted text-xs">
                {file ? formatSize(file.size) : t.fileTypes}
              </span>
            </button>
            <input
              ref={input}
              type="file"
              hidden
              accept=".zip,.json,.html,.htm"
              aria-label={t.file}
              onChange={(event) => {
                choose(event.target.files?.[0]);
                event.target.value = '';
              }}
            />
            <label className="flex items-center gap-2 text-xs">
              {t.platform}
              <select
                className="field w-auto"
                value={provider}
                disabled={importing}
                onChange={(event) => setProvider(event.target.value as ImportProvider)}
              >
                <option value="auto">{t.auto}</option>
                {PLATFORMS.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <Guide />
          </>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p role="alert" className="text-error min-w-0 flex-1 text-xs wrap-anywhere">
            {state.step === 'choose' && state.error !== undefined && errorMessage(state.error)}
          </p>
          <div className="flex gap-2">
            <button type="button" className="btn" onClick={onClose}>
              {state.step === 'done' ? t.done : close}
            </button>
            {state.step === 'done' ? (
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setFile(undefined);
                  setState({ step: 'choose' });
                }}
              >
                {t.again}
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-primary"
                disabled={!file || importing}
                onClick={() => void start()}
              >
                {importing ? t.importing : t.start}
              </button>
            )}
          </div>
        </div>
      </div>
    </Modal>
  );
}
