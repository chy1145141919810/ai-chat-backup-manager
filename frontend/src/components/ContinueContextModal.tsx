import { useCallback, useRef, useState } from 'react';
import { createContext } from '../api/client';
import { formatCount } from '../lib/format';
import { useAsync, useCopy } from '../lib/hooks';
import { Modal } from './common';

export function ContinueContextModal({ id, onClose }: { id: number; onClose: () => void }) {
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
      title="一键跨平台续聊打包器"
      subtitle="生成上下文 Markdown，粘贴到任意 AI 工具继续对话"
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
            自动脱敏（隐藏路径与密钥）
          </label>
          <label className="flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={includeTools}
              onChange={(event) => setIncludeTools(event.target.checked)}
            />
            包含工具调用
          </label>
          <label className="flex items-center gap-1.5">
            消息范围
            <select
              className="field w-auto"
              value={lastN}
              onChange={(event) => setLastN(event.target.value)}
            >
              <option value="">全部</option>
              <option value="10">最近 10 条</option>
              <option value="20">最近 20 条</option>
            </select>
          </label>
        </div>
        <textarea
          ref={preview}
          readOnly
          rows={14}
          aria-label="续聊内容预览"
          aria-busy={loading}
          className={`field font-mono ${loading ? 'opacity-60' : ''}`}
          value={error ? '' : (data?.markdown ?? '')}
        />
        {!sanitize && (
          <p className="text-warning-text text-xs">未脱敏：内容可能包含本机路径和密钥。</p>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p role="status" className="text-muted text-xs">
            {error ? (
              <span className="text-error">{error}</span>
            ) : copyFailed ? (
              <span className="text-error">浏览器不允许自动复制，已选中内容，请按 Ctrl+C</span>
            ) : copied ? (
              <span className="text-success">✓ 已复制到剪贴板</span>
            ) : loading ? (
              '正在生成…'
            ) : (
              data &&
              `${formatCount(data.message_count)} 条消息 · ${formatCount(data.markdown.length)} 字符`
            )}
          </p>
          <div className="flex gap-2">
            <button type="button" className="btn" onClick={onClose}>
              关闭
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={loading || Boolean(error)}
              onClick={() => void copyPreview()}
            >
              复制到剪贴板
            </button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
