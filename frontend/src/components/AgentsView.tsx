import { Bot, Check, Eye, Play, Terminal, Trash2, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from '../api';
import type { AgentConfig, AgentRun, CliToolStatus } from '../types';

interface AgentWatcher {
  id: number;
  name: string;
  watch_type: 'log_file' | 'experiment' | 'periodic';
  target: string;
  trigger_pattern: string;
  agent: string;
  session_id: string;
  prompt: string;
  interval_s: number;
  oneshot: number;
  enabled: number;
  last_checked_at: string;
  last_triggered_at: string;
}

export function AgentsView() {
  const [configs, setConfigs] = useState<AgentConfig[]>([]);
  const [modelOptions, setModelOptions] = useState<Record<string, Array<{ id: string; label: string }>>>({});
  const [tokenStats, setTokenStats] = useState<{
    by_agent: Array<{ agent: string; runs: number; tokens_in: number; tokens_out: number; cache_read_tokens: number; avg_tokens: number }>;
    by_role: Array<{ role: string; runs: number; tokens_in: number; tokens_out: number; cache_read_tokens: number; avg_tokens: number }>;
  } | null>(null);
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [tools, setTools] = useState<Record<string, CliToolStatus>>({});
  const [testAgent, setTestAgent] = useState('gemini');
  const [testConvId, setTestConvId] = useState('');
  const [testPrompt, setTestPrompt] = useState('Reply with OK and your model role in one sentence.');
  const [testOut, setTestOut] = useState('');
  const [busy, setBusy] = useState(false);
  const [watchers, setWatchers] = useState<AgentWatcher[]>([]);
  const [wName, setWName] = useState('');
  const [wType, setWType] = useState<'log_file' | 'experiment' | 'periodic'>('log_file');
  const [wTarget, setWTarget] = useState('/tmp/rocm-cfg.log');
  const [wPattern, setWPattern] = useState('error|failed|100%|Built target|complete');
  const [wAgent, setWAgent] = useState('claude');
  const [wSession, setWSession] = useState('default');
  const [wInterval, setWInterval] = useState(60);
  const [wOneshot, setWOneshot] = useState(false);
  const [wPrompt, setWPrompt] = useState('Check the status/log and continue the next step if ready.');

  async function load(refreshModels = false) {
    const [data, watcherRows, models, stats] = await Promise.all([
      api<{
        configs: AgentConfig[];
        runs: AgentRun[];
        cli_tools: Record<string, CliToolStatus>;
      }>('/api/agents'),
      api<AgentWatcher[]>('/api/watchers').catch(() => []),
      api<Record<string, Array<{ id: string; label: string }>>>(
        refreshModels ? '/api/agents/models?refresh=true' : '/api/agents/models'
      ).catch(() => ({})),
      api<{
        by_agent: Array<{ agent: string; runs: number; tokens_in: number; tokens_out: number; cache_read_tokens: number; avg_tokens: number }>;
        by_role: Array<{ role: string; runs: number; tokens_in: number; tokens_out: number; cache_read_tokens: number; avg_tokens: number }>;
      }>('/api/agents/token-stats').catch(() => null),
    ]);
    setConfigs(data.configs);
    setRuns(data.runs);
    setTools(data.cli_tools);
    setWatchers(watcherRows);
    setModelOptions(models);
    setTokenStats(stats);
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

  async function updateAgentModel(cfg: AgentConfig, modelName: string) {
    await api(`/api/agents/${cfg.agent}`, {
      method: 'PATCH',
      body: JSON.stringify({ model_name: modelName }),
    });
    await load();
  }

  async function createOvernightClaudeWatcher() {
    await api('/api/watchers', {
      method: 'POST',
      body: JSON.stringify({
        name: 'Overnight Claude Watchdog',
        watch_type: 'periodic',
        target: '',
        trigger_pattern: '',
        agent: 'claude',
        session_id: 'default',
        prompt:
          'Overnight check-in: inspect /api/telemetry, /api/watchdog, and /api/experiments. Resolve safe alerts, recover eGPU if needed, queue/start next experiment if ready, and log any findings to /api/memory.',
        interval_s: 180,
        oneshot: false,
      }),
    });
    await load();
  }

  async function runTest(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setTestOut('');
    try {
      const res = await api<{ status: string; output: string; duration_ms: number; conversation_id?: string }>('/api/agents/invoke', {
        method: 'POST',
        body: JSON.stringify({
          agent: testAgent,
          role: testConvId ? 'Direct Follow-up' : 'Direct Chat',
          prompt: testPrompt,
          include_context: !testConvId,
          conversation_id: testConvId.trim() || null,
        }),
      });
      if (res.conversation_id) {
        setTestConvId(res.conversation_id);
      }
      setTestOut(`[${res.status} in ${res.duration_ms}ms${res.conversation_id ? ` · conv ${res.conversation_id}` : ''}]\n${res.output}`);
      await load();
    } catch (err) {
      setTestOut(String(err));
    } finally {
      setBusy(false);
    }
  }

  async function createWatcher(e: React.FormEvent) {
    e.preventDefault();
    if (!wPrompt.trim()) return;
    await api('/api/watchers', {
      method: 'POST',
      body: JSON.stringify({
        name: wName.trim() || `${wType} watch`,
        watch_type: wType,
        target: wTarget.trim(),
        trigger_pattern: wPattern.trim(),
        agent: wAgent,
        session_id: wSession.trim() || 'default',
        prompt: wPrompt.trim(),
        interval_s: Number(wInterval) || 60,
        oneshot: wOneshot,
      }),
    });
    setWName('');
    await load();
  }

  async function toggleWatcher(w: AgentWatcher) {
    await api(`/api/watchers/${w.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ enabled: w.enabled === 0 }),
    });
    await load();
  }

  async function triggerWatcher(id: number) {
    await api(`/api/watchers/${id}/trigger`, { method: 'POST' });
    await load();
  }

  async function removeWatcher(id: number) {
    await api(`/api/watchers/${id}`, { method: 'DELETE' });
    await load();
  }

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-medium text-zinc-200">
              <Eye className="h-4 w-4 text-emerald-400" /> Watchers (Low-Token Watchdog)
            </h3>
            <p className="text-[11px] text-zinc-400 mt-0.5">
              Checks logs, experiments, or timers in Python with zero tokens—only wakes the AI agent when triggered.
            </p>
          </div>
          <button
            type="button"
            onClick={createOvernightClaudeWatcher}
            className="rounded-md border border-amber-500/40 bg-amber-500/10 px-2.5 py-1.5 text-[11px] font-medium text-amber-200 hover:bg-amber-500/20"
          >
            + Overnight Claude Watchdog (3m)
          </button>
        </div>

        <form onSubmit={createWatcher} className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4 text-xs">
          <input
            value={wName}
            onChange={(e) => setWName(e.target.value)}
            placeholder="Watcher name (e.g. ROCm Build)"
            className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
          />
          <select
            value={wType}
            onChange={(e) => setWType(e.target.value as 'log_file' | 'experiment' | 'periodic')}
            className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
          >
            <option value="log_file">Watch Log File</option>
            <option value="experiment">Watch Experiment</option>
            <option value="periodic">Periodic Check-in</option>
          </select>
          <select
            value={wAgent}
            onChange={(e) => setWAgent(e.target.value)}
            className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
          >
            <option value="claude">Wake: claude</option>
            <option value="agy">Wake: agy</option>
            <option value="gemini">Wake: gemini</option>
          </select>
          <div className="flex items-center gap-2">
            <input
              type="number"
              min={10}
              value={wInterval}
              onChange={(e) => setWInterval(Number(e.target.value))}
              className="w-20 rounded border border-zinc-800 bg-zinc-950 px-2 py-1.5 text-zinc-100"
              title="Check interval in seconds"
            />
            <span className="text-zinc-400">sec</span>
            <label className="flex items-center gap-1 text-[11px] text-zinc-300 ml-auto">
              <input type="checkbox" checked={wOneshot} onChange={(e) => setWOneshot(e.target.checked)} />
              One-shot
            </label>
          </div>
          {wType !== 'periodic' && (
            <input
              value={wTarget}
              onChange={(e) => setWTarget(e.target.value)}
              placeholder={wType === 'log_file' ? 'Log file path (e.g. /tmp/build.log)' : 'Experiment ID (or blank for any)'}
              className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 font-mono text-zinc-100 sm:col-span-2"
            />
          )}
          {wType === 'log_file' && (
            <input
              value={wPattern}
              onChange={(e) => setWPattern(e.target.value)}
              placeholder="Regex trigger pattern (optional)"
              className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 font-mono text-zinc-100 sm:col-span-2"
            />
          )}
          <input
            value={wSession}
            onChange={(e) => setWSession(e.target.value)}
            placeholder="Chat session ID (default)"
            className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 font-mono text-zinc-100"
          />
          <input
            value={wPrompt}
            onChange={(e) => setWPrompt(e.target.value)}
            placeholder="Instruction for the agent when woken up..."
            className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-zinc-100 sm:col-span-2"
          />
          <button
            type="submit"
            className="rounded bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-500"
          >
            Add Watcher
          </button>
        </form>

        {watchers.length > 0 && (
          <div className="space-y-1.5 pt-1">
            {watchers.map((w) => (
              <div
                key={w.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded border border-zinc-800 bg-zinc-950/60 px-3 py-2 text-xs"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-zinc-200">{w.name}</span>
                    <span className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                      {w.watch_type} · {w.interval_s}s{w.oneshot ? ' · oneshot' : ''}
                    </span>
                    <span className="font-mono text-[10px] text-emerald-400 uppercase">→ {w.agent} ({w.session_id})</span>
                  </div>
                  <div className="truncate text-[11px] text-zinc-400 mt-0.5">
                    {w.target ? `${w.target} — ` : ''}{w.prompt}
                  </div>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => triggerWatcher(w.id)}
                    className="rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-[10px] text-zinc-200 hover:bg-zinc-800 inline-flex items-center gap-1"
                    title="Wake agent now"
                  >
                    <Play className="h-2.5 w-2.5" /> Run
                  </button>
                  <button
                    type="button"
                    onClick={() => toggleWatcher(w)}
                    className={`rounded px-2 py-1 text-[10px] ${
                      w.enabled ? 'bg-emerald-500/15 text-emerald-300' : 'bg-zinc-800 text-zinc-400'
                    }`}
                  >
                    {w.enabled ? 'Watching' : 'Paused'}
                  </button>
                  <button
                    type="button"
                    onClick={() => removeWatcher(w.id)}
                    className="rounded p-1 text-zinc-500 hover:text-rose-400"
                    title="Delete watcher"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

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
              <div className="text-xs text-zinc-400 space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span>Model</span>
                  <select
                    value={c.model_name || ''}
                    onChange={(e) => updateAgentModel(c, e.target.value)}
                    className="max-w-[175px] rounded border border-zinc-800 bg-zinc-950 px-1.5 py-0.5 font-mono text-[11px] text-zinc-200"
                  >
                    {(modelOptions[c.agent] || [{ id: '', label: 'Default (CLI config)' }]).map((m) => (
                      <option key={m.id || 'default'} value={m.id}>
                        {m.label}
                      </option>
                    ))}
                  </select>
                </div>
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

      {tokenStats && (tokenStats.by_role.length > 0 || tokenStats.by_agent.length > 0) && (
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-medium text-zinc-200">Token Efficiency by Role & Agent</h3>
            <span className="text-[11px] text-zinc-500">All recorded runs (includes cache hits)</span>
          </div>
          <div className="grid gap-3 md:grid-cols-2 text-xs">
            <div className="space-y-1.5">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">By Role</div>
              {tokenStats.by_role.slice(0, 6).map((r) => (
                <div key={r.role} className="flex items-center justify-between rounded border border-zinc-800/80 bg-zinc-950/60 px-2.5 py-1.5">
                  <span className="text-zinc-200 truncate">{r.role} ({r.runs})</span>
                  <span className="font-mono text-[11px] text-zinc-400">
                    avg {Number(r.avg_tokens || 0).toLocaleString()} tok
                    {r.cache_read_tokens > 0 ? ` · ${r.cache_read_tokens.toLocaleString()} cached` : ''}
                  </span>
                </div>
              ))}
            </div>
            <div className="space-y-1.5">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">By Agent</div>
              {tokenStats.by_agent.map((a) => (
                <div key={a.agent} className="flex items-center justify-between rounded border border-zinc-800/80 bg-zinc-950/60 px-2.5 py-1.5">
                  <span className="font-mono uppercase text-zinc-200">{a.agent} ({a.runs})</span>
                  <span className="font-mono text-[11px] text-zinc-400">
                    {(a.tokens_in + a.tokens_out).toLocaleString()} tok · avg {Number(a.avg_tokens || 0).toLocaleString()}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      <form onSubmit={runTest} className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-2.5">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-medium text-zinc-200">Direct Chat with Model / Agent</h3>
          {testConvId && (
            <button
              type="button"
              onClick={() => setTestConvId('')}
              className="text-[11px] font-mono text-emerald-400 hover:underline"
              title="Click to clear conversation ID and start fresh"
            >
              Session: {testConvId.slice(0, 14)}… ×
            </button>
          )}
        </div>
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
            value={testConvId}
            onChange={(e) => setTestConvId(e.target.value)}
            placeholder="Optional conversation ID"
            className="w-44 rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs font-mono text-zinc-200 placeholder-zinc-600"
          />
          <input
            value={testPrompt}
            onChange={(e) => setTestPrompt(e.target.value)}
            placeholder="Message this model directly..."
            className="flex-1 min-w-48 rounded border border-zinc-800 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100"
          />
          <button
            disabled={busy}
            type="submit"
            className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            {busy ? 'Sending...' : 'Send'}
          </button>
        </div>
        {testOut && (
          <pre className="rounded bg-zinc-950 p-2.5 text-[11px] font-mono text-zinc-300 whitespace-pre-wrap">{testOut}</pre>
        )}
      </form>

      <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-medium text-zinc-200">
              <Eye className="h-4 w-4 text-emerald-400" /> Watchers (Low-Token Watchdog)
            </h3>
            <p className="text-[11px] text-zinc-400 mt-0.5">
              Checks logs, experiments, or timers in Python with zero tokens—only wakes the AI agent when triggered.
            </p>
          </div>
          <button
            type="button"
            onClick={createOvernightClaudeWatcher}
            className="rounded-md border border-amber-500/40 bg-amber-500/10 px-2.5 py-1.5 text-[11px] font-medium text-amber-200 hover:bg-amber-500/20"
          >
            + Overnight Claude Watchdog (3m)
          </button>
        </div>

        <form onSubmit={createWatcher} className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4 text-xs">
          <input
            value={wName}
            onChange={(e) => setWName(e.target.value)}
            placeholder="Watcher name (e.g. ROCm Build)"
            className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
          />
          <select
            value={wType}
            onChange={(e) => setWType(e.target.value as 'log_file' | 'experiment' | 'periodic')}
            className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
          >
            <option value="log_file">Watch Log File</option>
            <option value="experiment">Watch Experiment</option>
            <option value="periodic">Periodic Check-in</option>
          </select>
          <select
            value={wAgent}
            onChange={(e) => setWAgent(e.target.value)}
            className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-zinc-100"
          >
            <option value="claude">Wake: claude</option>
            <option value="agy">Wake: agy</option>
            <option value="gemini">Wake: gemini</option>
          </select>
          <div className="flex items-center gap-2">
            <input
              type="number"
              min={10}
              value={wInterval}
              onChange={(e) => setWInterval(Number(e.target.value))}
              className="w-20 rounded border border-zinc-800 bg-zinc-950 px-2 py-1.5 text-zinc-100"
              title="Check interval in seconds"
            />
            <span className="text-zinc-400">sec</span>
            <label className="flex items-center gap-1 text-[11px] text-zinc-300 ml-auto">
              <input type="checkbox" checked={wOneshot} onChange={(e) => setWOneshot(e.target.checked)} />
              One-shot
            </label>
          </div>
          {wType !== 'periodic' && (
            <input
              value={wTarget}
              onChange={(e) => setWTarget(e.target.value)}
              placeholder={wType === 'log_file' ? 'Log file path (e.g. /tmp/build.log)' : 'Experiment ID (or blank for any)'}
              className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 font-mono text-zinc-100 sm:col-span-2"
            />
          )}
          {wType === 'log_file' && (
            <input
              value={wPattern}
              onChange={(e) => setWPattern(e.target.value)}
              placeholder="Regex trigger pattern (optional)"
              className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 font-mono text-zinc-100 sm:col-span-2"
            />
          )}
          <input
            value={wSession}
            onChange={(e) => setWSession(e.target.value)}
            placeholder="Chat session ID (default)"
            className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 font-mono text-zinc-100"
          />
          <input
            value={wPrompt}
            onChange={(e) => setWPrompt(e.target.value)}
            placeholder="Instruction for the agent when woken up..."
            className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-zinc-100 sm:col-span-2"
          />
          <button
            type="submit"
            className="rounded bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-500"
          >
            Add Watcher
          </button>
        </form>

        {watchers.length > 0 && (
          <div className="space-y-1.5 pt-1">
            {watchers.map((w) => (
              <div
                key={w.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded border border-zinc-800 bg-zinc-950/60 px-3 py-2 text-xs"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-zinc-200">{w.name}</span>
                    <span className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                      {w.watch_type} · {w.interval_s}s{w.oneshot ? ' · oneshot' : ''}
                    </span>
                    <span className="font-mono text-[10px] text-emerald-400 uppercase">→ {w.agent} ({w.session_id})</span>
                  </div>
                  <div className="truncate text-[11px] text-zinc-400 mt-0.5">
                    {w.target ? `${w.target} — ` : ''}{w.prompt}
                  </div>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => triggerWatcher(w.id)}
                    className="rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-[10px] text-zinc-200 hover:bg-zinc-800 inline-flex items-center gap-1"
                    title="Wake agent now"
                  >
                    <Play className="h-2.5 w-2.5" /> Run
                  </button>
                  <button
                    type="button"
                    onClick={() => toggleWatcher(w)}
                    className={`rounded px-2 py-1 text-[10px] ${
                      w.enabled ? 'bg-emerald-500/15 text-emerald-300' : 'bg-zinc-800 text-zinc-400'
                    }`}
                  >
                    {w.enabled ? 'Watching' : 'Paused'}
                  </button>
                  <button
                    type="button"
                    onClick={() => removeWatcher(w.id)}
                    className="rounded p-1 text-zinc-500 hover:text-rose-400"
                    title="Delete watcher"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
        <h3 className="text-sm font-medium text-zinc-200 mb-2">Recent Agent Activity</h3>
        {runs.length === 0 ? (
          <p className="text-xs text-zinc-500">No cloud agent invocations recorded. Cloud models stay idle during normal testing.</p>
        ) : (
          <div className="space-y-2">
            {runs.map((r) => (
              <div key={r.id} className="rounded border border-zinc-800 bg-zinc-950/60 p-2.5 text-xs">
                <div className="flex justify-between items-center text-zinc-400">
                  <span><strong className="uppercase text-zinc-200">{r.agent}</strong> • {r.role}</span>
                  <div className="flex items-center gap-2">
                    <span className="font-mono">{r.tokens_in + r.tokens_out} tok • {r.duration_ms}ms</span>
                    {r.conversation_id && (
                      <button
                        type="button"
                        onClick={() => {
                          setTestAgent(r.agent);
                          setTestConvId(r.conversation_id);
                          setTestPrompt('');
                        }}
                        className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300 hover:bg-emerald-500/25"
                      >
                        Chat
                      </button>
                    )}
                  </div>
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
