import { Bot, Check, Terminal, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from '../api';
import type { AgentConfig, AgentRun, CliToolStatus } from '../types';

export function AgentsView() {
  const [configs, setConfigs] = useState<AgentConfig[]>([]);
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [tools, setTools] = useState<Record<string, CliToolStatus>>({});
  const [testAgent, setTestAgent] = useState('gemini');
  const [testPrompt, setTestPrompt] = useState('Reply with OK and your model role in one sentence.');
  const [testOut, setTestOut] = useState('');
  const [busy, setBusy] = useState(false);

  async function load() {
    const data = await api<{
      configs: AgentConfig[];
      runs: AgentRun[];
      cli_tools: Record<string, CliToolStatus>;
    }>('/api/agents');
    setConfigs(data.configs);
    setRuns(data.runs);
    setTools(data.cli_tools);
  }

  useEffect(() => {
    load();
  }, []);

  async function toggleAgent(cfg: AgentConfig) {
    await api(`/api/agents/${cfg.agent}`, {
      method: 'PATCH',
      body: JSON.stringify({ enabled: cfg.enabled === 0 }),
    });
    await load();
  }

  async function updateBudget(cfg: AgentConfig) {
    const val = window.prompt(`Daily token budget for ${cfg.agent}:`, String(cfg.token_budget_daily));
    if (!val) return;
    await api(`/api/agents/${cfg.agent}`, {
      method: 'PATCH',
      body: JSON.stringify({ token_budget_daily: Number(val) }),
    });
    await load();
  }

  async function runTest(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setTestOut('');
    try {
      const res = await api<{ status: string; output: string; duration_ms: number }>('/api/agents/invoke', {
        method: 'POST',
        body: JSON.stringify({
          agent: testAgent,
          role: 'CLI Connectivity Check',
          prompt: testPrompt,
          include_context: false,
        }),
      });
      setTestOut(`[${res.status} in ${res.duration_ms}ms]\n${res.output}`);
      await load();
    } catch (err) {
      setTestOut(String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
        <h3 className="flex items-center gap-2 text-sm font-medium text-zinc-200 mb-3">
          <Terminal className="h-4 w-4 text-emerald-400" /> Connected CLI Tools
        </h3>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
          {Object.values(tools).map((t) => (
            <div key={t.name} className="rounded border border-zinc-800 bg-zinc-950/70 p-2.5 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-mono font-medium text-zinc-200">{t.name}</span>
                {t.installed ? (
                  <Check className="h-3.5 w-3.5 text-emerald-400" />
                ) : (
                  <X className="h-3.5 w-3.5 text-zinc-600" />
                )}
              </div>
              <div className="mt-1 truncate font-mono text-[10px] text-zinc-500">
                {t.installed ? t.path : 'not found'}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="grid gap-3 md:grid-cols-3">
        {configs.map((c) => {
          const pct = c.token_budget_daily > 0 ? Math.min(100, Math.round((c.tokens_used_today / c.token_budget_daily) * 100)) : 0;
          return (
            <div key={c.agent} className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-2.5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Bot className="h-4 w-4 text-emerald-400" />
                  <span className="text-sm font-medium uppercase">{c.agent}</span>
                </div>
                <button
                  onClick={() => toggleAgent(c)}
                  className={`rounded px-2 py-0.5 text-[11px] ${
                    c.enabled ? 'bg-emerald-500/15 text-emerald-400' : 'bg-zinc-800 text-zinc-400'
                  }`}
                >
                  {c.enabled ? 'Enabled' : 'Paused'}
                </button>
              </div>
              <div className="text-xs text-zinc-400 space-y-1">
                <div className="flex justify-between">
                  <span>Permission</span>
                  <span className="font-mono text-zinc-200">{c.permission_mode}</span>
                </div>
                <div className="flex justify-between">
                  <span>Daily Tokens</span>
                  <button onClick={() => updateBudget(c)} className="font-mono text-zinc-200 underline decoration-zinc-700">
                    {c.tokens_used_today.toLocaleString()} / {c.token_budget_daily.toLocaleString()}
                  </button>
                </div>
              </div>
              <div className="h-1.5 w-full rounded bg-zinc-800 overflow-hidden">
                <div className="h-full bg-emerald-500" style={{ width: `${pct}%` }} />
              </div>
            </div>
          );
        })}
      </div>

      <form onSubmit={runTest} className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-2.5">
        <h3 className="text-sm font-medium text-zinc-200">Invoke / Test CLI Agent</h3>
        <div className="flex flex-wrap gap-2">
          <select
            value={testAgent}
            onChange={(e) => setTestAgent(e.target.value)}
            className="rounded border border-zinc-800 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100"
          >
            <option value="gemini">gemini</option>
            <option value="claude">claude</option>
            <option value="agy">agy</option>
          </select>
          <input
            value={testPrompt}
            onChange={(e) => setTestPrompt(e.target.value)}
            className="flex-1 min-w-48 rounded border border-zinc-800 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100"
          />
          <button
            disabled={busy}
            type="submit"
            className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            {busy ? 'Invoking...' : 'Run'}
          </button>
        </div>
        {testOut && (
          <pre className="rounded bg-zinc-950 p-2.5 text-[11px] font-mono text-zinc-300 whitespace-pre-wrap">{testOut}</pre>
        )}
      </form>

      <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
        <h3 className="text-sm font-medium text-zinc-200 mb-2">Recent Agent Activity</h3>
        {runs.length === 0 ? (
          <p className="text-xs text-zinc-500">No cloud agent invocations recorded. Cloud models stay idle during normal testing.</p>
        ) : (
          <div className="space-y-2">
            {runs.map((r) => (
              <div key={r.id} className="rounded border border-zinc-800 bg-zinc-950/60 p-2.5 text-xs">
                <div className="flex justify-between text-zinc-400">
                  <span><strong className="uppercase text-zinc-200">{r.agent}</strong> • {r.role}</span>
                  <span className="font-mono">{r.tokens_in + r.tokens_out} tok • {r.duration_ms}ms</span>
                </div>
                <div className="mt-1 text-zinc-300 truncate">{r.prompt_summary}</div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
