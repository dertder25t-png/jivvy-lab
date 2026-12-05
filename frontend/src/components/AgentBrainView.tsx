import {
  Activity,
  Brain,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Eye,
  Layers,
  Play,
  Radio,
  ShieldCheck,
  Sparkles,
  Terminal,
  Zap,
} from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import type {
  BrainDecisionStep,
  BrainSessionDetail,
  BrainSessionSummary,
  BrainTrainingPoint,
  LiveBrainRun,
  LiveBrainRunsResponse,
} from '../types';

const GOAL_TOKENS = [
  'OBS:GOAL_NORTH',
  'OBS:GOAL_EAST',
  'OBS:GOAL_SOUTH',
  'OBS:GOAL_WEST',
  'OBS:GOAL_HERE',
];
const HAZARD_TOKENS = [
  'OBS:HAZARD_NONE',
  'OBS:HAZARD_NORTH',
  'OBS:HAZARD_EAST',
  'OBS:HAZARD_SOUTH',
  'OBS:HAZARD_WEST',
];
const ENERGY_TOKENS = ['ENG:HIGH', 'ENG:MED', 'ENG:LOW'];
const MEMORY_TOKENS = ['MEM:UNSCANNED', 'MEM:SCANNED'];
const TOOL_TOKENS = ['TOOL:IDLE', 'TOOL:READY'];
const CTX_TOKENS = ['CTX:EARLY', 'CTX:LATE'];

function TrainingCurveSvg({ points }: { points: BrainTrainingPoint[] }) {
  if (!points.length) return null;
  const w = 640;
  const h = 170;
  const padL = 36;
  const padR = 14;
  const padT = 14;
  const padB = 24;
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;

  const maxLoss = Math.max(1.5, ...points.map((p) => p.loss));
  const maxGrad = Math.max(1.0, ...points.map((p) => p.grad_norm));

  const xFor = (idx: number) =>
    padL + (points.length === 1 ? innerW / 2 : (idx / (points.length - 1)) * innerW);

  const pathFor = (vals: number[], maxVal: number) =>
    vals
      .map((v, i) => {
        const x = xFor(i).toFixed(1);
        const y = (padT + innerH - Math.min(1, Math.max(0, v / maxVal)) * innerH).toFixed(1);
        return `${i === 0 ? 'M' : 'L'}${x},${y}`;
      })
      .join(' ');

  const accPath = pathFor(
    points.map((p) => p.accuracy),
    1.0,
  );
  const lossPath = pathFor(
    points.map((p) => p.loss),
    maxLoss,
  );
  const entPath = pathFor(
    points.map((p) => p.entropy),
    2.0,
  );
  const gradPath = pathFor(
    points.map((p) => p.grad_norm),
    maxGrad,
  );

  return (
    <div className="space-y-2">
      <svg viewBox={`0 0 ${w} ${h}`} className="w-full rounded border border-zinc-800/80 bg-zinc-950/80">
        {[0, 0.25, 0.5, 0.75, 1].map((t) => {
          const y = padT + innerH * (1 - t);
          return (
            <g key={t}>
              <line x1={padL} y1={y} x2={w - padR} y2={y} stroke="#27272a" strokeDasharray="3 3" />
              <text x={padL - 6} y={y + 3} textAnchor="end" className="fill-zinc-500 text-[9px] font-mono">
                {Math.round(t * 100)}%
              </text>
            </g>
          );
        })}
        <path d={lossPath} fill="none" stroke="#f43f5e" strokeWidth="2" />
        <path d={accPath} fill="none" stroke="#10b981" strokeWidth="2" />
        <path d={entPath} fill="none" stroke="#38bdf8" strokeWidth="1.5" strokeDasharray="4 2" />
        <path d={gradPath} fill="none" stroke="#f59e0b" strokeWidth="1.5" strokeDasharray="2 2" />
        <text x={padL} y={h - 6} className="fill-zinc-500 text-[9px] font-mono">
          Epoch 1
        </text>
        <text x={w - padR} y={h - 6} textAnchor="end" className="fill-zinc-500 text-[9px] font-mono">
          Epoch {points[points.length - 1].epoch}
        </text>
      </svg>
      <div className="flex flex-wrap gap-4 text-[11px] text-zinc-400">
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-full bg-emerald-500" /> Accuracy
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-full bg-rose-500" /> Loss (norm)
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-full bg-sky-400" /> Policy Entropy
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-full bg-amber-400" /> Grad Norm
        </span>
      </div>
    </div>
  );
}

