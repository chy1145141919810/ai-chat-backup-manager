import { useEffect, useRef, useState, type DragEvent } from 'react';
import { importWebExport } from '../api/client';
import type { ImportProvider, ImportResponse } from '../api/types';
import { formatCount, formatSize, PROVIDERS } from '../lib/format';
import { errorMessage } from '../lib/hooks';
import { Modal, ProviderDot } from './common';

/** The limit of POST /import/web. Checking here avoids uploading for nothing. */
const MAX_BYTES = 512 * 1024 * 1024;

const CHOICES: [ImportProvider, string][] = [
  ['auto', '自动识别'],
  ['chatgpt', 'ChatGPT'],
  ['claude', 'Claude'],
  ['gemini', 'Gemini (Google Takeout)'],
];

type State =
  | { step: 'choose'; error?: string }
  | { step: 'importing' }
  | { step: 'done'; result: ImportResponse };

function Guide() {
  return (
    <details className="fold">
      <summary className="text-muted px-2.5 py-1.5 font-medium">
        如何从 ChatGPT / Claude / Gemini 导出数据
      </summary>
      <dl className="border-border space-y-2.5 border-t p-3 leading-relaxed">
        <div>
          <dt className="font-medium">ChatGPT</dt>
          <dd className="text-muted">
            设置 → 数据管理 → 导出数据。收到邮件后下载 .zip，直接拖到这里，不需要解压。
          </dd>
        </div>
        <div>
          <dt className="font-medium">Claude</dt>
          <dd className="text-muted">
            设置 → 隐私 → 导出数据。如果先下载到 manifest-*.json 清单，请打开其中的链接，再分别导入
            conversations-*.zip（常规聊天）和 claude_code_cloud-*.zip（项目协调者与讨论串）。
          </dd>
        </div>
        <div>
          <dt className="font-medium">Gemini</dt>
          <dd className="text-muted">
            打开 takeout.google.com，取消全选，只勾选“我的活动”，在其中只选 Gemini
            应用；格式建议选 JSON，文件类型选 .zip。
          </dd>
        </div>
      </dl>
    </details>
  );
}

function Result({ result }: { result: ImportResponse }) {
  const counts = [
    ['新增', result.created],
    ['更新', result.updated],
    ['重复，已跳过', result.unchanged],
  ] as const;
  return (
    <div role="status" className="space-y-3">
      <p className="flex items-center gap-2 font-medium">
        <ProviderDot provider={result.provider} />
        {PROVIDERS[result.provider].webLabel}：共 {formatCount(result.seen)} 条对话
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
          <p className="text-warning-text font-medium">{formatCount(result.warnings)} 条告警</p>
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
      ? '只支持 .zip、.json 和 .html 文件'
      : chosen.size > MAX_BYTES
        ? '文件超过 512 MB，请改用命令行 ai-chat-backup import 导入'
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
      setState({ step: 'choose', error: errorMessage(error) });
    }
  };

  return (
    <Modal
      title="导入网页导出"
      subtitle="导入 ChatGPT、Claude、Gemini 网页端的官方导出包，重复导入不会产生重复对话"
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
                {file ? file.name : '把导出文件拖到这里，或点击选择'}
              </span>
              <span className="text-muted text-xs">
                {file ? formatSize(file.size) : '.zip、.json 或 .html，最大 512 MB'}
              </span>
            </button>
            <input
              ref={input}
              type="file"
              hidden
              accept=".zip,.json,.html,.htm"
              aria-label="导出文件"
              onChange={(event) => {
                choose(event.target.files?.[0]);
                event.target.value = '';
              }}
            />
            <label className="flex items-center gap-2 text-xs">
              平台
              <select
                className="field w-auto"
                value={provider}
                disabled={importing}
                onChange={(event) => setProvider(event.target.value as ImportProvider)}
              >
                {CHOICES.map(([value, label]) => (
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
            {state.step === 'choose' && state.error}
          </p>
          <div className="flex gap-2">
            <button type="button" className="btn" onClick={onClose}>
              {state.step === 'done' ? '完成' : '关闭'}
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
                继续导入
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-primary"
                disabled={!file || importing}
                onClick={() => void start()}
              >
                {importing ? '正在导入…' : '开始导入'}
              </button>
            )}
          </div>
        </div>
      </div>
    </Modal>
  );
}
