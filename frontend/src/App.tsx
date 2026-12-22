import { useEffect, useState } from 'react';
import { getHealth } from './api/client';
import type { Health } from './api/types';

type State =
  | { phase: 'loading' }
  | { phase: 'ready'; health: Health }
  | { phase: 'error'; message: string };

function Status({ state }: { state: State }) {
  if (state.phase === 'loading') {
    return <p className="text-slate-500">正在连接后端…</p>;
  }
  if (state.phase === 'error') {
    return (
      <div className="space-y-1">
        <p className="font-medium text-red-700">无法连接后端（{state.message}）</p>
        <p className="text-sm text-slate-600">
          请先在 backend 目录运行 <code>aicbm serve</code>。
        </p>
      </div>
    );
  }
  return (
    <div className="space-y-1">
      <p className="font-medium text-emerald-700">后端已连接</p>
      <p className="text-sm text-slate-600">
        版本 {state.health.version}，数据库结构 v{state.health.schema_version}
      </p>
    </div>
  );
}

export default function App() {
  const [state, setState] = useState<State>({ phase: 'loading' });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    getHealth(controller.signal)
      .then((health) => setState({ phase: 'ready', health }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({ phase: 'error', message: error instanceof Error ? error.message : '未知错误' });
        }
      });
    return () => controller.abort();
  }, [attempt]);

  const retry = () => {
    setState({ phase: 'loading' });
    setAttempt((value) => value + 1);
  };

  return (
    <main className="mx-auto flex min-h-screen max-w-xl flex-col justify-center gap-6 p-6">
      <h1 className="text-2xl font-semibold text-slate-900">AI Chat Backup Manager</h1>
      <section aria-live="polite" className="rounded-lg border border-slate-200 bg-white p-5">
        <Status state={state} />
      </section>
      <button
        type="button"
        onClick={retry}
        disabled={state.phase === 'loading'}
        className="self-start rounded-md border border-slate-300 bg-white px-4 py-2 text-sm text-slate-800 hover:bg-slate-100 disabled:opacity-50"
      >
        重新检查
      </button>
    </main>
  );
}
