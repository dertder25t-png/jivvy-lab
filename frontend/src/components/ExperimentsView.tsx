import { Brain, Download, FileSpreadsheet, FileText, FlaskConical, Lock, Package, Pause, Play, Plus, Square, Terminal } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api, downloadFile } from '../api';
import type { BrainSessionSummary, Experiment } from '../types';

function parseDur(v: string): number | undefined {
  const t = v.trim().toLowerCase();
  const m = t.match(/^(\d+(?:\.\d+)?)([smhd]?)$/);
  if (!m) return undefined;
  const mult: Record<string, number> = { '': 1, s: 1, m: 60, h: 3600, d: 86400 };
  return Math.round(Number(m[1]) * mult[m[2]]);
}

function fmtDur(sec?: number | null): string {
  if (sec === undefined || sec === null) return '-';
  if (sec === 0) return 'none';
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  if (h >= 24) return `${Math.floor(h / 24)}d ${h % 24}h`;
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m`;
  return `${sec}s`;
}

export function ExperimentsView() {
  const [subTab, setSubTab] = useState<'runs' | 'thinking'>('runs');
  const [experiments, setExperiments] = useState<Experiment[]>([]);
  const [brainSessions, setBrainSessions] = useState<BrainSessionSummary[]>([]);
  const [title, setTitle] = useState('');
  const [hypothesis, setHypothesis] = useState('');
  const [scriptPath, setScriptPath] = useState('experiments/baseline_benchmark.py');
  const [argsText, setArgsText] = useState('--iterations 25000 --dim 64 --seed 42');
  const [budgetS, setBudgetS] = useState(300);
  const [maxRuntime, setMaxRuntime] = useState('');
  const [stallTimeout, setStallTimeout] = useState('');
  const [useEgpu, setUseEgpu] = useState(true);
  const [error, setError] = useState('');
  const [logView, setLogView] = useState<{ id: number; text: string } | null>(null);
  const [recentLimit, setRecentLimit] = useState(10);
  const [exportStatus, setExportStatus] = useState('');

  async function load() {
    const [data, brainList] = await Promise.all([
      api<Experiment[]>('/api/experiments'),
      api<BrainSessionSummary[]>('/api/brain/sessions').catch(() => []),
    ]);
    setExperiments(data);
    setBrainSessions(brainList);
  }

  useEffect(() => {
    load().catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    if (!logView) return;
    const targetId = logView.id;
    const es = new EventSource('/api/telemetry/sse?interval_ms=350');
    es.addEventListener('telemetry', (ev) => {
      try {
        const data = JSON.parse((ev as MessageEvent).data);
        const match = (data.active_logs || []).find((l: { experiment_id?: number; tail?: string }) => l.experiment_id === targetId);
        if (match && match.tail) {
          setLogView((prev) => (prev && prev.id === targetId ? { id: targetId, text: match.tail } : prev));
        }
      } catch {
        // ignore
      }
    });
    return () => es.close();
  }, [logView?.id]);

  async function createExp(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    try {
      const args = argsText.trim() ? argsText.trim().split(/\s+/) : [];
      await api('/api/experiments', {
        method: 'POST',
        body: JSON.stringify({
          title,
          hypothesis,
          script_path: scriptPath,
          args,
          spec: { evaluator: 'python_controller', strict_integrity: true },
          compute_budget_s: Number(budgetS) || 300,
          use_egpu: useEgpu,
          max_runtime_s: parseDur(maxRuntime),
          stall_timeout_s: parseDur(stallTimeout),
        }),
      });
      setTitle('');
      setHypothesis('');
      await load();
    } catch (err) {
      setError(String(err));
    }
  }

  async function action(id: number, act: 'approve' | 'start' | 'pause' | 'resume' | 'cancel') {
    setError('');
    try {
      await api(`/api/experiments/${id}/${act}`, {
        method: 'POST',
        body: act === 'approve' ? JSON.stringify({ approved_by: 'researcher' }) : undefined,
      });
      await load();
    } catch (err) {
      setError(String(err));
    }
  }

  async function viewLogs(id: number) {
    const res = await api<{ log: string }>(`/api/experiments/${id}/logs`);
    setLogView({ id, text: res.log || '(no logs yet)' });
  }

  async function saveNegativeNotes(id: number) {
    const notes = window.prompt('Record negative/inconclusive result notes:');
    if (notes === null) return;
    await api(`/api/experiments/${id}/notes`, {
      method: 'POST',
      body: JSON.stringify({ negative_result_notes: notes }),
    });
    await load();
  }

  async function handleExport(kind: 'recent' | 'bulk', format: 'markdown' | 'csv' | 'json' | 'zip') {
    setError('');
    setExportStatus('');
    try {
      const url =
        kind === 'recent'
          ? `/api/exports/recent?limit=${recentLimit}&format=${format}`
          : `/api/exports/bulk?format=${format}`;
      const ext = format === 'markdown' ? 'md' : format;
      await downloadFile(url, `jivvy-${kind}.${ext}`);
      setExportStatus(`Downloaded ${kind} export (${format.toUpperCase()})`);
    } catch (err) {
      setError(String(err));
    }
  }

  async function handleBrainExport(sessionId: number | 'all', format: 'markdown' | 'csv' | 'json' | 'zip') {
    setError('');
    setExportStatus('');
    try {
      const url =
        sessionId === 'all'
          ? `/api/exports/brain?format=${format}`
          : `/api/exports/brain/${sessionId}?format=${format}`;
      const ext = format === 'markdown' ? 'md' : format;
      const prefix = sessionId === 'all' ? 'jivvy-model-thinking-all' : `jivvy-model-thinking-${sessionId}`;
      await downloadFile(url, `${prefix}.${ext}`);
      setExportStatus(`Downloaded model thinking export (${format.toUpperCase()})`);
    } catch (err) {
      setError(String(err));
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800 pb-2">
        <div className="flex gap-1.5">
          <button
            type="button"
            onClick={() => setSubTab('runs')}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition ${
              subTab === 'runs'
                ? 'bg-zinc-800 text-white'
                : 'text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200'
            }`}
          >
            <FlaskConical className="h-3.5 w-3.5" /> Experiments &amp; Runs ({experiments.length})
          </button>
          <button
            type="button"
            onClick={() => setSubTab('thinking')}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition ${
              subTab === 'thinking'
                ? 'bg-zinc-800 text-white'
                : 'text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200'
            }`}
          >
            <Brain className="h-3.5 w-3.5 text-emerald-400" /> Model Thinking Export ({brainSessions.length})
          </button>
        </div>
        {exportStatus && <span className="text-[11px] text-emerald-400">{exportStatus}</span>}
      </div>

      {error && (
        <div className="rounded border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {error}
        </div>
      )}

      {subTab === 'thinking' ? (
        <div className="space-y-4">
          <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-medium text-zinc-100">Export AI Model Thinking as a Whole</h3>
                <p className="text-xs text-zinc-400">
                  Bundle full training curves, layer-by-layer activations, attention head matrices, gradient saliency, and decision narratives.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={brainSessions.length === 0}
                  onClick={() => handleBrainExport('all', 'zip')}
                  className="flex items-center gap-1.5 rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
                >
                  <Package className="h-3.5 w-3.5" /> Export All (ZIP)
                </button>
                <button
                  type="button"
                  disabled={brainSessions.length === 0}
                  onClick={() => handleBrainExport('all', 'markdown')}
                  className="flex items-center gap-1.5 rounded bg-zinc-800 px-3 py-1.5 text-xs text-zinc-200 hover:bg-zinc-700 disabled:opacity-40"
                >
                  <FileText className="h-3.5 w-3.5" /> Full Report (.md)
                </button>
                <button
                  type="button"
                  disabled={brainSessions.length === 0}
                  onClick={() => handleBrainExport('all', 'json')}
                  className="flex items-center gap-1.5 rounded bg-zinc-800 px-3 py-1.5 text-xs text-zinc-200 hover:bg-zinc-700 disabled:opacity-40"
                >
                  <Download className="h-3.5 w-3.5" /> Full JSON
                </button>
                <button
                  type="button"
                  disabled={brainSessions.length === 0}
                  onClick={() => handleBrainExport('all', 'csv')}
                  className="flex items-center gap-1.5 rounded bg-zinc-800 px-3 py-1.5 text-xs text-zinc-200 hover:bg-zinc-700 disabled:opacity-40"
                >
                  <FileSpreadsheet className="h-3.5 w-3.5" /> Decisions CSV
                </button>
              </div>
            </div>
          </div>

          {brainSessions.length === 0 ? (
            <div className="rounded-lg border border-dashed border-zinc-800 bg-zinc-900/30 p-8 text-center text-xs text-zinc-400">
              No model thinking sessions recorded yet. Open the <strong className="text-zinc-200">Agent Brain</strong> tab and run a smoke test first.
            </div>
          ) : (
            <div className="space-y-2.5">
              {brainSessions.map((s) => (
                <div
                  key={s.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-zinc-800 bg-zinc-900/60 p-4"
                >
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs text-zinc-500">#{s.id}</span>
                      <h4 className="text-sm font-medium text-zinc-100">{s.title}</h4>
                      <span className="rounded bg-emerald-500/15 px-2 py-0.5 font-mono text-[11px] text-emerald-300">
                        {s.model_name}
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-3 text-[11px] font-mono text-zinc-400">
                      <span>{s.params_count.toLocaleString()} params</span>
                      <span>{s.epochs} epochs</span>
                      <span>acc {(s.final_accuracy * 100).toFixed(1)}%</span>
                      <span>loss {s.final_loss.toFixed(4)}</span>
                      <span>entropy {s.avg_entropy.toFixed(3)}</span>
                      <span>{s.created_at.slice(0, 19).replace('T', ' ')}</span>
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      onClick={() => handleBrainExport(s.id, 'zip')}
                      className="flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-500"
                    >
                      <Package className="h-3 w-3" /> ZIP
                    </button>
                    <button
                      type="button"
                      onClick={() => handleBrainExport(s.id, 'markdown')}
                      className="flex items-center gap-1 rounded bg-zinc-800 px-2.5 py-1 text-xs text-zinc-200 hover:bg-zinc-700"
                    >
                      <FileText className="h-3 w-3" /> .md
                    </button>
                    <button
                      type="button"
                      onClick={() => handleBrainExport(s.id, 'json')}
                      className="flex items-center gap-1 rounded bg-zinc-800 px-2.5 py-1 text-xs text-zinc-200 hover:bg-zinc-700"
                    >
                      <Download className="h-3 w-3" /> JSON
                    </button>
                    <button
                      type="button"
                      onClick={() => handleBrainExport(s.id, 'csv')}
                      className="flex items-center gap-1 rounded bg-zinc-800 px-2.5 py-1 text-xs text-zinc-200 hover:bg-zinc-700"
                    >
                      <FileSpreadsheet className="h-3 w-3" /> CSV
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <>

      <form onSubmit={createExp} className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-medium text-zinc-200">New Experiment Specification</h3>
          <span className="text-[11px] text-zinc-500">Locked with SHA-256 on approval</span>
        </div>
        <div className="grid gap-3 md:grid-cols-2">
          <input
            required
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Experiment title (e.g. Baseline FP16 Throughput)"
            className="rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-emerald-500 focus:outline-none"
          />
          <input
            value={scriptPath}
            onChange={(e) => setScriptPath(e.target.value)}
            placeholder="Script path"
            className="rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs font-mono text-zinc-100 focus:border-emerald-500 focus:outline-none"
          />
          <input
            value={hypothesis}
            onChange={(e) => setHypothesis(e.target.value)}
            placeholder="Hypothesis"
            className="rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-emerald-500 focus:outline-none"
          />
          <input
            value={argsText}
            onChange={(e) => setArgsText(e.target.value)}
            placeholder="CLI args"
            className="rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs font-mono text-zinc-100 focus:border-emerald-500 focus:outline-none"
          />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-4 text-xs text-zinc-400">
            <label className="flex items-center gap-1.5">
              <span>Budget (s):</span>
              <input
                type="number"
                value={budgetS}
                onChange={(e) => setBudgetS(Number(e.target.value))}
                className="w-20 rounded border border-zinc-800 bg-zinc-950 px-2 py-1 text-xs text-zinc-100"
              />
            </label>
            <label className="flex items-center gap-1.5" title="Optional runtime cap, e.g. 90m, 6h, 2d. 0 = no cap. Blank = budget.">
              <span>Max runtime:</span>
              <input
                value={maxRuntime}
                onChange={(e) => setMaxRuntime(e.target.value)}
                placeholder="e.g. 6h"
                className="w-20 rounded border border-zinc-800 bg-zinc-950 px-2 py-1 text-xs text-zinc-100"
              />
            </label>
            <label className="flex items-center gap-1.5" title="Optional: kill after this long with no log output. 0 = never. Blank = global default.">
              <span>Stall timeout:</span>
              <input
                value={stallTimeout}
                onChange={(e) => setStallTimeout(e.target.value)}
                placeholder="e.g. 2h"
                className="w-20 rounded border border-zinc-800 bg-zinc-950 px-2 py-1 text-xs text-zinc-100"
              />
            </label>
            <label className="flex items-center gap-1.5">
              <input type="checkbox" checked={useEgpu} onChange={(e) => setUseEgpu(e.target.checked)} />
              <span>Prefer eGPU</span>
            </label>
          </div>
          <button
            type="submit"
            className="flex items-center gap-1.5 rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
          >
            <Plus className="h-3.5 w-3.5" /> Create Draft
          </button>
        </div>
      </form>

      <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3.5 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-medium text-zinc-200">Share & Export Testing Data ({experiments.length} runs)</h3>
            <p className="text-[11px] text-zinc-500">Download recent test runs or a full bulk archive to share with others.</p>
          </div>
          {exportStatus && <span className="text-[11px] text-emerald-400">{exportStatus}</span>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 rounded border border-zinc-800 bg-zinc-950/70 px-2 py-1">
            <span className="text-[11px] text-zinc-400">Recent</span>
            <select
              value={recentLimit}
              onChange={(e) => setRecentLimit(Number(e.target.value))}
              className="rounded bg-zinc-900 px-1.5 py-0.5 text-[11px] text-zinc-200"
            >
              <option value={5}>5</option>
              <option value={10}>10</option>
              <option value={25}>25</option>
            </select>
            <button
              type="button"
              onClick={() => handleExport('recent', 'markdown')}
              className="flex items-center gap-1 rounded bg-zinc-800 px-2 py-1 text-[11px] text-zinc-200 hover:bg-zinc-700"
            >
              <FileText className="h-3 w-3" /> Report (.md)
            </button>
            <button
              type="button"
              onClick={() => handleExport('recent', 'csv')}
              className="flex items-center gap-1 rounded bg-zinc-800 px-2 py-1 text-[11px] text-zinc-200 hover:bg-zinc-700"
            >
              <FileSpreadsheet className="h-3 w-3" /> CSV
            </button>
            <button
              type="button"
              onClick={() => handleExport('recent', 'json')}
              className="flex items-center gap-1 rounded bg-zinc-800 px-2 py-1 text-[11px] text-zinc-200 hover:bg-zinc-700"
            >
              <Download className="h-3 w-3" /> JSON
            </button>
          </div>

          <div className="flex items-center gap-1.5 rounded border border-zinc-800 bg-zinc-950/70 px-2 py-1">
            <span className="text-[11px] text-zinc-400">Bulk All</span>
            <button
              type="button"
              onClick={() => handleExport('bulk', 'zip')}
              className="flex items-center gap-1 rounded bg-emerald-600 px-2 py-1 text-[11px] font-medium text-white hover:bg-emerald-500"
            >
              <Package className="h-3 w-3" /> ZIP Bundle
            </button>
            <button
              type="button"
              onClick={() => handleExport('bulk', 'markdown')}
              className="flex items-center gap-1 rounded bg-zinc-800 px-2 py-1 text-[11px] text-zinc-200 hover:bg-zinc-700"
            >
              <FileText className="h-3 w-3" /> Report (.md)
            </button>
            <button
              type="button"
              onClick={() => handleExport('bulk', 'csv')}
              className="flex items-center gap-1 rounded bg-zinc-800 px-2 py-1 text-[11px] text-zinc-200 hover:bg-zinc-700"
            >
              <FileSpreadsheet className="h-3 w-3" /> CSV
            </button>
          </div>
        </div>
      </div>

      <div className="space-y-2.5">
        {experiments.map((exp) => (
          <div key={exp.id} className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-xs text-zinc-500">#{exp.id}</span>
                  <h4 className="text-sm font-medium text-zinc-100">{exp.title}</h4>
                  <span className="rounded bg-zinc-800 px-2 py-0.5 text-[11px] uppercase text-zinc-300">
                    {exp.status}
                  </span>
                  {exp.locked === 1 && (
                    <span className="flex items-center gap-1 rounded bg-emerald-500/15 px-2 py-0.5 text-[11px] text-emerald-400">
                      <Lock className="h-3 w-3" /> Locked
                    </span>
                  )}
                </div>
                {exp.hypothesis && <p className="mt-1 text-xs text-zinc-400">{exp.hypothesis}</p>}
                <div className="mt-1.5 flex flex-wrap gap-3 text-[11px] font-mono text-zinc-500">
                  <span>{exp.script_path}</span>
                  {exp.spec_hash && <span>spec:{exp.spec_hash.slice(0, 10)}</span>}
                  {exp.git_commit && <span>git:{exp.git_commit}</span>}
                </div>
                <div className="mt-1 flex flex-wrap gap-3 text-[11px] font-mono text-zinc-500" title={exp.limits_note || ''}>
                  {exp.status === 'running' && <span>elapsed {fmtDur(exp.elapsed_s)}</span>}
                  <span>max runtime {fmtDur(exp.effective_max_runtime_s ?? exp.compute_budget_s)}</span>
                  <span>stall timeout {fmtDur(exp.effective_stall_timeout_s)}</span>
                  <span>max memory {exp.max_memory_gb != null ? `${exp.max_memory_gb} GB` : "default"}</span>
                </div>
              </div>

              <div className="flex flex-wrap gap-1.5">
                {exp.locked === 0 && (
                  <button
                    onClick={() => action(exp.id, 'approve')}
                    className="flex items-center gap-1 rounded border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-1 text-xs text-emerald-300 hover:bg-emerald-500/20"
                  >
                    <Lock className="h-3 w-3" /> Approve & Lock
                  </button>
                )}
                {(exp.status === 'queued' || exp.status === 'completed' || exp.status === 'failed' || exp.status === 'cancelled') && exp.locked === 1 && (
                  <button
                    onClick={() => action(exp.id, 'start')}
                    className="flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 text-xs text-white hover:bg-emerald-500"
                  >
                    <Play className="h-3 w-3" /> Run
                  </button>
                )}
                {exp.status === 'running' && (
                  <button
                    onClick={() => action(exp.id, 'pause')}
                    className="flex items-center gap-1 rounded border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 text-xs text-amber-300"
                  >
                    <Pause className="h-3 w-3" /> Pause
                  </button>
                )}
                {exp.status === 'paused' && (
                  <button
                    onClick={() => action(exp.id, 'resume')}
                    className="flex items-center gap-1 rounded border border-sky-500/40 bg-sky-500/10 px-2.5 py-1 text-xs text-sky-300"
                  >
                    <Play className="h-3 w-3" /> Resume
                  </button>
                )}
                {(exp.status === 'running' || exp.status === 'paused') && (
                  <button
                    onClick={() => action(exp.id, 'cancel')}
                    className="flex items-center gap-1 rounded border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-xs text-rose-300"
                  >
                    <Square className="h-3 w-3" /> Stop
                  </button>
                )}
                <button
                  onClick={() => viewLogs(exp.id)}
                  className="flex items-center gap-1 rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-300 hover:border-zinc-700"
                >
                  <Terminal className="h-3 w-3" /> Logs
                </button>
                <button
                  onClick={() => saveNegativeNotes(exp.id)}
                  className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-400 hover:text-zinc-200"
                >
                  + Note
                </button>
              </div>
            </div>

            {exp.metrics_json && exp.metrics_json !== '{}' && (
              <pre className="mt-2.5 overflow-x-auto rounded bg-zinc-950 p-2 text-[11px] font-mono text-emerald-300">
                {exp.metrics_json}
              </pre>
            )}
            {exp.negative_result_notes && (
              <div className="mt-2 rounded border border-amber-500/20 bg-amber-500/5 px-2.5 py-1.5 text-xs text-amber-200">
                <strong>Preserved Note:</strong> {exp.negative_result_notes}
              </div>
            )}
            {exp.error_message && (
              <pre className="mt-2 overflow-x-auto rounded border border-rose-500/30 bg-rose-500/10 p-2 text-[11px] font-mono text-rose-300">
                {exp.error_message}
              </pre>
            )}
          </div>
        ))}
      </div>

      {logView && (
        <div className="rounded-lg border border-zinc-700 bg-zinc-950 p-4">
          <div className="flex items-center justify-between pb-2">
            <span className="text-xs font-medium text-zinc-300">Experiment #{logView.id} Output</span>
            <button onClick={() => setLogView(null)} className="text-xs text-zinc-400 hover:text-white">
              Close
            </button>
          </div>
          <pre className="max-h-64 overflow-auto text-[11px] font-mono text-zinc-300 whitespace-pre-wrap">
            {logView.text}
          </pre>
        </div>
      )}
        </>
      )}
    </div>
  );
}
