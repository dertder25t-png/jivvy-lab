import { Activity, BarChart3, Cpu, Flame, HardDrive, RefreshCw, Table2, Unplug, Zap } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from '../api';
import type { Experiment, TelemetrySnapshot } from '../types';
import { PerformanceChart } from './PerformanceChart';

interface Props {
  telemetry: TelemetrySnapshot | null;
  wsConnected: boolean;
}

function parseMetrics(raw: string): Record<string, number> {
  try {
    return JSON.parse(raw || '{}');
  } catch {
    return {};
  }
}

export function DashboardView({ telemetry, wsConnected }: Props) {
  const [hwMsg, setHwMsg] = useState('');
  const [viewMode, setViewMode] = useState<'chart' | 'table' | 'both'>('both');
  const [allExperiments, setAllExperiments] = useState<Experiment[]>([]);

  useEffect(() => {
    api<Experiment[]>('/api/experiments')
      .then(setAllExperiments)
      .catch((e) => setHwMsg(`Could not load experiments: ${e instanceof Error ? e.message : String(e)}`));
  }, [telemetry?.recent_completed?.length]);

  if (!telemetry) {
    return (
      <div role="status" className="text-sm text-zinc-400">
        Connecting to hardware telemetry...
        {!wsConnected && <span className="block text-xs text-amber-300 mt-1">No data yet. If this persists, the backend (port 8420) may be down.</span>}
        {hwMsg && <span className="block text-xs text-rose-300 mt-1">{hwMsg}</span>}
      </div>
    );
  }

  const latest = telemetry.recent_completed[0];
  const latestMetrics = latest ? parseMetrics(latest.metrics_json) : {};
  const cpuTemp = Math.max(
    telemetry.temps.coretemp ?? 0,
    telemetry.temps.k10temp ?? 0,
    telemetry.temps.acpitz ?? 0
  );
  const gpuTemp = telemetry.temps.amdgpu ?? 0;

  async function handleEgpuAction(action: 'recover' | 'unplug') {
    setHwMsg('');
    try {
      const res = await api<{ output: string }>(`/api/hardware/egpu-${action}`, { method: 'POST' });
      setHwMsg(res.output || `${action} complete`);
    } catch (e) {
      setHwMsg(String(e));
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs text-zinc-400">
          <span className={`inline-block h-2 w-2 rounded-full ${wsConnected ? 'bg-emerald-400' : 'bg-amber-400'}`} />
          <span>{wsConnected ? 'Live WebSocket' : 'Polling'}</span>
          <span className="text-zinc-600">•</span>
          <span>Mode: <strong className="text-zinc-200 uppercase">{telemetry.resource_mode}</strong></span>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => handleEgpuAction('recover')}
            className="flex items-center gap-1.5 rounded border border-zinc-800 bg-zinc-900 px-2.5 py-1 text-xs text-zinc-300 hover:border-zinc-700 hover:text-white"
          >
            <RefreshCw className="h-3.5 w-3.5" /> eGPU Recover
          </button>
          <button
            onClick={() => handleEgpuAction('unplug')}
            className="flex items-center gap-1.5 rounded border border-zinc-800 bg-zinc-900 px-2.5 py-1 text-xs text-zinc-300 hover:border-zinc-700 hover:text-white"
          >
            <Unplug className="h-3.5 w-3.5" /> Safe Unplug
          </button>
        </div>
      </div>

      {hwMsg && (
        <div className="rounded border border-zinc-800 bg-zinc-900/70 px-3 py-2 text-xs text-zinc-300 font-mono">
          {hwMsg}
        </div>
      )}

      {/* Primary KPI Grid */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3.5">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>Tokens / sec</span>
            <Zap className="h-3.5 w-3.5 text-emerald-400" />
          </div>
          <div className="mt-1.5 text-2xl font-semibold tabular-nums">
            {latestMetrics.tokens_per_sec ?? '—'}
          </div>
          <div className="mt-1 text-[11px] text-zinc-500 truncate">
            {latest ? `Exp #${latest.id}: ${latest.title}` : 'No completed runs'}
          </div>
        </div>

        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3.5">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>Accuracy / Latency</span>
            <Activity className="h-3.5 w-3.5 text-sky-400" />
          </div>
          <div className="mt-1.5 text-2xl font-semibold tabular-nums">
            {(latestMetrics.accuracy ?? latestMetrics.pass_rate) !== undefined
              ? `${((latestMetrics.accuracy ?? latestMetrics.pass_rate) * 100).toFixed(1)}%`
              : '—'}
          </div>
          <div className="mt-1 text-[11px] text-zinc-500 tabular-nums">
            {latestMetrics.latency_ms !== undefined
              ? `${latestMetrics.latency_ms} ms/iter`
              : latestMetrics.avg_seconds !== undefined
              ? `${latestMetrics.avg_seconds.toFixed(1)} s/task`
              : 'Awaiting benchmark'}
          </div>
        </div>

        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3.5">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>RAM Usage</span>
            <HardDrive className="h-3.5 w-3.5 text-violet-400" />
          </div>
          <div className="mt-1.5 text-2xl font-semibold tabular-nums">
            {telemetry.ram.percent}%
          </div>
          <div className="mt-1 text-[11px] text-zinc-500 tabular-nums">
            {(telemetry.ram.used_mb / 1024).toFixed(1)} / {(telemetry.ram.total_mb / 1024).toFixed(1)} GB
          </div>
        </div>

        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3.5">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>Thermals & CPU</span>
            <Flame className="h-3.5 w-3.5 text-amber-400" />
          </div>
          <div className="mt-1.5 text-2xl font-semibold tabular-nums">
            {cpuTemp > 0 ? `${cpuTemp}°C` : '—'}
          </div>
          <div className="mt-1 text-[11px] text-zinc-500 tabular-nums">
            CPU {telemetry.cpu.percent_est}% ({telemetry.cpu.cores}c) {gpuTemp > 0 ? `• GPU ${gpuTemp}°C` : ''}{telemetry.temps.amdgpu_junction ? ` (hot spot ${telemetry.temps.amdgpu_junction}°C, VRAM ${telemetry.temps.amdgpu_mem ?? '—'}°C)` : ''}
          </div>
        </div>
      </div>

      {/* eGPU + Active Experiments */}
      <div className="grid gap-3 md:grid-cols-2">
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
          <div className="flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-sm font-medium text-zinc-200">
              <Cpu className="h-4 w-4 text-zinc-400" /> AMD eGPU Status
            </h3>
            <span
              className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                telemetry.egpu.bound
                  ? 'bg-emerald-500/15 text-emerald-400'
                  : telemetry.egpu.present
                  ? 'bg-amber-500/15 text-amber-400'
                  : 'bg-zinc-800 text-zinc-400'
              }`}
            >
              {telemetry.egpu.status}
            </span>
          </div>
          <div className="mt-3 space-y-1.5 text-xs text-zinc-400">
            <div className="flex justify-between">
              <span>PCI Address</span>
              <span className="font-mono text-zinc-200">{telemetry.egpu.pci_addr || 'Not connected'}</span>
            </div>
            <div className="flex justify-between">
              <span>VRAM</span>
              <span className="font-mono text-zinc-200">
                {telemetry.egpu.vram_total_mb > 0
                  ? `${telemetry.egpu.vram_used_mb} / ${telemetry.egpu.vram_total_mb} MB (${telemetry.egpu.vram_percent}%)`
                  : '0 MB (iGPU active)'}
              </span>
            </div>
            <div className="flex justify-between">
              <span>GPU Busy</span>
              <span className="font-mono text-zinc-200">
                {telemetry.egpu.gpu_busy_percent !== null ? `${telemetry.egpu.gpu_busy_percent}%` : '—'}
              </span>
            </div>
          </div>
        </div>

        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
          <h3 className="text-sm font-medium text-zinc-200">Active Experiments</h3>
          {telemetry.active_experiments.length === 0 ? (
            <p className="mt-3 text-xs text-zinc-500">Idle — zero GPU/cloud token overhead.</p>
          ) : (
            <ul className="mt-2 space-y-2">
              {telemetry.active_experiments.map((exp) => (
                <li key={exp.id} className="flex items-center justify-between rounded border border-zinc-800 bg-zinc-950/60 px-3 py-2 text-xs">
                  <span className="truncate font-medium text-zinc-200">#{exp.id} {exp.title}</span>
                  <span className="ml-2 rounded bg-emerald-500/15 px-2 py-0.5 text-[11px] text-emerald-400">
                    {exp.status}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* Performance Comparison Chart / Table */}
      <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-medium text-zinc-200">Past Tests & Benchmark History</h3>
          <div className="flex rounded border border-zinc-800 bg-zinc-950 p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setViewMode('chart')}
              className={`flex items-center gap-1 rounded px-2 py-1 transition ${
                viewMode === 'chart' ? 'bg-zinc-800 text-zinc-100' : 'text-zinc-400 hover:text-zinc-200'
              }`}
            >
              <BarChart3 className="h-3 w-3" /> Chart
            </button>
            <button
              type="button"
              onClick={() => setViewMode('table')}
              className={`flex items-center gap-1 rounded px-2 py-1 transition ${
                viewMode === 'table' ? 'bg-zinc-800 text-zinc-100' : 'text-zinc-400 hover:text-zinc-200'
              }`}
            >
              <Table2 className="h-3 w-3" /> Table
            </button>
            <button
              type="button"
              onClick={() => setViewMode('both')}
              className={`rounded px-2 py-1 transition ${
                viewMode === 'both' ? 'bg-zinc-800 text-zinc-100' : 'text-zinc-400 hover:text-zinc-200'
              }`}
            >
              Both
            </button>
          </div>
        </div>

        {(viewMode === 'chart' || viewMode === 'both') && (
          <PerformanceChart experiments={allExperiments} />
        )}

        {(viewMode === 'table' || viewMode === 'both') && (
          telemetry.recent_completed.length === 0 ? (
            <p className="mt-2 text-xs text-zinc-500">Queue and run an experiment to populate performance comparisons.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-zinc-800 text-zinc-400">
                  <tr>
                    <th className="pb-2 pr-3">ID</th>
                    <th className="pb-2 pr-3">Experiment</th>
                    <th className="pb-2 pr-3">Tokens/s</th>
                    <th className="pb-2 pr-3">Accuracy</th>
                    <th className="pb-2">Latency</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/60">
                  {telemetry.recent_completed.map((exp) => {
                    const m = parseMetrics(exp.metrics_json);
                    const acc = m.accuracy ?? m.pass_rate;
                    const lat =
                      m.latency_ms !== undefined
                        ? `${m.latency_ms} ms`
                        : m.avg_seconds !== undefined
                        ? `${m.avg_seconds.toFixed(1)} s/task`
                        : '—';
                    return (
                      <tr key={exp.id} className="text-zinc-300">
                        <td className="py-2 pr-3 font-mono text-zinc-500">#{exp.id}</td>
                        <td className="py-2 pr-3 font-medium">{exp.title}</td>
                        <td className="py-2 pr-3 font-mono text-emerald-400">{m.tokens_per_sec ?? '—'}</td>
                        <td className="py-2 pr-3 font-mono">
                          {acc !== undefined ? `${(acc * 100).toFixed(1)}%` : '—'}
                        </td>
                        <td className="py-2 font-mono">{lat}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )
        )}
      </div>
    </div>
  );
}
