import { Download, ShieldAlert, Sliders, Upload } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from '../api';
import type { WatchdogEvent } from '../types';

export function SystemView() {
  const [mode, setMode] = useState('research');
  const [modes, setModes] = useState<Record<string, { label: string; description: string }>>({});
  const [events, setEvents] = useState<WatchdogEvent[]>([]);
  const [cfHostname, setCfHostname] = useState('');
  const [cfInstalled, setCfInstalled] = useState(false);
  const [cfCmd, setCfCmd] = useState('');
  const [statusMsg, setStatusMsg] = useState('');

  async function load() {
    const [rm, wd, cf] = await Promise.all([
      api<{ mode: string; modes: Record<string, { label: string; description: string }> }>('/api/resource-mode'),
      api<WatchdogEvent[]>('/api/watchdog'),
      api<{ config: { hostname: string }; cloudflared_installed: boolean; tunnel_command: string }>('/api/portability/cloudflare'),
    ]);
    setMode(rm.mode);
    setModes(rm.modes);
    setEvents(wd);
    setCfHostname(cf.config.hostname || '');
    setCfInstalled(cf.cloudflared_installed);
    setCfCmd(cf.tunnel_command);
  }

  useEffect(() => {
    load();
  }, []);

  async function changeMode(next: string) {
    await api('/api/resource-mode', {
      method: 'POST',
      body: JSON.stringify({ mode: next }),
    });
    setMode(next);
    setStatusMsg(`Switched resource mode to ${next}`);
  }

  async function runWatchdog() {
    const res = await api<{ actions: string[]; cpu_temp: number }>('/api/watchdog/check', { method: 'POST' });
    setStatusMsg(`Watchdog check complete (CPU=${res.cpu_temp}°C, actions=${res.actions.length})`);
    await load();
  }

  async function exportBundle() {
    const data = await api<Record<string, unknown>>('/api/portability/export');
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `jivvy-lab-export-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function importBundle(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    const res = await api<{ imported: Record<string, number> }>('/api/portability/import', {
      method: 'POST',
      body: text,
    });
    setStatusMsg(`Imported ${res.imported.research_memory} memory items, ${res.imported.experiments} experiments`);
  }

  async function saveCf() {
    await api('/api/portability/cloudflare', {
      method: 'POST',
      body: JSON.stringify({ hostname: cfHostname, access_aud: '', enabled: Boolean(cfHostname) }),
    });
    setStatusMsg('Saved Cloudflare Tunnel hostname');
  }

  return (
    <div className="space-y-4">
      {statusMsg && (
        <div className="rounded border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
          {statusMsg}
        </div>
      )}

      {/* Resource Management */}
      <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
        <h3 className="flex items-center gap-2 text-sm font-medium text-zinc-200">
          <Sliders className="h-4 w-4 text-emerald-400" /> Resource Mode
        </h3>
        <div className="grid gap-2 sm:grid-cols-5">
          {Object.entries(modes).map(([key, info]) => (
            <button
              key={key}
              onClick={() => changeMode(key)}
              className={`rounded-lg border p-2.5 text-left transition ${
                mode === key
                  ? 'border-emerald-500 bg-emerald-500/10 text-zinc-100'
                  : 'border-zinc-800 bg-zinc-950/60 text-zinc-400 hover:border-zinc-700'
              }`}
            >
              <div className="text-xs font-medium">{info.label}</div>
              <div className="mt-1 text-[10px] leading-snug text-zinc-500">{info.description}</div>
            </button>
          ))}
        </div>
      </div>

      {/* Watchdog */}
      <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="flex items-center gap-2 text-sm font-medium text-zinc-200">
            <ShieldAlert className="h-4 w-4 text-amber-400" /> Watchdog Incidents
          </h3>
          <button
            onClick={runWatchdog}
            className="rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-200 hover:border-zinc-600"
          >
            Run Health Check
          </button>
        </div>
        {events.length === 0 ? (
          <p className="text-xs text-zinc-500">No watchdog incidents recorded.</p>
        ) : (
          <div className="space-y-2">
            {events.map((ev) => (
              <div key={ev.id} className="rounded border border-zinc-800 bg-zinc-950/60 p-2.5 text-xs">
                <div className="flex justify-between">
                  <span className="font-medium text-amber-300">[{ev.severity}] {ev.event_type}</span>
                  <span className="text-[11px] text-zinc-500">{ev.created_at}</span>
                </div>
                <div className="mt-1 text-zinc-300">{ev.message}</div>
                {ev.action_taken && <div className="mt-0.5 text-[11px] font-mono text-zinc-500">Action: {ev.action_taken}</div>}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Mobile PWA + Cloudflare Tunnel & Portability */}
      <div className="grid gap-3 md:grid-cols-2">
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-2.5">
          <h3 className="text-sm font-medium text-zinc-200">Mobile Access (Cloudflare Tunnel + Access)</h3>
          <p className="text-xs text-zinc-400">
            cloudflared: <span className="font-mono text-zinc-200">{cfInstalled ? 'installed' : 'not installed'}</span>
          </p>
          <div className="flex gap-2">
            <input
              value={cfHostname}
              onChange={(e) => setCfHostname(e.target.value)}
              placeholder="lab.yourdomain.com"
              className="flex-1 rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-100"
            />
            <button onClick={saveCf} className="rounded bg-zinc-800 px-3 py-1.5 text-xs text-zinc-200 hover:bg-zinc-700">
              Save
            </button>
          </div>
          <pre className="rounded bg-zinc-950 p-2 text-[11px] font-mono text-zinc-400 overflow-x-auto">{cfCmd}</pre>
        </div>

        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
          <h3 className="text-sm font-medium text-zinc-200">Portability (Proxmox / Backup)</h3>
          <p className="text-xs text-zinc-400">Export or import research memory, experiments, and configuration.</p>
          <div className="flex flex-wrap gap-2">
            <button
              onClick={exportBundle}
              className="flex items-center gap-1.5 rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
            >
              <Download className="h-3.5 w-3.5" /> Export JSON
            </button>
            <label className="flex cursor-pointer items-center gap-1.5 rounded border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-200 hover:border-zinc-600">
              <Upload className="h-3.5 w-3.5" /> Import JSON
              <input type="file" accept="application/json" onChange={importBundle} className="hidden" />
            </label>
          </div>
        </div>
      </div>
    </div>
  );
}
