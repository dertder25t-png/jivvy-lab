import { AlertTriangle, Eye, Loader2, RefreshCw, ShieldCheck } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import type { WatchdogEvent } from '../types';

export type GuardStatus = 'ok' | 'warn' | 'critical' | 'disabled' | 'error';

interface Guard {
  id: string;
  name: string;
  description: string;
  status: GuardStatus;
  detail: string;
  last_check: string | null;
  thresholds: Record<string, number | string>;
}

interface WatchdogStatus {
  generated_at: string;
  memory: {
    total_gb: number;
    available_gb: number;
    used_pct: number;
    swap_total_gb: number;
    swap_used_gb: number;
    psi_some_avg10: number | null;
    psi_full_avg10: number | null;
    cgroup_current_gb: number | null;
    cgroup_high_gb: number | null;
    cgroup_max_gb: number | null;
    cgroup_oom_kills: number | null;
  };
  guards: Guard[];
  top_processes: Array<{ pid: number; name: string; cmd: string; rss_gb: number }>;
  events: WatchdogEvent[];
  watchers: Array<Record<string, unknown>>;
  limits?: LimitsState | null;
}

const STATUS_STYLE: Record<GuardStatus, string> = {
  ok: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300',
  warn: 'border-amber-500/40 bg-amber-500/15 text-amber-300',
  critical: 'border-red-500/40 bg-red-500/15 text-red-300',
  disabled: 'border-zinc-700 bg-zinc-800 text-zinc-400',
  error: 'border-red-500 bg-transparent text-red-400',
};
export const STATUS_RANK: Record<GuardStatus, number> = { ok: 0, disabled: 0, warn: 1, error: 2, critical: 3 };
const BANNER: Record<GuardStatus, string> = {
  ok: 'All guards healthy',
  disabled: 'All guards healthy',
  warn: 'Warning: a guard needs attention',
  error: 'A guard is failing to run',
  critical: 'Critical: a guard has tripped',
};

function ago(iso: string | null | undefined, now: number): string {
  if (!iso) return 'never';
  const t = Date.parse(iso.includes('T') || iso.endsWith('Z') ? iso : iso.replace(' ', 'T') + 'Z');
  if (Number.isNaN(t)) return iso;
  const s = Math.max(0, Math.round((now - t) / 1000));
  if (s < 90) return `${s}s ago`;
  if (s < 5400) return `${Math.round(s / 60)}m ago`;
  return `${Math.round(s / 3600)}h ago`;
}

export function worstStatus(guards: Array<{ status: GuardStatus }>): GuardStatus {
  return guards.reduce<GuardStatus>((w, g) => ((STATUS_RANK[g.status] ?? 2) > STATUS_RANK[w] ? g.status : w), 'ok');
}

function Section({ title, icon, compact, open, children }: { title: string; icon?: React.ReactNode; compact: boolean; open?: boolean; children: React.ReactNode }) {
  if (!compact) {
    return (
      <div className="space-y-3 rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
        <h3 className="flex items-center gap-2 text-sm font-medium text-zinc-200">{icon}{title}</h3>
        {children}
      </div>
    );
  }
  return (
    <details open={open} className="group rounded-lg border border-zinc-800 bg-zinc-900/60">
      <summary className="flex cursor-pointer items-center gap-2 px-3 py-2 text-xs font-medium text-zinc-200">
        {icon}{title}
      </summary>
      <div className="space-y-3 border-t border-zinc-800 p-3">{children}</div>
    </details>
  );
}

function Badge({ status }: { status: GuardStatus }) {
  return (
    <span className={`rounded border px-1.5 py-0.5 text-[10px] font-medium uppercase ${STATUS_STYLE[status] ?? STATUS_STYLE.error}`}>
      {status}
    </span>
  );
}

