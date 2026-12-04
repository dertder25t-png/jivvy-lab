import { Activity, Cpu, Flame, HardDrive, RefreshCw, Unplug, Zap } from 'lucide-react';
import { useState } from 'react';
import { api } from '../api';
import type { TelemetrySnapshot } from '../types';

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

  if (!telemetry) {
    return <div className="text-sm text-zinc-400">Connecting to hardware telemetry...</div>;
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
            {latestMetrics.accuracy !== undefined ? `${(latestMetrics.accuracy * 100).toFixed(1)}%` : '—'}
          </div>
          <div className="mt-1 text-[11px] text-zinc-500 tabular-nums">
            {latestMetrics.latency_ms !== undefined ? `${latestMetrics.latency_ms} ms/iter` : 'Awaiting benchmark'}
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
            CPU {telemetry.cpu.percent_est}% ({telemetry.cpu.cores}c) {gpuTemp > 0 ? `• GPU ${gpuTemp}°C` : ''}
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

      {/* Performance Comparison Table */}
      <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
        <h3 className="text-sm font-medium text-zinc-200">Recent Completed Benchmarks</h3>
        {telemetry.recent_completed.length === 0 ? (
          <p className="mt-2 text-xs text-zinc-500">Queue and run an experiment to populate performance comparisons.</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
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
                  return (
                    <tr key={exp.id} className="text-zinc-300">
                      <td className="py-2 pr-3 font-mono text-zinc-500">#{exp.id}</td>
                      <td className="py-2 pr-3 font-medium">{exp.title}</td>
                      <td className="py-2 pr-3 font-mono text-emerald-400">{m.tokens_per_sec ?? '—'}</td>
                      <td className="py-2 pr-3 font-mono">
                        {m.accuracy !== undefined ? `${(m.accuracy * 100).toFixed(2)}%` : '—'}
                      </td>
                      <td className="py-2 font-mono">{m.latency_ms !== undefined ? `${m.latency_ms} ms` : '—'}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