export function AgentBrainView() {
  const [sessions, setSessions] = useState<BrainSessionSummary[]>([]);
  const [active, setActive] = useState<BrainSessionDetail | null>(null);
  const [stepIdx, setStepIdx] = useState(0);
  const [probeStep, setProbeStep] = useState<BrainDecisionStep | null>(null);
  const [attnLayer, setAttnLayer] = useState<'layer_0' | 'layer_1'>('layer_1');
  const [attnHead, setAttnHead] = useState(0);

  // Smoke test form state
  const [title, setTitle] = useState('TinyDecisionTransformer Smoke Test');
  const [epochs, setEpochs] = useState(18);
  const [dModel, setDModel] = useState(32);
  const [seed, setSeed] = useState(42);
  const [running, setRunning] = useState(false);
  const [probing, setProbing] = useState(false);
  const [error, setError] = useState('');

  // Live non-intrusive experiment monitor state
  const [liveRuns, setLiveRuns] = useState<LiveBrainRunsResponse | null>(null);
  const [selectedLiveId, setSelectedLiveId] = useState<number | null>(null);
  const [showRawTail, setShowRawTail] = useState(false);

  // Custom probe tokens
  const [probeGoal, setProbeGoal] = useState('OBS:GOAL_EAST');
  const [probeHazard, setProbeHazard] = useState('OBS:HAZARD_NONE');
  const [probeEnergy, setProbeEnergy] = useState('ENG:HIGH');
  const [probeMemory, setProbeMemory] = useState('MEM:SCANNED');
  const [probeTool, setProbeTool] = useState('TOOL:READY');
  const [probeCtx, setProbeCtx] = useState('CTX:EARLY');

  async function loadSessions(selectId?: number) {
    const list = await api<BrainSessionSummary[]>('/api/brain/sessions');
    setSessions(list);
    const targetId = selectId ?? list[0]?.id;
    if (targetId) {
      const detail = await api<BrainSessionDetail>(`/api/brain/sessions/${targetId}`);
      setActive(detail);
      setStepIdx(0);
      setProbeStep(null);
    }
  }

  useEffect(() => {
    loadSessions().catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    let timer: number | null = null;
    let cancelled = false;

    async function pollLive() {
      try {
        const res = await api<LiveBrainRunsResponse>('/api/brain/live-runs?limit=15');
        if (cancelled) return;
        setLiveRuns(res);
        const interval = res.has_active ? 2500 : 8000;
        timer = window.setTimeout(pollLive, interval);
      } catch {
        if (!cancelled) {
          timer = window.setTimeout(pollLive, 8000);
        }
      }
    }

    pollLive();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, []);

  const displayedLiveRun: LiveBrainRun | null = useMemo(() => {
    if (!liveRuns) return null;
    const all = [...liveRuns.active, ...liveRuns.recent];
    if (!all.length) return null;
    if (selectedLiveId !== null) {
      const found = all.find((r) => r.id === selectedLiveId);
      if (found) return found;
    }
    return liveRuns.active[0] || liveRuns.recent[0] || null;
  }, [liveRuns, selectedLiveId]);

  async function runSmokeTest(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    setRunning(true);
    try {
      const created = await api<BrainSessionDetail>('/api/brain/smoke-test', {
        method: 'POST',
        body: JSON.stringify({ title, epochs, d_model: dModel, seed }),
      });
      await loadSessions(created.id);
    } catch (err) {
      setError(String(err));
    } finally {
      setRunning(false);
    }
  }

  async function runLiveProbe() {
    if (!active) return;
    setError('');
    setProbing(true);
    try {
      const tokens = [probeGoal, probeHazard, probeEnergy, probeMemory, probeTool, probeCtx];
      const res = await api<BrainDecisionStep>(`/api/brain/sessions/${active.id}/probe`, {
        method: 'POST',
        body: JSON.stringify({ tokens }),
      });
      setProbeStep(res);
    } catch (err) {
      setError(String(err));
    } finally {
      setProbing(false);
    }
  }

  const currentStep: BrainDecisionStep | null = useMemo(() => {
    if (probeStep) return probeStep;
    const steps = active?.trace?.steps || [];
    return steps[stepIdx] || null;
  }, [active, stepIdx, probeStep]);

  const sortedActions = useMemo(() => {
    if (!currentStep) return [];
    return Object.entries(currentStep.action_probs).sort((a, b) => b[1] - a[1]);
  }, [currentStep]);

  const attnMatrix = useMemo(() => {
    if (!currentStep) return [];
    const heads = currentStep.attention[attnLayer] || [];
    return heads[attnHead] || [];
  }, [currentStep, attnLayer, attnHead]);

  return (
    <div className="space-y-4">
      {error && (
        <div className="rounded border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {error}
        </div>
      )}

      {/* Live Seamless Test & Model Decision Monitor */}
      <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Radio
              className={`h-4 w-4 ${liveRuns?.has_active ? 'text-emerald-400 animate-pulse' : 'text-zinc-400'}`}
            />
            <h2 className="text-sm font-semibold text-zinc-100">
              {liveRuns?.has_active ? 'Live Running Test & Model Thinking' : 'Latest Test & Model Activity'}
            </h2>
            <span className="flex items-center gap-1 rounded bg-emerald-500/10 px-2 py-0.5 text-[10px] text-emerald-300 border border-emerald-500/20">
              <ShieldCheck className="h-3 w-3" /> Read-only tail — zero impact on model or data
            </span>
          </div>

          {liveRuns && (liveRuns.active.length > 0 || liveRuns.recent.length > 0) && (
            <select
              value={displayedLiveRun?.id ?? ''}
              onChange={(e) => setSelectedLiveId(Number(e.target.value))}
              className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-200"
            >
              {[...liveRuns.active, ...liveRuns.recent].map((r) => (
                <option key={r.id} value={r.id}>
                  #{r.id} — {r.title} [{r.status}]
                </option>
              ))}
            </select>
          )}
        </div>

        {!displayedLiveRun ? (
          <div className="rounded border border-dashed border-zinc-800 bg-zinc-950/40 p-4 text-xs text-zinc-400">
            No tests running or recorded yet. Start any experiment in the <strong className="text-zinc-200">Experiments</strong> tab and its live thinking &amp; decision stream will appear here automatically.
          </div>
        ) : (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="font-mono text-zinc-400">#{displayedLiveRun.id}</span>
              <span className="font-medium text-zinc-100">{displayedLiveRun.title}</span>
              <span
                className={`rounded px-2 py-0.5 text-[10px] uppercase font-medium ${
                  displayedLiveRun.status === 'running'
                    ? 'bg-emerald-500/20 text-emerald-300'
                    : displayedLiveRun.status === 'failed'
                      ? 'bg-rose-500/20 text-rose-300'
                      : 'bg-zinc-800 text-zinc-300'
                }`}
              >
                {displayedLiveRun.status}
              </span>
              {displayedLiveRun.model && (
                <span className="rounded bg-sky-500/15 px-2 py-0.5 font-mono text-[11px] text-sky-300">
                  {displayedLiveRun.model}
                </span>
              )}
              {displayedLiveRun.mode && (
                <span className="rounded bg-zinc-800 px-2 py-0.5 font-mono text-[11px] text-zinc-300">
                  {displayedLiveRun.mode}
                </span>
              )}
              {displayedLiveRun.elapsed_s !== null && (
                <span className="ml-auto font-mono text-[11px] text-zinc-400">
                  Elapsed: {displayedLiveRun.elapsed_s}s • {displayedLiveRun.total_lines_scanned} log lines
                </span>
              )}
            </div>

            {displayedLiveRun.hypothesis && (
              <p className="text-xs text-zinc-400">{displayedLiveRun.hypothesis}</p>
            )}

            {Object.keys(displayedLiveRun.metrics).length > 0 && (
              <div className="flex flex-wrap gap-2">
                {Object.entries(displayedLiveRun.metrics).map(([k, v]) => (
                  <div key={k} className="rounded border border-zinc-800 bg-zinc-950/80 px-2.5 py-1 text-[11px] font-mono">
                    <span className="text-zinc-500">{k}: </span>
                    <span className="text-emerald-300">{String(v)}</span>
                  </div>
                ))}
              </div>
            )}

            {displayedLiveRun.events.length > 0 ? (
              <div className="max-h-56 overflow-y-auto space-y-1.5 rounded border border-zinc-800/80 bg-zinc-950/70 p-2.5">
                {displayedLiveRun.events.slice(-15).reverse().map((ev, i) => (
                  <div key={i} className="flex items-start gap-2 text-xs border-b border-zinc-900 pb-1.5 last:border-0 last:pb-0">
                    <span
                      className={`mt-0.5 shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] uppercase ${
                        ev.kind === 'thought'
                          ? 'bg-sky-500/20 text-sky-300'
                          : ev.kind === 'decision'
                            ? 'bg-emerald-500/20 text-emerald-300'
                            : ev.kind === 'error'
                              ? 'bg-rose-500/20 text-rose-300'
                              : 'bg-zinc-800 text-zinc-300'
                      }`}
                    >
                      {ev.label}
                    </span>
                    <span className="text-zinc-200 font-mono text-[11px] break-words">{ev.text}</span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-[11px] text-zinc-500">
                No structured thinking or decision lines in the log yet.
              </div>
            )}

            {displayedLiveRun.raw_tail.length > 0 && (
              <div>
                <button
                  type="button"
                  onClick={() => setShowRawTail((v) => !v)}
                  className="flex items-center gap-1 text-[11px] text-zinc-400 hover:text-zinc-200"
                >
                  <Terminal className="h-3 w-3" />
                  {showRawTail ? 'Hide Live Log Tail' : 'Show Live Log Tail'}
                </button>
                {showRawTail && (
                  <pre className="mt-2 max-h-40 overflow-auto rounded border border-zinc-800 bg-zinc-950 p-2.5 text-[11px] font-mono text-zinc-300 whitespace-pre-wrap">
                    {displayedLiveRun.raw_tail.join('\n')}
                  </pre>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Smoke Test Launcher */}
      <div className="pt-2 border-t border-zinc-800/80">
        <div className="mb-2 flex items-center justify-between text-[11px] text-zinc-500">
          <span className="uppercase tracking-wider font-semibold text-zinc-400">
            Deep PyTorch Brain Inspector (Smoke-Test Model)
          </span>
          <span>Controlled by &ldquo;Recorded Brain Session&rdquo; &amp; Step 1–10 below</span>
        </div>
      </div>
      <form
        onSubmit={runSmokeTest}
        className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Brain className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-semibold text-zinc-100">PyTorch Smoke Test &amp; Layer/Attention Inspector</h2>
          </div>
          <span className="text-[11px] text-zinc-400">
            Spins up a small PyTorch TinyDecisionTransformer &amp; records layer activations, attention heads, and gradient saliency
          </span>
        </div>

        <div className="grid gap-2.5 md:grid-cols-5">
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Smoke test title"
            className="md:col-span-2 rounded border border-zinc-800 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
          />
          <label className="flex items-center justify-between gap-2 rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-400">
            <span>Epochs</span>
            <input
              type="number"
              min={4}
              max={60}
              value={epochs}
              onChange={(e) => setEpochs(Number(e.target.value))}
              className="w-14 bg-transparent text-right font-mono text-zinc-100 focus:outline-none"
            />
          </label>
          <label className="flex items-center justify-between gap-2 rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-400">
            <span>Hidden Dim</span>
            <select
              value={dModel}
              onChange={(e) => setDModel(Number(e.target.value))}
              className="bg-zinc-950 font-mono text-zinc-100 focus:outline-none"
            >
              <option value={16}>16</option>
              <option value={32}>32</option>
              <option value={64}>64</option>
            </select>
          </label>
          <button
            type="submit"
            disabled={running}
            className="flex items-center justify-center gap-1.5 rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {running ? 'Training Brain...' : 'Spin Up & Train'}
          </button>
        </div>

        {sessions.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 pt-1 border-t border-zinc-800/80">
            <span className="text-[11px] text-zinc-400">Recorded Brain Session:</span>
            <select
              value={active?.id ?? ''}
              onChange={(e) => loadSessions(Number(e.target.value))}
              className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-100"
            >
              {sessions.map((s) => (
                <option key={s.id} value={s.id}>
                  #{s.id} — {s.title} ({s.model_name}, acc {(s.final_accuracy * 100).toFixed(0)}%)
                </option>
              ))}
            </select>
            <label className="ml-auto flex items-center gap-1.5 text-[11px] text-zinc-500">
              <span>Seed:</span>
              <input
                type="number"
                value={seed}
                onChange={(e) => setSeed(Number(e.target.value))}
                className="w-16 rounded border border-zinc-800 bg-zinc-950 px-1.5 py-0.5 font-mono text-zinc-300"
              />
            </label>
          </div>
        )}
      </form>

      {!active ? (
        <div className="rounded-lg border border-dashed border-zinc-800 bg-zinc-900/30 p-8 text-center text-xs text-zinc-400">
          No brain smoke-test sessions recorded yet. Click <strong className="text-zinc-200">Spin Up &amp; Train</strong> above to train a small PyTorch agent and inspect its thinking.
        </div>
      ) : (
        <>
          {/* Architecture & Training Curve */}
          <div className="grid gap-4 lg:grid-cols-3">
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
              <div className="flex items-center gap-2 text-xs font-medium text-zinc-200">
                <Cpu className="h-3.5 w-3.5 text-emerald-400" />
                Model Brain Architecture
              </div>
              <div className="grid grid-cols-2 gap-2 text-xs">
                <div className="rounded border border-zinc-800/80 bg-zinc-950/70 p-2">
                  <div className="text-[10px] text-zinc-500">Parameters</div>
                  <div className="font-mono text-sm text-zinc-100">{active.params_count.toLocaleString()}</div>
                </div>
                <div className="rounded border border-zinc-800/80 bg-zinc-950/70 p-2">
                  <div className="text-[10px] text-zinc-500">Eval Accuracy</div>
                  <div className="font-mono text-sm text-emerald-400">{(active.final_accuracy * 100).toFixed(1)}%</div>
                </div>
                <div className="rounded border border-zinc-800/80 bg-zinc-950/70 p-2">
                  <div className="text-[10px] text-zinc-500">Final Loss</div>
                  <div className="font-mono text-sm text-rose-400">{active.final_loss.toFixed(4)}</div>
                </div>
                <div className="rounded border border-zinc-800/80 bg-zinc-950/70 p-2">
                  <div className="text-[10px] text-zinc-500">Avg Entropy</div>
                  <div className="font-mono text-sm text-sky-400">{active.avg_entropy.toFixed(3)}</div>
                </div>
              </div>
              <div className="text-[11px] font-mono text-zinc-400 space-y-1">
                <div>Class: {active.trace.architecture.model_class}</div>
                <div>
                  Layers: {active.trace.architecture.n_layers} • Heads: {active.trace.architecture.n_heads} • d_model:{' '}
                  {active.trace.architecture.d_model}
                </div>
                <div>Device: {active.device}</div>
              </div>
            </div>

            <div className="lg:col-span-2 rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2 text-xs font-medium text-zinc-200">
                  <Activity className="h-3.5 w-3.5 text-sky-400" />
                  Training Brain Dynamics ({active.epochs} epochs)
                </div>
                <span className="text-[11px] text-zinc-500">Loss, Accuracy, Policy Entropy &amp; Gradient Norm</span>
              </div>
              <TrainingCurveSvg points={active.trace.training_curve} />
            </div>
          </div>

          {/* Step Scrubber & Live Scenario Probe */}
          <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Sparkles className="h-3.5 w-3.5 text-amber-400" />
                <span className="text-xs font-medium text-zinc-200">
                  {probeStep ? 'Live Probe Mode (Custom State)' : `Evaluation Step ${stepIdx + 1} of ${active.trace.steps.length}`}
                </span>
              </div>
              <div className="flex items-center gap-1.5">
                {probeStep && (
                  <button
                    type="button"
                    onClick={() => setProbeStep(null)}
                    className="rounded border border-zinc-700 bg-zinc-800 px-2.5 py-1 text-[11px] text-zinc-200 hover:bg-zinc-700"
                  >
                    Back to Episode Steps
                  </button>
                )}
                <button
                  type="button"
                  disabled={stepIdx === 0 && !probeStep}
                  onClick={() => {
                    setProbeStep(null);
                    setStepIdx((i) => Math.max(0, i - 1));
                  }}
                  className="rounded border border-zinc-800 bg-zinc-950 p-1 text-zinc-300 hover:border-zinc-700 disabled:opacity-40"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                </button>
                <div className="flex gap-1 overflow-x-auto">
                  {active.trace.steps.map((st, idx) => (
                    <button
                      key={st.step}
                      type="button"
                      onClick={() => {
                        setProbeStep(null);
                        setStepIdx(idx);
                      }}
                      className={`rounded px-2 py-0.5 font-mono text-[11px] ${
                        !probeStep && stepIdx === idx
                          ? 'bg-emerald-600 text-white'
                          : st.correct
                            ? 'bg-zinc-800 text-zinc-300 hover:bg-zinc-700'
                            : 'bg-rose-500/20 text-rose-300 hover:bg-rose-500/30'
                      }`}
                    >
                      {st.step}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  disabled={stepIdx >= active.trace.steps.length - 1 && !probeStep}
                  onClick={() => {
                    setProbeStep(null);
                    setStepIdx((i) => Math.min(active.trace.steps.length - 1, i + 1));
                  }}
                  className="rounded border border-zinc-800 bg-zinc-950 p-1 text-zinc-300 hover:border-zinc-700 disabled:opacity-40"
                >
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            {/* Live Probe Bar */}
            <div className="flex flex-wrap items-center gap-2 rounded border border-zinc-800/80 bg-zinc-950/60 p-2.5">
              <span className="text-[11px] font-medium text-zinc-400">Live Probe:</span>
              {[
                { val: probeGoal, set: setProbeGoal, opts: GOAL_TOKENS },
                { val: probeHazard, set: setProbeHazard, opts: HAZARD_TOKENS },
                { val: probeEnergy, set: setProbeEnergy, opts: ENERGY_TOKENS },
                { val: probeMemory, set: setProbeMemory, opts: MEMORY_TOKENS },
                { val: probeTool, set: setProbeTool, opts: TOOL_TOKENS },
                { val: probeCtx, set: setProbeCtx, opts: CTX_TOKENS },
              ].map((sel, i) => (
                <select
                  key={i}
                  value={sel.val}
                  onChange={(e) => sel.set(e.target.value)}
                  className="rounded border border-zinc-800 bg-zinc-900 px-2 py-1 font-mono text-[11px] text-zinc-200"
                >
                  {sel.opts.map((o) => (
                    <option key={o} value={o}>
                      {o}
                    </option>
                  ))}
                </select>
              ))}
              <button
                type="button"
                disabled={probing}
                onClick={runLiveProbe}
                className="ml-auto flex items-center gap-1 rounded bg-sky-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-sky-500 disabled:opacity-50"
              >
                <Zap className="h-3 w-3" />
                {probing ? 'Probing...' : 'Probe Brain'}
              </button>
            </div>
          </div>

          {currentStep && (
            <>
              {/* Decision Narrative + Probabilities + Saliency */}
              <div className="grid gap-4 lg:grid-cols-2">
                <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-xs font-semibold text-zinc-200">Decision &amp; Policy Output</h3>
                    <div className="flex items-center gap-2 text-[11px]">
                      <span className="rounded bg-emerald-500/15 px-2 py-0.5 font-mono text-emerald-300">
                        Chosen: {currentStep.chosen_action}
                      </span>
                      {currentStep.target_action && (
                        <span
                          className={`rounded px-2 py-0.5 font-mono ${
                            currentStep.correct
                              ? 'bg-zinc-800 text-zinc-300'
                              : 'bg-rose-500/20 text-rose-300'
                          }`}
                        >
                          Target: {currentStep.target_action}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="rounded border border-emerald-500/20 bg-emerald-500/5 p-3 text-xs text-zinc-200 leading-relaxed">
                    {currentStep.narrative}
                  </div>

                  <div className="grid grid-cols-3 gap-2 text-center text-xs">
                    <div className="rounded border border-zinc-800 bg-zinc-950/70 p-2">
                      <div className="text-[10px] text-zinc-500">Value Estimate</div>
                      <div className="font-mono text-zinc-100">{currentStep.value_estimate.toFixed(3)}</div>
                    </div>
                    <div className="rounded border border-zinc-800 bg-zinc-950/70 p-2">
                      <div className="text-[10px] text-zinc-500">Entropy</div>
                      <div className="font-mono text-sky-400">{currentStep.entropy.toFixed(3)}</div>
                    </div>
                    <div className="rounded border border-zinc-800 bg-zinc-950/70 p-2">
                      <div className="text-[10px] text-zinc-500">Logit Margin</div>
                      <div className="font-mono text-amber-400">+{currentStep.logit_margin.toFixed(2)}</div>
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    {sortedActions.map(([act, prob]) => (
                      <div key={act} className="space-y-0.5">
                        <div className="flex justify-between text-[11px] font-mono">
                          <span className={act === currentStep.chosen_action ? 'text-emerald-400 font-semibold' : 'text-zinc-400'}>
                            {act}
                          </span>
                          <span className="text-zinc-300">
                            {(prob * 100).toFixed(1)}% (logit {currentStep.action_logits[act]?.toFixed(2)})
                          </span>
                        </div>
                        <div className="h-2 w-full overflow-hidden rounded bg-zinc-950">
                          <div
                            className={`h-full transition-all ${
                              act === currentStep.chosen_action ? 'bg-emerald-500' : 'bg-zinc-700'
                            }`}
                            style={{ width: `${Math.max(1, prob * 100)}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Token Saliency + Attention Head Map */}
                <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-4">
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <h3 className="flex items-center gap-1.5 text-xs font-semibold text-zinc-200">
                        <Eye className="h-3.5 w-3.5 text-sky-400" />
                        Input Token Saliency (Gradient Attribution)
                      </h3>
                      <span className="text-[10px] text-zinc-500">Which state tokens drove this choice</span>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      {currentStep.tokens.map((tok, i) => {
                        const sal = currentStep.token_saliency[tok] ?? 0;
                        return (
                          <div key={`${tok}-${i}`} className="rounded border border-zinc-800 bg-zinc-950/80 p-2 space-y-1">
                            <div className="flex items-center justify-between text-[11px] font-mono">
                              <span className="text-zinc-200 truncate">{tok}</span>
                              <span className="text-sky-400">{(sal * 100).toFixed(0)}%</span>
                            </div>
                            <div className="h-1.5 w-full rounded bg-zinc-900">
                              <div
                                className="h-full rounded bg-sky-500"
                                style={{ width: `${Math.max(3, sal * 100)}%` }}
                              />
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>

                  <div className="space-y-2 pt-2 border-t border-zinc-800/80">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-xs font-semibold text-zinc-200">Attention Head Map</h3>
                      <div className="flex items-center gap-1.5 text-[11px]">
                        <select
                          value={attnLayer}
                          onChange={(e) => setAttnLayer(e.target.value as 'layer_0' | 'layer_1')}
                          className="rounded border border-zinc-800 bg-zinc-950 px-2 py-0.5 text-zinc-200"
                        >
                          <option value="layer_0">Layer 0</option>
                          <option value="layer_1">Layer 1</option>
                        </select>
                        <div className="flex gap-1">
                          {[0, 1, 2, 3].map((h) => (
                            <button
                              key={h}
                              type="button"
                              onClick={() => setAttnHead(h)}
                              className={`rounded px-2 py-0.5 font-mono ${
                                attnHead === h ? 'bg-sky-600 text-white' : 'bg-zinc-800 text-zinc-400'
                              }`}
                            >
                              H{h}
                            </button>
                          ))}
                        </div>
                      </div>
                    </div>

                    {attnMatrix.length > 0 && (
                      <div className="overflow-x-auto">
                        <table className="w-full border-collapse text-[10px] font-mono">
                          <thead>
                            <tr>
                              <th className="p-1 text-left text-zinc-500">Q \ K</th>
                              {currentStep.tokens.map((t, idx) => (
                                <th key={idx} className="p-1 text-center text-zinc-400 truncate max-w-[70px]">
                                  {t.split(':')[1] || t}
                                </th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {attnMatrix.map((row, rIdx) => (
                              <tr key={rIdx}>
                                <td className="p-1 text-zinc-400 truncate max-w-[80px]">
                                  {currentStep.tokens[rIdx]?.split(':')[1] || rIdx}
                                </td>
                                {row.map((val, cIdx) => {
                                  const alpha = Math.min(0.9, Math.max(0.06, val));
                                  return (
                                    <td
                                      key={cIdx}
                                      className="p-1 text-center border border-zinc-900 text-zinc-100"
                                      style={{ backgroundColor: `rgba(16, 185, 129, ${alpha})` }}
                                    >
                                      {(val * 100).toFixed(0)}
                                    </td>
                                  );
                                })}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* Layer-by-Layer Neural Activity */}
              <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="flex items-center gap-1.5 text-xs font-semibold text-zinc-200">
                    <Layers className="h-3.5 w-3.5 text-emerald-400" />
                    Layer-by-Layer Neural Activity
                  </h3>
                  <span className="text-[11px] text-zinc-500">
                    Activation distribution, L2 norm &amp; sparsity across every layer
                  </span>
                </div>
                <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
                  {currentStep.layers.map((lyr) => (
                    <div key={lyr.name} className="rounded border border-zinc-800 bg-zinc-950/70 p-3 space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="font-mono text-xs font-medium text-emerald-300">{lyr.name}</span>
                        <span className="text-[10px] font-mono text-zinc-500">
                          sparse {(lyr.sparsity * 100).toFixed(0)}%
                        </span>
                      </div>
                      <div className="grid grid-cols-3 gap-1 text-[10px] font-mono text-zinc-400">
                        <div>μ {lyr.mean.toFixed(2)}</div>
                        <div>σ {lyr.std.toFixed(2)}</div>
                        <div>L2 {lyr.l2_norm.toFixed(1)}</div>
                      </div>
                      <div className="flex h-10 items-end gap-0.5 pt-1">
                        {lyr.histogram.map((bin, idx) => (
                          <div
                            key={idx}
                            className="flex-1 rounded-t bg-emerald-500/70"
                            style={{ height: `${Math.max(8, bin * 100)}%` }}
                          />
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}
