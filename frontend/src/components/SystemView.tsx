import { Bell, Copy, Download, ExternalLink, FileSpreadsheet, FileText, Globe, Package, ShieldAlert, ShieldCheck, Sliders, Square, Upload } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api, downloadFile } from '../api';
import type { WatchdogEvent } from '../types';

interface CloudflareState {
  config: { hostname: string };
  cloudflared_installed: boolean;
  tunnel_command: string;
  install_command: string;
  quick_tunnel_running: boolean;
  quick_tunnel_url: string;
}

interface NtfyState { server: string; topic: string; enabled: boolean; app_url: string; subscribe_url: string }
interface SecurityState {
  remote_access_configured: boolean; hostname: string; team_domain: string;
  allowed_emails: string[]; quick_tunnel_disabled: boolean; cors: string;
}

export function SystemView() {
  const [mode, setMode] = useState('research');
  const [modes, setModes] = useState<Record<string, { label: string; description: string }>>({});
  const [events, setEvents] = useState<WatchdogEvent[]>([]);
  const [cfHostname, setCfHostname] = useState('');
  const [cfInstalled, setCfInstalled] = useState(false);
  const [cfCmd, setCfCmd] = useState('');
  const [cfInstallCmd, setCfInstallCmd] = useState('');
  const [tunnelRunning, setTunnelRunning] = useState(false);
  const [tunnelUrl, setTunnelUrl] = useState('');
  const [tunnelBusy, setTunnelBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState('');
  const [ntfy, setNtfy] = useState<NtfyState | null>(null);
  const [ntfyAppUrl, setNtfyAppUrl] = useState('');
  const [ntfyMsg, setNtfyMsg] = useState('');
  const [sec, setSec] = useState<SecurityState | null>(null);
  const [liveStats, setLiveStats] = useState<{
    cpuPct: number;
    ramPct: number;
    vramPct: number;
    activeExps: number;
    sseOk: boolean;
  } | null>(null);

  async function load() {
    const [rm, wd, cf] = await Promise.all([
      api<{ mode: string; modes: Record<string, { label: string; description: string }> }>('/api/resource-mode'),
      api<WatchdogEvent[]>('/api/watchdog'),
      api<CloudflareState>('/api/portability/cloudflare'),
    ]);
    setMode(rm.mode);
    setModes(rm.modes);
    setEvents(wd);
    setCfHostname(cf.config.hostname || '');
    setCfInstalled(cf.cloudflared_installed);
    setCfCmd(cf.tunnel_command);
    setCfInstallCmd(cf.install_command || '');
    setTunnelRunning(Boolean(cf.quick_tunnel_running));
    setTunnelUrl(cf.quick_tunnel_url || '');
  }

  useEffect(() => {
    load();
    loadNtfy();
    const es = new EventSource('/api/telemetry/sse?interval_ms=400');
    es.addEventListener('telemetry', (ev) => {
      try {
        const data = JSON.parse((ev as MessageEvent).data);
        setLiveStats({
          cpuPct: Number(data.cpu?.percent_est ?? 0),
          ramPct: Number(data.ram?.percent ?? 0),
          vramPct: Number(data.egpu?.vram_percent ?? 0),
          activeExps: Array.isArray(data.active_experiments) ? data.active_experiments.length : 0,
          sseOk: true,
        });
      } catch {
        // ignore
      }
    });
    es.onerror = () => {
      setLiveStats((prev) => (prev ? { ...prev, sseOk: false } : null));
    };
    return () => es.close();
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

  async function toggleQuickTunnel() {
    setTunnelBusy(true);
    setStatusMsg('');
    try {
      const endpoint = tunnelRunning
        ? '/api/portability/cloudflare/quick-tunnel/stop'
        : '/api/portability/cloudflare/quick-tunnel/start';
      const res = await api<{ running: boolean; url: string }>(endpoint, { method: 'POST' });
      setTunnelRunning(res.running);
      setTunnelUrl(res.url || '');
      setStatusMsg(res.running ? `Quick Tunnel active: ${res.url || 'starting...'}` : 'Quick Tunnel stopped');
    } catch (err) {
      setStatusMsg(String(err));
    } finally {
      setTunnelBusy(false);
    }
  }

  async function loadNtfy() {
    try {
      const n = await api<NtfyState>('/api/notify/settings');
      setNtfy(n);
      setNtfyAppUrl(n.app_url || '');
    } catch (e) {
      setNtfyMsg(e instanceof Error ? e.message : String(e));
    }
    try {
      setSec(await api<SecurityState>('/api/security/status'));
    } catch {
      setSec(null);
    }
  }

  async function ntfyPost(body: Record<string, unknown>) {
    try {
      const n = await api<NtfyState>('/api/notify/settings', { method: 'POST', body: JSON.stringify(body) });
      setNtfy(n);
      setNtfyAppUrl(n.app_url || '');
      return true;
    } catch (e) {
      setNtfyMsg(e instanceof Error ? e.message : String(e));
      return false;
    }
  }

  async function ntfyTest() {
    setNtfyMsg('Sending...');
    try {
      const r = await api<{ sent: boolean }>('/api/notify/test', { method: 'POST' });
      setNtfyMsg(r.sent ? 'Test alert sent. Check your phone.' : 'Not sent (is it enabled and is the phone subscribed?).');
    } catch (e) {
      setNtfyMsg(e instanceof Error ? e.message : String(e));
    }
  }

  async function ntfyNewTopic() {
    if (!window.confirm('Create a new secret topic? Your phone must re-subscribe to the new topic.')) return;
    if (await ntfyPost({ regenerate_topic: true })) setNtfyMsg('New topic created. Re-subscribe on your phone.');
  }

  function copyText(text: string, label: string) {
    navigator.clipboard?.writeText(text);
    setStatusMsg(`Copied ${label}`);
  }

  return (
    <div className="space-y-4">
      {statusMsg && (
        <div className="rounded border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
          {statusMsg}
        </div>
      )}

      {liveStats && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-900/60 px-3 py-2 text-[11px] font-mono text-zinc-300">
          <span className="flex items-center gap-1.5">
            <span className={`h-2 w-2 rounded-full ${liveStats.sseOk ? 'bg-emerald-400' : 'bg-amber-400'}`} />
            SSE Telemetry
          </span>
          <div className="flex flex-wrap items-center gap-3 text-zinc-400">
            <span>CPU {liveStats.cpuPct.toFixed(0)}%</span>
            <span>RAM {liveStats.ramPct.toFixed(0)}%</span>
            <span>VRAM {liveStats.vramPct.toFixed(0)}%</span>
            <span>Active Runs: {liveStats.activeExps}</span>
          </div>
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

      <div className="grid gap-3 md:grid-cols-2">
        <div className="space-y-3 rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
          <h3 className="flex items-center gap-2 text-sm font-medium text-zinc-200">
            <Bell className="h-4 w-4 text-amber-400" /> Phone alerts (ntfy)
          </h3>
          {ntfy ? (
            <ol className="list-decimal list-inside space-y-2 text-xs text-zinc-400">
              <li>
                Install the ntfy app:{' '}
                <a href="https://ntfy.sh/app" target="_blank" rel="noreferrer" className="text-sky-400 underline">ntfy.sh/app</a>
              </li>
              <li>
                Subscribe to this topic:
                <div className="mt-1 break-all rounded bg-zinc-950 p-2 font-mono text-[11px] text-zinc-300">{ntfy.subscribe_url}</div>
                <div className="mt-1 flex flex-wrap gap-2">
                  <button onClick={() => copyText(ntfy.subscribe_url, 'subscribe link')} className="flex items-center gap-1 rounded bg-zinc-800 px-2.5 py-1 text-xs text-zinc-200 hover:bg-zinc-700">
                    <Copy className="h-3 w-3" /> Copy
                  </button>
                  <a href={ntfy.subscribe_url} target="_blank" rel="noreferrer" className="flex items-center gap-1 rounded bg-zinc-800 px-2.5 py-1 text-xs text-zinc-200 hover:bg-zinc-700">
                    <ExternalLink className="h-3 w-3" /> Open link
                  </a>
                </div>
              </li>
              <li>
                <label className="inline-flex items-center gap-2 text-zinc-200">
                  <input type="checkbox" checked={ntfy.enabled} onChange={(e) => ntfyPost({ enabled: e.target.checked })} />
                  Enabled
                </label>
              </li>
              <li>
                <button onClick={ntfyTest} className="rounded bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-500">
                  Send test alert
                </button>
                {ntfyMsg && <span className="ml-2 text-zinc-300">{ntfyMsg}</span>}
              </li>
            </ol>
          ) : (
            <p className="text-xs text-zinc-500">{ntfyMsg || 'Loading...'}</p>
          )}
          {ntfy && (
            <div className="space-y-2">
              <label className="block space-y-0.5 text-xs text-zinc-300">
                App link (tapping an alert opens this)
                <div className="flex gap-2">
                  <input
                    value={ntfyAppUrl}
                    onChange={(e) => setNtfyAppUrl(e.target.value)}
                    placeholder="https://ai-dev.jivvy.org"
                    className="min-w-0 flex-1 rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs text-zinc-200"
                  />
                  <button onClick={() => ntfyPost({ app_url: ntfyAppUrl })} className="rounded bg-zinc-800 px-3 py-1 text-xs text-zinc-200 hover:bg-zinc-700">Save</button>
                </div>
              </label>
              <button onClick={ntfyNewTopic} className="rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-200 hover:border-zinc-600">
                New secret topic
              </button>
            </div>
          )}
          <p className="text-[10px] text-zinc-500">
            Alerts go through ntfy.sh, so they only say that something needs attention, never commands or details. Treat the topic like a password.
          </p>
        </div>

        <div className="space-y-3 rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
          <h3 className="flex items-center gap-2 text-sm font-medium text-zinc-200">
            <ShieldCheck className="h-4 w-4 text-emerald-400" /> Remote access security
          </h3>
          {sec ? (
            <div className="space-y-2 text-xs">
              {sec.remote_access_configured ? (
                <div className="rounded border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-emerald-300">
                  Protected by Cloudflare Access
                  <div className="break-all font-mono text-[11px] text-emerald-200/80">{sec.hostname}</div>
                  {sec.allowed_emails.length > 0 && (
                    <div className="break-all text-[11px] text-emerald-200/80">Allowed: {sec.allowed_emails.join(', ')}</div>
                  )}
                </div>
              ) : (
                <div className="rounded border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-rose-300">
                  Remote access locked (not configured)
                </div>
              )}
              <div className={sec.quick_tunnel_disabled ? 'text-emerald-400' : 'text-amber-300'}>
                Quick tunnel: {sec.quick_tunnel_disabled ? 'disabled' : 'enabled'}
              </div>
              <div className="text-zinc-400">Only this app can call the lab (cross-site requests blocked)</div>
            </div>
          ) : (
            <p className="text-xs text-zinc-500">Status unavailable.</p>
          )}
        </div>
      </div>

      {/* Mobile PWA + Cloudflare Tunnel & Portability */}
      <div className="grid gap-3 md:grid-cols-2">
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-medium text-zinc-200">
              <Globe className="h-4 w-4 text-sky-400" /> Remote & Mobile Access (Cloudflare)
            </h3>
            <span
              className={`rounded px-2 py-0.5 text-[11px] font-mono ${
                cfInstalled ? 'bg-emerald-500/15 text-emerald-400' : 'bg-amber-500/15 text-amber-300'
              }`}
            >
              cloudflared: {cfInstalled ? 'installed' : 'not installed'}
            </span>
          </div>

          {/* Option A: One-click Quick Tunnel */}
          <div className="rounded border border-zinc-800 bg-zinc-950/60 p-3 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-xs font-medium text-zinc-200">Option A: Quick Tunnel (disabled)</div>
                <div className="text-[11px] text-zinc-500">
                  Quick tunnels are disabled because they had no login. Use your protected hostname instead
                  {(sec?.hostname || cfHostname) && (
                    <>
                      :{' '}
                      <a href={`https://${sec?.hostname || cfHostname}`} target="_blank" rel="noreferrer" className="text-sky-400 underline">
                        {sec?.hostname || cfHostname}
                      </a>
                    </>
                  )}
                  .
                </div>
              </div>
              {tunnelRunning && (
                <button
                  onClick={toggleQuickTunnel}
                  disabled={tunnelBusy}
                  className="flex items-center gap-1.5 rounded bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-50"
                >
                  <Square className="h-3 w-3" /> {tunnelBusy ? 'Working...' : 'Stop Tunnel'}
                </button>
              )}
            </div>
            {tunnelUrl && (
              <div className="flex items-center justify-between gap-2 rounded border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1.5 text-xs">
                <a
                  href={tunnelUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="flex items-center gap-1 font-mono text-emerald-300 underline truncate"
                >
                  {tunnelUrl} <ExternalLink className="h-3 w-3 shrink-0" />
                </a>
                <button
                  type="button"
                  onClick={() => copyText(tunnelUrl, 'tunnel URL')}
                  className="text-[11px] text-zinc-300 hover:text-white"
                >
                  Copy
                </button>
              </div>
            )}
          </div>

          {/* Option B: Permanent domain + setup checklist */}
          <div className="rounded border border-zinc-800 bg-zinc-950/60 p-3 space-y-2 text-[11px] text-zinc-400">
            <div className="text-xs font-medium text-zinc-200">Option B: Permanent Domain + Cloudflare Access</div>
            <ol className="list-decimal list-inside space-y-1.5 leading-relaxed">
              <li>
                <span className="text-zinc-200">Install cloudflared</span>{' '}
                {cfInstalled ? (
                  <span className="text-emerald-400">(already installed)</span>
                ) : (
                  <span className="inline-flex items-center gap-1">
                    — run in terminal:
                    <button
                      type="button"
                      onClick={() => copyText(cfInstallCmd, 'install command')}
                      className="inline-flex items-center gap-1 rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-200 hover:bg-zinc-700"
                    >
                      <Copy className="h-2.5 w-2.5" /> Copy install cmd
                    </button>
                  </span>
                )}
              </li>
              <li>
                <span className="text-zinc-200">Link your Cloudflare account:</span>{' '}
                <code className="rounded bg-zinc-900 px-1 py-0.5 text-zinc-300">cloudflared tunnel login</code> then{' '}
                <code className="rounded bg-zinc-900 px-1 py-0.5 text-zinc-300">cloudflared tunnel create jivvy-lab</code>
              </li>
              <li>
                <span className="text-zinc-200">Point a subdomain</span> (requires a domain on Cloudflare DNS):{' '}
                <code className="rounded bg-zinc-900 px-1 py-0.5 text-zinc-300">
                  cloudflared tunnel route dns jivvy-lab {cfHostname || 'lab.yourdomain.com'}
                </code>
              </li>
              <li>
                <span className="text-zinc-200">Lock it behind login:</span> In Cloudflare Zero Trust → Access → Applications, add a Self-Hosted app for your hostname with your email policy.
              </li>
            </ol>
            <div className="flex gap-2 pt-1">
              <input
                value={cfHostname}
                onChange={(e) => setCfHostname(e.target.value)}
                placeholder="lab.yourdomain.com"
                className="flex-1 rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-100"
              />
              <button onClick={saveCf} className="rounded bg-zinc-800 px-3 py-1.5 text-xs text-zinc-200 hover:bg-zinc-700">
                Save Hostname
              </button>
            </div>
            <pre className="rounded bg-zinc-900/90 p-2 text-[11px] font-mono text-zinc-400 overflow-x-auto">{cfCmd}</pre>
          </div>
        </div>

        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
          <h3 className="text-sm font-medium text-zinc-200">Portability & Bulk Exports</h3>
          <p className="text-xs text-zinc-400">
            Export recent or full bulk testing data (ZIP, Markdown report, CSV, or JSON) to share or back up.
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => downloadFile('/api/exports/bulk?format=zip', 'jivvy-bulk-export.zip')}
              className="flex items-center gap-1.5 rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
            >
              <Package className="h-3.5 w-3.5" /> Bulk ZIP
            </button>
            <button
              onClick={() => downloadFile('/api/exports/bulk?format=markdown', 'jivvy-bulk-report.md')}
              className="flex items-center gap-1.5 rounded border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-200 hover:border-zinc-600"
            >
              <FileText className="h-3.5 w-3.5" /> Bulk Report (.md)
            </button>
            <button
              onClick={() => downloadFile('/api/exports/bulk?format=csv', 'jivvy-bulk-experiments.csv')}
              className="flex items-center gap-1.5 rounded border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-200 hover:border-zinc-600"
            >
              <FileSpreadsheet className="h-3.5 w-3.5" /> Bulk CSV
            </button>
            <button
              onClick={() => downloadFile('/api/exports/recent?limit=10&format=markdown', 'jivvy-recent-10.md')}
              className="flex items-center gap-1.5 rounded border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-200 hover:border-zinc-600"
            >
              <FileText className="h-3.5 w-3.5" /> Recent 10 (.md)
            </button>
            <button
              onClick={exportBundle}
              className="flex items-center gap-1.5 rounded border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-200 hover:border-zinc-600"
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
