import {
  Activity,
  Bot,
  Cpu,
  FlaskConical,
  GitCommitHorizontal,
  Pause,
  Play,
  RefreshCw,
  ShieldCheck,
  Square,
  X,
} from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { api } from '../../api';
import type { AgentConfig, Experiment, GitCommit, TelemetrySnapshot } from '../../types';
import type { ActiveChatJob } from './types';

interface ActivitySidebarProps {
  telemetry: TelemetrySnapshot | null;
  wsConnected: boolean;
  agentConfigs: AgentConfig[];
  activeJobs: ActiveChatJob[];
  onCancelJob: (jobId: string) => void;
  onSelectSession: (sessionId: string) => void;
  onCloseMobile?: () => void;
}

export function ActivitySidebar({
  telemetry,
  wsConnected,
  agentConfigs,
  activeJobs,
  onCancelJob,
  onSelectSession,
  onCloseMobile,
}: ActivitySidebarProps) {
  const [experiments, setExperiments] = useState<Experiment[]>([]);
  const [commits, setCommits] = useState<GitCommit[]>([]);
  const [loading, setLoading] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const [exps, hist] = await Promise.all([
        api<Experiment[]>('/api/experiments').catch(() => []),
        api<GitCommit[]>('/api/git/history?limit=6').catch(() => []),
      ]);
      setExperiments(exps.slice(0, 5));
      setCommits(hist.slice(0, 6));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    const id = window.setInterval(refresh, 12000);
    return () => clearInterval(id);
  }, [refresh]);

  async function expAction(expId: number, action: 'approve' | 'start' | 'pause' | 'resume' | 'cancel') {
    const body = action === 'approve' ? JSON.stringify({ approved_by: 'operator' }) : undefined;
    await api(`/api/experiments/${expId}/${action}`, { method: 'POST', body }).catch(() => {});
    refresh();
  }

  return (
    <div className="flex h-full flex-col bg-zinc-950/90 border-l border-zinc-800/80">
      <div className="flex items-center justify-between px-3 py-2.5 border-b border-zinc-800/80">
        <div className="flex items-center gap-2">
          <Activity className="h-3.5 w-3.5 text-emerald-400" />
          <span className="text-xs font-semibold text-zinc-200">Live Activity</span>
          <span
            className={`h-1.5 w-1.5 rounded-full ${wsConnected ? 'bg-emerald-400' : 'bg-zinc-600'}`}
            title={wsConnected ? 'Live telemetry connected' : 'Telemetry polling'}
          />
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={refresh}
            className="rounded p-1 text-zinc-500 hover:bg-zinc-900 hover:text-zinc-200"
            title="Refresh activity"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? 'animate-spin' : ''}`} />
          </button>
          {onCloseMobile && (
            <button
              type="button"
              onClick={onCloseMobile}
              className="rounded p-1 text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200 lg:hidden"
              aria-label="Close activity panel"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-3 space-y-4">
        {/* Agent Status */}
        <section className="space-y-2">
          <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
            <span className="flex items-center gap-1.5">
              <Bot className="h-3 w-3" /> Agents
            </span>
            <span>{activeJobs.length} active</span>
          </div>

          {activeJobs.length > 0 && (
            <div className="space-y-1.5">
              {activeJobs.map((job) => (
                <div
                  key={job.job_id}
                  className="rounded-md border border-emerald-500/30 bg-emerald-500/5 p-2 text-[11px]"
                >
                  <div className="flex items-center justify-between gap-1">
                    <button
                      type="button"
                      onClick={() => onSelectSession(job.session_id)}
                      className="flex items-center gap-1.5 font-medium text-emerald-300 hover:underline truncate"
                    >
                      <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse shrink-0" />
                      <span className="uppercase">{job.agent}</span>
                      <span className="text-zinc-400 font-normal truncate">({job.session_id})</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => onCancelJob(job.job_id)}
                      className="rounded p-0.5 text-rose-400 hover:bg-rose-500/10"
                      title="Stop job"
                    >
                      <Square className="h-2.5 w-2.5 fill-current" />
                    </button>
                  </div>
                  <div className="mt-0.5 flex items-center justify-between text-[10px] text-zinc-500 font-mono">
                    <span className="truncate">{job.role}</span>
                    <span>
                      {job.elapsed_s.toFixed(0)}s
                      {typeof job.idle_s === 'number' && job.idle_s >= 10 ? ` · idle ${job.idle_s.toFixed(0)}s` : ''}
                    </span>
                  </div>
                  {job.last_action && (
                    <div className="mt-1 truncate text-[10px] text-zinc-400 font-mono" title={job.last_action}>
                      {job.last_action}
                    </div>
                  )}
                  {job.stalled && (
                    <div className="mt-1 rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300">
                      No output for {Math.round(job.idle_s || 0)}s — may be stalled
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          <div className="space-y-1.5">
            {agentConfigs.map((cfg) => {
              const pct = cfg.token_budget_daily
                ? Math.min(100, Math.round((cfg.tokens_used_today / cfg.token_budget_daily) * 100))
                : 0;
              return (
                <div
                  key={cfg.agent}
                  className="rounded-md border border-zinc-800/80 bg-zinc-900/40 px-2.5 py-1.5"
                >
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="font-medium uppercase text-zinc-200">{cfg.agent}</span>
                    <span className="font-mono text-[10px] text-zinc-500">
                      {cfg.permission_mode} · {pct}%
                    </span>
                  </div>
                  <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-zinc-800">
                    <div
                      className={`h-full rounded-full ${
                        pct > 85 ? 'bg-rose-500' : pct > 60 ? 'bg-amber-400' : 'bg-emerald-500/80'
                      }`}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* Hardware */}
        <section className="space-y-2">
          <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
            <span className="flex items-center gap-1.5">
              <Cpu className="h-3 w-3" /> Hardware
            </span>
            {telemetry && <span className="font-mono">{telemetry.resource_mode}</span>}
          </div>

          {telemetry ? (
            <div className="rounded-md border border-zinc-800/80 bg-zinc-900/40 p-2.5 space-y-2 text-[11px]">
              <div className="flex items-center justify-between">
                <span className="text-zinc-400">RAM</span>
                <span className="font-mono text-zinc-200">
                  {Math.round(telemetry.ram.used_mb / 1024)}/{Math.round(telemetry.ram.total_mb / 1024)} GB ({telemetry.ram.percent}%)
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-zinc-400">CPU ({telemetry.cpu.cores}c)</span>
                <span className="font-mono text-zinc-200">
                  {telemetry.cpu.percent_est.toFixed(0)}% · load {telemetry.cpu.load_1m.toFixed(2)}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-zinc-400">eGPU</span>
                <span className="font-mono text-zinc-200">
                  {telemetry.egpu.bound
                    ? `Active (${telemetry.egpu.vram_used_mb}/${telemetry.egpu.vram_total_mb} MB)`
                    : telemetry.egpu.status}
                </span>
              </div>
            </div>
          ) : (
            <div className="text-[11px] text-zinc-500">Waiting for telemetry...</div>
          )}
        </section>

        {/* Experiments */}
        <section className="space-y-2">
          <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
            <span className="flex items-center gap-1.5">
              <FlaskConical className="h-3 w-3" /> Experiments
            </span>
            <span>{telemetry?.active_experiments?.length || 0} running</span>
          </div>

          {experiments.length === 0 ? (
            <div className="text-[11px] text-zinc-500">No experiments queued.</div>
          ) : (
            <div className="space-y-1.5">
              {experiments.map((exp) => (
                <div
                  key={exp.id}
                  className="rounded-md border border-zinc-800/80 bg-zinc-900/40 p-2 text-[11px] space-y-1"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-medium text-zinc-200">{exp.title}</span>
                    <span
                      className={`shrink-0 rounded px-1.5 py-0.5 text-[9px] font-mono uppercase ${
                        exp.status === 'running'
                          ? 'bg-emerald-500/20 text-emerald-300'
                          : exp.status === 'completed'
                            ? 'bg-zinc-800 text-zinc-300'
                            : exp.status === 'failed'
                              ? 'bg-rose-500/20 text-rose-300'
                              : 'bg-amber-500/15 text-amber-300'
                      }`}
                    >
                      {exp.status}
                    </span>
                  </div>
                  <div className="flex items-center justify-between text-[10px] text-zinc-500">
                    <span className="font-mono">#{exp.id}</span>
                    <div className="flex items-center gap-1">
                      {exp.status === 'draft' && (
                        <button
                          type="button"
                          onClick={() => expAction(exp.id, 'approve')}
                          className="inline-flex items-center gap-0.5 rounded bg-zinc-800 px-1.5 py-0.5 text-zinc-200 hover:bg-zinc-700"
                          title="Approve & Lock"
                        >
                          <ShieldCheck className="h-2.5 w-2.5 text-emerald-400" /> Approve
                        </button>
                      )}
                      {exp.status === 'approved' && (
                        <button
                          type="button"
                          onClick={() => expAction(exp.id, 'start')}
                          className="inline-flex items-center gap-0.5 rounded bg-emerald-600/80 px-1.5 py-0.5 text-white hover:bg-emerald-500"
                        >
                          <Play className="h-2.5 w-2.5" /> Start
                        </button>
                      )}
                      {exp.status === 'running' && (
                        <>
                          <button
                            type="button"
                            onClick={() => expAction(exp.id, 'pause')}
                            className="rounded bg-zinc-800 p-0.5 text-zinc-300 hover:bg-zinc-700"
                            title="Pause"
                          >
                            <Pause className="h-2.5 w-2.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => expAction(exp.id, 'cancel')}
                            className="rounded bg-zinc-800 p-0.5 text-rose-400 hover:bg-zinc-700"
                            title="Cancel"
                          >
                            <Square className="h-2.5 w-2.5" />
                          </button>
                        </>
                      )}
                      {exp.status === 'paused' && (
                        <button
                          type="button"
                          onClick={() => expAction(exp.id, 'resume')}
                          className="inline-flex items-center gap-0.5 rounded bg-zinc-800 px-1.5 py-0.5 text-zinc-200 hover:bg-zinc-700"
                        >
                          <Play className="h-2.5 w-2.5" /> Resume
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Recent Changes */}
        <section className="space-y-2">
          <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
            <GitCommitHorizontal className="h-3 w-3" /> Recent Changes
          </div>

          {commits.length === 0 ? (
            <div className="text-[11px] text-zinc-500">No recent commits.</div>
          ) : (
            <div className="space-y-1.5">
              {commits.map((c) => (
                <div
                  key={c.hash}
                  className="rounded-md border border-zinc-800/80 bg-zinc-900/30 px-2.5 py-1.5 text-[11px]"
                >
                  <div className="truncate text-zinc-200">{c.subject}</div>
                  <div className="mt-0.5 flex items-center justify-between font-mono text-[10px] text-zinc-500">
                    <span>{c.hash}</span>
                    <span>{c.author}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