function Spark({ data, color, max }: { data: number[]; color: string; max: number }) {
  if (data.length < 2) return <div className="h-8 text-[10px] text-zinc-600">collecting...</div>;
  const w = 200;
  const h = 32;
  const pts = data
    .map((v, i) => `${((i / (data.length - 1)) * w).toFixed(1)},${(h - (Math.min(v, max) / max) * h).toFixed(1)}`)
    .join(' ');
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-8 w-full" preserveAspectRatio="none">
      <polyline points={pts} fill="none" stroke={color} strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function Bar({ pct, color, markers }: { pct: number; color: string; markers?: Array<{ pct: number; label: string; color: string }> }) {
  return (
    <div className="relative h-3 rounded bg-zinc-800">
      <div className={`h-3 rounded ${color}`} style={{ width: `${Math.min(100, Math.max(0, pct))}%` }} />
      {markers?.map((m) => (
        <div
          key={m.label}
          title={m.label}
          className={`absolute top-[-2px] h-[16px] w-0.5 ${m.color}`}
          style={{ left: `${Math.min(100, m.pct)}%` }}
        />
      ))}
    </div>
  );
}

interface LimitsState {
  settings: Record<string, number>;
  bounds: Record<string, { min: number; max: number }>;
  applied?: { cgroup_high_gb: number | null; cgroup_max_gb: number | null; cgroup_swap_max_gb: number | null } | null;
  swap?: {
    total_gb: number;
    used_gb: number;
    devices: Array<{ name: string; type: string; size_gb: number; used_gb: number }>;
    helper_installed: boolean;
  } | null;
  history?: WatchdogEvent[] | null;
}

const LIMIT_ROWS: Array<{ key: string; label: string; unit: string; applied?: 'cgroup_max_gb' | 'cgroup_high_gb' | 'cgroup_swap_max_gb' }> = [
  { key: 'memory_max_gb', label: 'Lab memory cap (kill point)', unit: 'GB', applied: 'cgroup_max_gb' },
  { key: 'memory_high_gb', label: 'Lab soft cap (slow-down point)', unit: 'GB', applied: 'cgroup_high_gb' },
  { key: 'memory_swap_max_gb', label: 'Lab swap allowance', unit: 'GB', applied: 'cgroup_swap_max_gb' },
  { key: 'memguard_warn_gb', label: 'Memory guard: warn below', unit: 'GB free' },
  { key: 'memguard_kill_gb', label: 'Memory guard: kill below', unit: 'GB free' },
  { key: 'psi_full_kill', label: 'Pressure kill threshold (PSI full %)', unit: '%' },
];

function SafetyLimits({ limits, onChanged, compact }: { limits: LimitsState; onChanged: () => void; compact: boolean }) {
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [reason, setReason] = useState('');
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [swapSize, setSwapSize] = useState('8');
  const [swapBusy, setSwapBusy] = useState(false);
  const [local, setLocal] = useState<LimitsState>(limits);

  useEffect(() => setLocal(limits), [limits]);

  const clamp = (key: string, v: number) => {
    const b = local.bounds?.[key];
    return b ? Math.min(b.max, Math.max(b.min, v)) : v;
  };
  const dirty = Object.keys(draft).filter((k) => draft[k] !== '' && Number(draft[k]) !== local.settings[k]);

  async function save() {
    if (!reason.trim()) return setMsg({ ok: false, text: 'Please give a reason.' });
    const body: Record<string, number | string> = { reason: reason.trim() };
    for (const k of dirty) body[k] = clamp(k, Number(draft[k]));
    setSaving(true);
    setMsg(null);
    try {
      const r = await api<LimitsState>('/api/limits/memory', { method: 'POST', body: JSON.stringify(body) });
      setLocal(r);
      setDraft({});
      setReason('');
      setMsg({ ok: true, text: 'Saved.' });
      onChanged();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setSaving(false);
    }
  }

  async function applySwap() {
    if (!reason.trim()) return setMsg({ ok: false, text: 'Please give a reason.' });
    const size = Math.min(32, Math.max(2, Math.round(Number(swapSize) || 0)));
    setSwapBusy(true);
    setMsg(null);
    try {
      const r = await api<LimitsState>('/api/limits/swap', {
        method: 'POST',
        body: JSON.stringify({ size_gb: size, reason: reason.trim() }),
      });
      setLocal(r);
      setReason('');
      setMsg({ ok: true, text: `Swap resized to ${size} GB.` });
      onChanged();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setSwapBusy(false);
    }
  }

  const swap = local.swap;
  const inputCls = 'w-24 rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs text-zinc-200';
  const history = [...(local.history ?? [])].sort((a, b) => b.id - a.id);

  return (
    <Section title="Safety limits" compact={compact}>
      <p className="text-[11px] text-zinc-500">
        The AI agents can change these within the hard bounds shown. Bounds protect the desktop and can&apos;t be changed from here.
      </p>
      <div className="space-y-1.5">
        {LIMIT_ROWS.filter((r) => local.settings && r.key in local.settings).map((r) => {
          const cur = local.settings[r.key];
          const ap = r.applied ? local.applied?.[r.applied] : undefined;
          const mismatch = r.applied != null && ap != null && Math.abs(ap - cur) > 0.05;
          const b = local.bounds?.[r.key];
          return (
            <div key={r.key} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded border border-zinc-800 bg-zinc-950/60 px-2.5 py-1.5 text-xs">
              <span className={`${compact ? 'w-full' : 'w-64'} text-zinc-300`}>{r.label}</span>
              <span className="font-mono text-zinc-200">{cur} {r.unit}</span>
              {r.applied && (
                <span className={`font-mono text-[11px] ${mismatch ? 'text-amber-300' : 'text-zinc-500'}`}>
                  applied: {ap == null ? 'n/a' : `${fmt(ap, 1)} GB`}{mismatch && ' (differs from setting)'}
                </span>
              )}
              {b && <span className="font-mono text-[11px] text-zinc-500">bounds {b.min}–{b.max}</span>}
              <input
                type="number"
                step="any"
                min={b?.min}
                max={b?.max}
                value={draft[r.key] ?? ''}
                placeholder={String(cur)}
                onChange={(e) => setDraft((d) => ({ ...d, [r.key]: e.target.value }))}
                onBlur={() => {
                  const v = draft[r.key];
                  if (v !== undefined && v !== '' && !Number.isNaN(Number(v))) setDraft((d) => ({ ...d, [r.key]: String(clamp(r.key, Number(v))) }));
                }}
                className={`${inputCls} ml-auto`}
              />
            </div>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <input
          type="text"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="Reason (required)"
          className={`${compact ? 'min-w-0' : 'min-w-[16rem]'} flex-1 rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs text-zinc-200`}
        />
        <button
          type="button"
          onClick={save}
          disabled={saving || swapBusy || dirty.length === 0}
          className="flex items-center gap-1 rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-200 hover:border-zinc-600 disabled:opacity-50"
        >
          {saving && <Loader2 className="h-3 w-3 animate-spin" />} Save
        </button>
      </div>
      {msg && <div className={`text-xs ${msg.ok ? 'text-emerald-300' : 'text-red-300'}`}>{msg.text}</div>}

      {swap && (
        <div className="space-y-2 rounded border border-zinc-800 bg-zinc-950/60 p-2.5 text-xs">
          <div className="text-zinc-300">Swap: {fmt(swap.used_gb)} / {fmt(swap.total_gb)} GB used</div>
          {swap.devices.map((d) => (
            <div key={d.name} className="font-mono text-[11px] text-zinc-400">
              {d.name} ({d.type}) {fmt(d.used_gb)} / {fmt(d.size_gb)} GB
            </div>
          ))}
          {swap.helper_installed ? (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-zinc-400">Swap file size (2–32 GB)</span>
              <input type="number" min={2} max={32} step={1} value={swapSize} onChange={(e) => setSwapSize(e.target.value)} className={inputCls} />
              <button
                type="button"
                onClick={applySwap}
                disabled={swapBusy || saving}
                className="flex items-center gap-1 rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-200 hover:border-zinc-600 disabled:opacity-50"
              >
                {swapBusy && <Loader2 className="h-3 w-3 animate-spin" />} Apply
              </button>
              {swapBusy && <span className="text-zinc-500">Resizing swap, this can take a few minutes...</span>}
              <span className="text-[11px] text-zinc-500">Uses the reason above.</span>
            </div>
          ) : (
            <div className="text-amber-300">
              Swap control not installed. Run once in a terminal: <code className="font-mono">sudo bash deploy/install_swapctl.sh</code>
            </div>
          )}
        </div>
      )}

      <div className="space-y-1">
        <div className="text-xs font-medium text-zinc-300">Change history</div>
        {history.length === 0 ? (
          <p className="text-xs text-zinc-500">No changes yet.</p>
        ) : (
          history.slice(0, 20).map((h) => (
            <div key={h.id} className="rounded border border-zinc-800 bg-zinc-950/60 p-2 text-xs">
              <div className="flex justify-between gap-2 text-[11px] text-zinc-500">
                <span>[{h.severity}] {h.event_type}</span>
                <span>{h.created_at}</span>
              </div>
              <div className="text-zinc-300">{h.message}</div>
              {h.action_taken && <div className="text-zinc-500">Action: {h.action_taken}</div>}
            </div>
          ))
        )}
      </div>
    </Section>
  );
}

const fmt = (n: number | null | undefined, d = 2) => (n == null ? 'n/a' : n.toFixed(d));

interface BudgetRow { id?: number; kind: string; amount: number; purpose?: string; ref?: string; created_at: string }
interface BudgetSettings {
  colab_cu_per_day: number; colab_max_session_h: number; colab_cycle_cu: number | null; colab_cycle_reset_day: number | null;
  auto_agent_turns_per_day: number; untracked_job_max_h: number; boost_pct: number;
}
interface BudgetsData {
  settings: BudgetSettings;
  bounds: { colab_cu_per_day: number; colab_max_session_h: number; auto_agent_turns_per_day: number; untracked_job_max_h: number };
  today: { colab_cu_spent_real?: number | null; colab_cu_pending_est?: number; colab_usage_source?: string; colab_cu_used: number; colab_cu_cap: number; agent_turns_used: number; agent_turns_cap: number; boosts: BudgetRow[] };
  colab: { balance: number | null; rate_per_h: number | null; active: number; last_snapshot_at: string | null };
  ledger: BudgetRow[];
}

function BudgetBar({ label, used, cap, base, unit }: { label: string; used: number; cap: number; base: number; unit: string }) {
  const pct = cap > 0 ? (used / cap) * 100 : 100;
  const color = pct >= 100 ? 'bg-rose-500' : pct >= 80 ? 'bg-amber-500' : 'bg-emerald-500';
  const boosted = cap > base + 1e-6;
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center justify-between gap-1 text-xs">
        <span className="text-zinc-300">{label}</span>
        <span className="font-mono text-zinc-400">
          {used.toFixed(unit ? 1 : 0)} / {cap.toFixed(unit ? 1 : 0)} {unit}
          {boosted && <span className="ml-1 rounded bg-sky-500/15 px-1 text-[10px] text-sky-300">boosted</span>}
        </span>
      </div>
      <div className="h-2 overflow-hidden rounded bg-zinc-800">
        <div className={`h-full ${color}`} style={{ width: `${Math.min(100, pct)}%` }} />
      </div>
    </div>
  );
}

function BudgetsSection({ compact }: { compact: boolean }) {
  const [d, setD] = useState<BudgetsData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const editing = useRef(false);

  const toForm = (s: BudgetSettings) => ({
    colab_cu_per_day: String(s.colab_cu_per_day),
    colab_max_session_h: String(s.colab_max_session_h),
    auto_agent_turns_per_day: String(s.auto_agent_turns_per_day),
    untracked_job_max_h: String(s.untracked_job_max_h),
    colab_cycle_cu: s.colab_cycle_cu == null ? '' : String(s.colab_cycle_cu),
    colab_cycle_reset_day: s.colab_cycle_reset_day == null ? '' : String(s.colab_cycle_reset_day),
  });

  const load = useCallback(async () => {
    if (document.hidden) return;
    try {
      const x = await api<BudgetsData>('/api/budgets');
      setD(x);
      setErr(null);
      if (!editing.current) setForm(toForm(x.settings));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    load();
    const t = window.setInterval(load, 15000);
    return () => window.clearInterval(t);
  }, [load]);

  const setF = (k: string, v: string) => {
    editing.current = true;
    setForm((f) => ({ ...f, [k]: v }));
  };

  async function save() {
    setMsg(null);
    if (!reason.trim()) { setMsg('error: please give a reason'); return; }
    const num = (k: string) => Number(form[k]);
    const nul = (k: string) => (form[k] === '' ? null : Number(form[k]));
    setSaving(true);
    try {
      const x = await api<BudgetsData>('/api/budgets', {
        method: 'POST',
        body: JSON.stringify({
          colab_cu_per_day: num('colab_cu_per_day'),
          colab_max_session_h: num('colab_max_session_h'),
          auto_agent_turns_per_day: num('auto_agent_turns_per_day'),
          untracked_job_max_h: num('untracked_job_max_h'),
          colab_cycle_cu: nul('colab_cycle_cu'),
          colab_cycle_reset_day: nul('colab_cycle_reset_day'),
          reason: reason.trim(),
        }),
      });
      editing.current = false;
      setD(x);
      setForm(toForm(x.settings));
      setReason('');
      setMsg('Saved.');
    } catch (e) {
      setMsg(`error: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setSaving(false);
    }
  }

  const fld = (k: string, label: string, hint: string, max?: number, min = 0, step = 'any') => (
    <label key={k} className="block space-y-0.5 text-xs">
      <span className="text-zinc-300">{label}{max != null && <span className="text-zinc-600"> (max {max})</span>}</span>
      <input
        type="number" inputMode="decimal" min={min} max={max} step={step}
        value={form[k] ?? ''} onChange={(e) => setF(k, e.target.value)}
        className="w-full min-w-0 rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs text-zinc-200"
      />
      <span className="block text-[10px] text-zinc-500">{hint}</span>
    </label>
  );

  const hhmm = (iso: string) => {
    const t = new Date(iso.endsWith('Z') || /[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + 'Z');
    return isNaN(t.getTime()) ? iso : t.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  };

  return (
    <Section title="Compute budget" icon={<ShieldCheck className="h-4 w-4 text-emerald-400" />} compact={compact} open>
      {err && !d && <p className="text-xs text-rose-400">{err}</p>}
      {d && (
        <>
          {(() => {
            const t = d.today, c = d.colab, real = t.colab_cu_spent_real, cli = t.colab_usage_source === 'cli' && real != null && c.last_snapshot_at;
            return (
              <>
                <BudgetBar label={cli ? 'Colab today' : 'Colab today (estimate, colab CLI unavailable)'} used={cli ? (real as number) : t.colab_cu_used} cap={t.colab_cu_cap} base={d.settings.colab_cu_per_day} unit="CU" />
                {cli && (
                  <p className="text-[10px] text-zinc-500">
                    Live from colab CLI: balance {fmt(c.balance)} CU · rate {fmt(c.rate_per_h)}/hr · {c.active ?? 0} active · checked {c.last_snapshot_at ? new Date(c.last_snapshot_at).toLocaleTimeString() : 'n/a'}
                  </p>
                )}
                {cli && (t.colab_cu_pending_est ?? 0) > (real as number) && (
                  <p className="text-[10px] text-zinc-600">Limit also counts {fmt(t.colab_cu_pending_est)} CU estimated for running sessions</p>
                )}
              </>
            );
          })()}
          <p className="text-[10px] text-zinc-500">Paid Colab compute units the lab may spend per day. Cap rises when boosted or when your monthly units are about to reset.</p>
          <BudgetBar label="AI self-started turns today" used={d.today.agent_turns_used} cap={d.today.agent_turns_cap} base={d.settings.auto_agent_turns_per_day} unit="" />
          <p className="text-[10px] text-zinc-500">How many times the AI may start work on its own (without you sending a message) each day.</p>

          <div className="grid grid-cols-3 gap-2 text-xs">
            <div className="rounded border border-zinc-800 bg-zinc-950/60 p-2">
              <div className="text-[10px] text-zinc-500">Colab balance</div>
              <div className="font-mono text-zinc-200">{d.colab.balance == null ? 'n/a' : d.colab.balance.toFixed(1)}</div>
            </div>
            <div className="rounded border border-zinc-800 bg-zinc-950/60 p-2">
              <div className="text-[10px] text-zinc-500">Burn rate</div>
              <div className="font-mono text-zinc-200">{d.colab.rate_per_h == null ? 'n/a' : d.colab.rate_per_h.toFixed(2)} /h</div>
            </div>
            <div className={`rounded border p-2 ${d.colab.active > 0 && (d.colab.rate_per_h ?? 0) > 0 ? 'border-rose-500/40 bg-rose-500/10' : 'border-zinc-800 bg-zinc-950/60'}`}>
              <div className="text-[10px] text-zinc-500">Active runtimes</div>
              <div className={`font-mono ${d.colab.active > 0 && (d.colab.rate_per_h ?? 0) > 0 ? 'text-rose-300' : 'text-zinc-200'}`}>{d.colab.active}</div>
            </div>
          </div>

          <div className="space-y-1">
            <div className="text-xs font-medium text-zinc-300">Boosts today</div>
            {d.today.boosts.length === 0 ? (
              <p className="text-[11px] text-zinc-500">None.</p>
            ) : d.today.boosts.map((b, i) => (
              <div key={b.id ?? i} className="rounded border border-sky-500/20 bg-sky-500/5 px-2 py-1 text-[11px] text-zinc-300">
                <span className="font-mono text-sky-300">+{b.amount}</span> {b.purpose || b.kind}
              </div>
            ))}
          </div>

          <div className="space-y-1">
            <div className="text-xs font-medium text-zinc-300">Recent ledger</div>
            {d.ledger.length === 0 ? (
              <p className="text-[11px] text-zinc-500">No entries yet.</p>
            ) : (
              <div className="max-h-48 space-y-1 overflow-y-auto">
                {d.ledger.slice(0, 10).map((r, i) => (
                  <div key={r.id ?? i} className="rounded bg-zinc-950/60 px-2 py-1 text-[11px]">
                    <div className="flex justify-between gap-2">
                      <span className="text-zinc-300">{r.kind} <span className="font-mono text-zinc-400">{r.amount}</span></span>
                      <span className="shrink-0 text-zinc-600">{hhmm(r.created_at)}</span>
                    </div>
                    {r.purpose && <div className="break-words text-zinc-500">{r.purpose}</div>}
                  </div>
                ))}
              </div>
            )}
          </div>

          <details className="rounded border border-zinc-800 bg-zinc-950/40">
            <summary className="cursor-pointer px-2 py-1.5 text-xs font-medium text-zinc-300">Edit budgets</summary>
            <div className="space-y-3 border-t border-zinc-800 p-2">
              {fld('colab_cu_per_day', 'Colab units per day', 'Most Colab compute units the lab may spend in one day.', d.bounds.colab_cu_per_day)}
              {fld('colab_max_session_h', 'Max Colab session (hours)', 'A single Colab runtime is stopped after this long.', d.bounds.colab_max_session_h)}
              {fld('auto_agent_turns_per_day', 'AI self-started turns per day', 'Daily limit on work the AI starts without you.', d.bounds.auto_agent_turns_per_day, 0, '1')}
              {fld('untracked_job_max_h', 'Max untracked job (hours)', 'Background jobs the lab is not tracking are flagged after this long.', d.bounds.untracked_job_max_h, 0.1)}
              <div className="rounded border border-zinc-800 p-2 space-y-2">
                <p className="text-[10px] text-zinc-500">Your monthly Colab allowance and the day it renews. This lets the AI use leftover units before they reset. Leave blank to turn off.</p>
                {fld('colab_cycle_cu', 'Monthly Colab allowance (CU)', 'Units you get each month.', undefined, 0)}
                {fld('colab_cycle_reset_day', 'Renews on day of month', '1 to 28.', 28, 1, '1')}
              </div>
              <label className="block space-y-0.5 text-xs">
                <span className="text-zinc-300">Reason (required)</span>
                <input
                  value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why are you changing this?"
                  className="w-full min-w-0 rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs text-zinc-200"
                />
              </label>
              <div className="flex items-center gap-2">
                <button onClick={save} disabled={saving} className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50">
                  {saving ? 'Saving...' : 'Save'}
                </button>
                {msg && <span className={`text-xs ${msg.startsWith('error') ? 'text-rose-400' : 'text-emerald-400'}`}>{msg}</span>}
              </div>
            </div>
          </details>
        </>
      )}
    </Section>
  );
}

export function WatchdogsView({ compact = false, onStatus }: { compact?: boolean; onStatus?: (s: GuardStatus) => void }) {
  const [data, setData] = useState<WatchdogStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [now, setNow] = useState(Date.now());
  const [fetchedAt, setFetchedAt] = useState<number | null>(null);
  const [checking, setChecking] = useState(false);
  const [sev, setSev] = useState<'all' | 'critical' | 'warn' | 'info'>('all');
  const [hideResolved, setHideResolved] = useState(false);
  const [hist, setHist] = useState<Array<{ avail: number; cg: number | null }>>([]);
  const busy = useRef(false);
  const onStatusRef = useRef(onStatus);
  onStatusRef.current = onStatus;

  const load = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    try {
      const d = await api<WatchdogStatus>('/api/watchdog/status');
      setData(d);
      onStatusRef.current?.(worstStatus(d.guards));
      setError(null);
      setFetchedAt(Date.now());
      setHist((h) => [...h, { avail: d.memory.available_gb, cg: d.memory.cgroup_current_gb }].slice(-100));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      busy.current = false;
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    const poll = window.setInterval(() => {
      if (!document.hidden) load();
    }, 3000);
    const tick = window.setInterval(() => setNow(Date.now()), 1000);
    return () => {
      clearInterval(poll);
      clearInterval(tick);
    };
  }, [load]);

  async function runCheck() {
    setChecking(true);
    try {
      await api('/api/watchdog/check', { method: 'POST' });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
    await load();
    setChecking(false);
  }

  async function resolve(id: number) {
    try {
      await api(`/api/watchdog/resolve/${id}`, { method: 'POST' });
    } catch {
      // ignore; reload shows true state
    }
    load();
  }

  if (loading && !data) return <p className="text-xs text-zinc-500">Loading watchdog status...</p>;
  if (!data) {
    return (
      <div className="rounded-lg border border-red-500/40 bg-red-500/10 p-4 text-sm text-red-300">
        <div className="flex items-center gap-2 font-medium">
          <AlertTriangle className="h-4 w-4" /> Lab backend unreachable
        </div>
        <p className="mt-1 text-xs text-red-300/80">
          Could not load /api/watchdog/status ({error}). Retrying every 3 seconds.
        </p>
      </div>
    );
  }

  const m = data.memory;
  const worst = worstStatus(data.guards);
  const bannerCls = worst === 'ok' || worst === 'disabled' ? STATUS_STYLE.ok : STATUS_STYLE[worst];
  const cgScale = m.cgroup_max_gb ?? m.cgroup_high_gb ?? Math.max(m.cgroup_current_gb ?? 0, 1);
  const cgPct = ((m.cgroup_current_gb ?? 0) / cgScale) * 100;
  const cgMarkers: Array<{ pct: number; label: string; color: string }> = [];
  if (m.cgroup_high_gb != null) cgMarkers.push({ pct: (m.cgroup_high_gb / cgScale) * 100, label: `high ${fmt(m.cgroup_high_gb)} GB`, color: 'bg-amber-400' });
  if (m.cgroup_max_gb != null) cgMarkers.push({ pct: (m.cgroup_max_gb / cgScale) * 100, label: `max ${fmt(m.cgroup_max_gb)} GB`, color: 'bg-red-400' });
  const events = data.events.slice(0, 50).filter((e) => {
    if (hideResolved && e.resolved) return false;
    if (sev === 'all') return true;
    const s = e.severity.toLowerCase();
    return sev === 'info' ? s !== 'critical' && s !== 'warn' && s !== 'warning' : s === sev || (sev === 'warn' && s === 'warning');
  });
  const sevCls = (s: string) =>
    s === 'critical' ? 'text-red-300' : s === 'warn' || s === 'warning' ? 'text-amber-300' : 'text-zinc-300';
  const watcherKeys = ['name', 'description', 'condition', 'prompt', 'status', 'created_at', 'last_checked_at'];
  const text = (v: unknown) => (typeof v === 'string' ? v : JSON.stringify(v));

  return (
    <div className={compact ? 'space-y-3' : 'space-y-4'}>
      {error && (
        <div className="rounded border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-300">
          Lab backend unreachable ({error}). Showing last known data.
        </div>
      )}

      <div className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border ${compact ? 'px-3 py-2' : 'px-4 py-3'} ${bannerCls}`}>
        <div className="flex items-center gap-2 text-sm font-medium">
          <ShieldCheck className="h-4 w-4" /> {BANNER[worst]}
        </div>
        <div className="flex items-center gap-3 text-[11px] font-mono">
          {!compact && <span>updated {ago(fetchedAt ? new Date(fetchedAt).toISOString() : null, now)}</span>}
          <button
            type="button"
            onClick={runCheck}
            disabled={checking}
            className="flex items-center gap-1 rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-200 hover:border-zinc-600 disabled:opacity-50"
          >
            <RefreshCw className={`h-3 w-3 ${checking ? 'animate-spin' : ''}`} /> Run check now
          </button>
        </div>
      </div>

      <div className={`space-y-3 rounded-lg border border-zinc-800 bg-zinc-900/60 ${compact ? 'p-3' : 'p-4'}`}>
        <h3 className="text-sm font-medium text-zinc-200">Memory</h3>
        <div className={`grid gap-4 ${compact ? '' : 'md:grid-cols-2'}`}>
          <div className="space-y-1.5">
            <div className="text-xs text-zinc-400">System RAM: {fmt((m.total_gb - m.available_gb), 1)} / {fmt(m.total_gb, 1)} GB used ({fmt(m.used_pct, 0)}%)</div>
            <Bar pct={m.used_pct} color={m.used_pct > 90 ? 'bg-red-500' : m.used_pct > 75 ? 'bg-amber-500' : 'bg-emerald-500'} />
            <div className="text-[11px] text-zinc-500">{fmt(m.available_gb)} GB available</div>
            <Spark data={hist.map((p) => p.avail)} color="#34d399" max={Math.max(m.total_gb, 1)} />
            <div className="text-[10px] text-zinc-600">available GB, last ~5 min</div>
          </div>
          <div className="space-y-1.5">
            <div className="text-xs text-zinc-400">
              Lab memory box: {fmt(m.cgroup_current_gb)} GB
              {m.cgroup_high_gb != null && ` (high ${fmt(m.cgroup_high_gb)})`}
              {m.cgroup_max_gb != null ? ` (max ${fmt(m.cgroup_max_gb)})` : ' (max unlimited)'}
            </div>
            {m.cgroup_current_gb == null ? (
              <div className="text-[11px] text-zinc-500">cgroup data not available</div>
            ) : (
              <Bar pct={cgPct} color="bg-sky-500" markers={cgMarkers} />
            )}
            <div className="text-[10px] text-zinc-500">amber line = high, red line = max</div>
            <Spark data={hist.map((p) => p.cg ?? 0)} color="#38bdf8" max={Math.max(cgScale, 1)} />
            <div className="text-[10px] text-zinc-600">lab memory GB, last ~5 min</div>
          </div>
        </div>
        <div className="flex flex-wrap gap-2 text-[11px] font-mono text-zinc-300">
          {[
            ['swap', `${fmt(m.swap_used_gb)} / ${fmt(m.swap_total_gb)} GB`],
            ['PSI some', fmt(m.psi_some_avg10)],
            ['PSI full', fmt(m.psi_full_avg10)],
            ['OOM kills', m.cgroup_oom_kills == null ? 'n/a' : String(m.cgroup_oom_kills)],
          ].map(([k, v]) => (
            <span key={k} className="rounded border border-zinc-800 bg-zinc-950 px-2 py-1">
              {k}: {v}
            </span>
          ))}
        </div>
      </div>

      {compact ? (
        <div className="divide-y divide-zinc-800 rounded-lg border border-zinc-800 bg-zinc-900/60">
          {data.guards.map((g) => (
            <details key={g.id} className="px-3 py-2">
              <summary className="flex cursor-pointer items-center gap-2 text-xs">
                <Badge status={g.status} />
                <span className="font-medium text-zinc-200">{g.name}</span>
              </summary>
              <p className="mt-1 text-xs text-zinc-300">{g.detail}</p>
              <p className="mt-1 text-[11px] text-zinc-500">{g.description}</p>
              <div className="mt-1 flex flex-wrap gap-1">
                {Object.entries(g.thresholds || {}).map(([k, v]) => (
                  <span key={k} className="rounded bg-zinc-950 px-1.5 py-0.5 text-[10px] font-mono text-zinc-400">
                    {k}: {String(v)}
                  </span>
                ))}
              </div>
              <div className="mt-1 text-[10px] text-zinc-600">checked {ago(g.last_check, now)}</div>
            </details>
          ))}
          {data.guards.length === 0 && <p className="p-3 text-xs text-zinc-500">No guards reported.</p>}
        </div>
      ) : (
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {data.guards.map((g) => (
          <div key={g.id} className="space-y-2 rounded-lg border border-zinc-800 bg-zinc-900/60 p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-medium text-zinc-200">{g.name}</span>
              <Badge status={g.status} />
            </div>
            <p className="text-[11px] text-zinc-500">{g.description}</p>
            <p className="text-xs text-zinc-300">{g.detail}</p>
            <div className="flex flex-wrap gap-1">
              {Object.entries(g.thresholds || {}).map(([k, v]) => (
                <span key={k} className="rounded bg-zinc-950 px-1.5 py-0.5 text-[10px] font-mono text-zinc-400">
                  {k}: {String(v)}
                </span>
              ))}
            </div>
            <div className="text-[10px] text-zinc-600">checked {ago(g.last_check, now)}</div>
          </div>
        ))}
        {data.guards.length === 0 && <p className="text-xs text-zinc-500">No guards reported.</p>}
      </div>
      )}

      <BudgetsSection compact={compact} />

      {data.limits && data.limits.settings && <SafetyLimits limits={data.limits} onChanged={load} compact={compact} />}

      <div className={`space-y-2 rounded-lg border border-zinc-800 bg-zinc-900/60 ${compact ? 'p-3' : 'p-4'}`}>
        <h3 className="text-sm font-medium text-zinc-200">Top lab processes</h3>
        {data.top_processes.length === 0 ? (
          <p className="text-xs text-zinc-500">No lab processes found.</p>
        ) : compact ? (
          <ul className="space-y-1">
            {data.top_processes.map((p) => (
              <li key={p.pid} className="rounded border border-zinc-800 bg-zinc-950/60 px-2 py-1 text-xs" title={p.cmd}>
                <div className="flex justify-between font-mono text-zinc-300">
                  <span>{p.name} <span className="text-zinc-500">#{p.pid}</span></span>
                  <span>{fmt(p.rss_gb)} GB</span>
                </div>
                <div className="truncate font-mono text-[10px] text-zinc-500">{p.cmd}</div>
              </li>
            ))}
          </ul>
        ) : (
          <table className="w-full text-left text-xs">
            <thead className="text-zinc-500">
              <tr><th className="py-1 pr-3">PID</th><th className="pr-3">Name</th><th className="pr-3">RSS GB</th><th>Command</th></tr>
            </thead>
            <tbody className="font-mono text-zinc-300">
              {data.top_processes.map((p) => (
                <tr key={p.pid} className="border-t border-zinc-800">
                  <td className="py-1 pr-3">{p.pid}</td>
                  <td className="pr-3">{p.name}</td>
                  <td className="pr-3">{fmt(p.rss_gb)}</td>
                  <td className="max-w-[28rem] truncate" title={p.cmd}>{p.cmd.length > 80 ? p.cmd.slice(0, 80) + '...' : p.cmd}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <Section title="Active agent watchers" icon={<Eye className="h-4 w-4 text-sky-400" />} compact={compact}>
        {data.watchers.length === 0 ? (
          <p className="text-xs text-zinc-500">No active watchers.</p>
        ) : (
          data.watchers.map((w, i) => {
            const keys = watcherKeys.filter((k) => w[k] != null);
            const shown = keys.length ? keys : Object.keys(w).filter((k) => k !== 'id');
            return (
              <div key={String(w.id ?? i)} className="rounded border border-zinc-800 bg-zinc-950/60 p-2.5 text-xs">
                <div className="font-mono text-zinc-400">#{text(w.id)}</div>
                {shown.map((k) => (
                  <div key={k} className="text-zinc-300">
                    <span className="text-zinc-500">{k}:</span> {text(w[k])}
                  </div>
                ))}
              </div>
            );
          })
        )}
      </Section>

      <Section title="Event log (last 50)" compact={compact}>
        <div className="flex flex-wrap gap-1.5 text-[11px]">
          {(['all', 'critical', 'warn', 'info'] as const).map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => setSev(s)}
              className={`rounded border px-2 py-0.5 ${sev === s ? 'border-zinc-500 bg-zinc-800 text-white' : 'border-zinc-800 text-zinc-400 hover:text-zinc-200'}`}
            >
              {s}
            </button>
          ))}
          <button
            type="button"
            onClick={() => setHideResolved((v) => !v)}
            className={`rounded border px-2 py-0.5 ${hideResolved ? 'border-zinc-500 bg-zinc-800 text-white' : 'border-zinc-800 text-zinc-400 hover:text-zinc-200'}`}
          >
            hide resolved
          </button>
        </div>
        {events.length === 0 ? (
          <p className="text-xs text-zinc-500">No events match.</p>
        ) : (
          <div className="space-y-2">
            {events.map((ev) => {
              const kill = ev.event_type === 'memguard_kill';
              return (
                <div
                  key={ev.id}
                  className={`rounded border p-2.5 text-xs ${kill ? 'border-red-500/60 bg-red-500/10' : 'border-zinc-800 bg-zinc-950/60'} ${ev.resolved ? 'opacity-60' : ''}`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className={`font-medium ${sevCls(ev.severity.toLowerCase())}`}>
                      [{ev.severity}] {ev.event_type}
                      {kill && <span className="ml-2 rounded bg-red-500 px-1.5 py-0.5 text-[10px] text-white">PROCESS KILLED</span>}
                    </span>
                    <span className="text-[11px] text-zinc-500">{ev.created_at}</span>
                  </div>
                  <div className="mt-1 text-zinc-300">{ev.message}</div>
                  {ev.action_taken && <div className="mt-1 text-zinc-500">Action: {ev.action_taken}</div>}
                  {!ev.resolved && (
                    <button
                      type="button"
                      onClick={() => resolve(ev.id)}
                      className="mt-2 rounded border border-zinc-700 bg-zinc-950 px-2 py-0.5 text-[11px] text-zinc-200 hover:border-zinc-600"
                    >
                      Resolve
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </Section>
    </div>
  );
}
