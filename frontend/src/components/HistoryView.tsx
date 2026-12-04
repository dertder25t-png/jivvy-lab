import { GitCommit as GitIcon, RotateCcw } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from '../api';
import type { GitCommit } from '../types';

export function HistoryView() {
  const [commits, setCommits] = useState<GitCommit[]>([]);
  const [diffView, setDiffView] = useState<{ hash: string; diff: string } | null>(null);
  const [msg, setMsg] = useState('');

  async function load() {
    const data = await api<GitCommit[]>('/api/git/history');
    setCommits(data);
  }

  useEffect(() => {
    load();
  }, []);

  async function viewDiff(hash: string) {
    const res = await api<{ diff: string }>(`/api/git/diff/${hash}`);
    setDiffView({ hash, diff: res.diff });
  }

  async function annotate(hash: string) {
    const reason = window.prompt('Reason / performance impact for this commit:');
    if (!reason) return;
    await api('/api/git/annotate', {
      method: 'POST',
      body: JSON.stringify({ commit_hash: hash, reason }),
    });
    await load();
  }

  async function rollback(hash: string) {
    if (!window.confirm(`Create a git revert commit for ${hash}?`)) return;
    const res = await api<{ ok: boolean; output: string }>(`/api/git/rollback/${hash}`, { method: 'POST' });
    setMsg(res.output || (res.ok ? 'Reverted' : 'Failed'));
    await load();
  }

  return (
    <div className="space-y-4">
      {msg && <div className="rounded border border-zinc-800 bg-zinc-900 p-2.5 text-xs font-mono text-zinc-300">{msg}</div>}

      <div className="space-y-2">
        {commits.length === 0 ? (
          <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 text-xs text-zinc-500">
            No git commits yet. Commit changes to track development history and enable safe rollback.
          </div>
        ) : (
          commits.map((c) => (
            <div key={c.full_hash} className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <GitIcon className="h-3.5 w-3.5 text-emerald-400" />
                  <span className="font-mono text-emerald-400">{c.hash}</span>
                  <span className="font-medium text-zinc-100">{c.subject}</span>
                </div>
                <div className="flex gap-1.5">
                  <button
                    onClick={() => viewDiff(c.hash)}
                    className="rounded border border-zinc-800 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-300 hover:border-zinc-700"
                  >
                    Diff
                  </button>
                  <button
                    onClick={() => annotate(c.hash)}
                    className="rounded border border-zinc-800 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-300 hover:border-zinc-700"
                  >
                    Annotate
                  </button>
                  <button
                    onClick={() => rollback(c.hash)}
                    className="flex items-center gap-1 rounded border border-rose-500/30 bg-rose-500/10 px-2 py-1 text-[11px] text-rose-300"
                  >
                    <RotateCcw className="h-3 w-3" /> Rollback
                  </button>
                </div>
              </div>
              <div className="mt-1 text-[11px] text-zinc-500">{c.author} • {c.date}</div>
              {c.reason && <div className="mt-1.5 text-zinc-300">Note: {c.reason}</div>}
            </div>
          ))
        )}
      </div>

      {diffView && (
        <div className="rounded-lg border border-zinc-700 bg-zinc-950 p-4">
          <div className="flex justify-between pb-2 text-xs">
            <span className="font-mono text-zinc-300">Diff {diffView.hash}</span>
            <button onClick={() => setDiffView(null)} className="text-zinc-400 hover:text-white">Close</button>
          </div>
          <pre className="max-h-72 overflow-auto text-[11px] font-mono text-zinc-300 whitespace-pre-wrap">
            {diffView.diff}
          </pre>
        </div>
      )}
    </div>
  );
}
