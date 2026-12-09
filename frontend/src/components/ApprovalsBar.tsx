import { Bell, ChevronDown, ChevronUp, ShieldAlert } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';

interface Approval {
  id: number | string;
  kind: string;
  summary: string;
  detail?: string | null;
  command?: string | null;
  status: string;
  decided_via?: string | null;
  created_at?: string;
  expires_at?: string;
  decided_at?: string | null;
  seconds_left?: number | null;
}

interface PinStatus {
  pin_set: boolean;
  locked_until: string | null;
}

const NO_PIN_MSG = 'Set a PIN on the laptop first: python3 backend/labctl.py approvals set-pin';
const BASE_TITLE = typeof document !== 'undefined' ? document.title.replace(/^\(\d+\)\s*/, '') : '';

function fmtLeft(s: number): string {
  if (s <= 0) return 'expired';
  const m = Math.floor(s / 60);
  const r = Math.floor(s % 60);
  return `${m}:${String(r).padStart(2, '0')} left`;
}

export function ApprovalsBar() {
  const [pending, setPending] = useState<Approval[]>([]);
  const [recent, setRecent] = useState<Approval[]>([]);
  const [open, setOpen] = useState(false);
  const [showRecent, setShowRecent] = useState(false);
  const [expandedDetail, setExpandedDetail] = useState<Record<string, boolean>>({});
  const [results, setResults] = useState<Record<string, string>>({});
  const [pinFor, setPinFor] = useState<Approval | null>(null);
  const [denyFor, setDenyFor] = useState<Approval | null>(null);
  const [pin, setPin] = useState('');
  const [pinStatus, setPinStatus] = useState<PinStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(Date.now());
  const fetchedAt = useRef(Date.now());
  const seen = useRef<Set<string>>(new Set());
  const first = useRef(true);
  const [perm, setPerm] = useState<string>(
    typeof Notification !== 'undefined' ? Notification.permission : 'unsupported',
  );

  const refresh = useCallback(async () => {
    try {
      const list = await api<Approval[]>('/api/approvals?status=pending');
      fetchedAt.current = Date.now();
      setPending(list);
      for (const a of list) {
        const key = String(a.id);
        if (!seen.current.has(key)) {
          seen.current.add(key);
          if (!first.current && typeof Notification !== 'undefined' && Notification.permission === 'granted') {
            try {
              new Notification('Approval needed', { body: a.summary, tag: `approval-${key}` });
            } catch {
              // ignore
            }
          }
        }
      }
      first.current = false;
    } catch {
      // backend offline; keep last state
    }
  }, []);

  useEffect(() => {
    void refresh();
    const t = window.setInterval(() => void refresh(), 3000);
    const onVis = () => {
      if (document.visibilityState === 'visible') void refresh();
    };
    window.addEventListener('focus', onVis);
    document.addEventListener('visibilitychange', onVis);
    return () => {
      clearInterval(t);
      window.removeEventListener('focus', onVis);
      document.removeEventListener('visibilitychange', onVis);
    };
  }, [refresh]);

  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    document.title = pending.length > 0 ? `(${pending.length}) ${BASE_TITLE}` : BASE_TITLE;
  }, [pending.length]);

  useEffect(() => {
    if (!open || !showRecent) return;
    api<Approval[]>('/api/approvals?status=all')
      .then((l) => setRecent(l.filter((a) => a.status !== 'pending').slice(0, 10)))
      .catch(() => {});
  }, [open, showRecent, pending.length]);

  async function startApprove(a: Approval) {
    setErr(null);
    setPin('');
    setPinFor(a);
    try {
      setPinStatus(await api<PinStatus>('/api/approvals/pin'));
    } catch {
      setPinStatus(null);
    }
  }

  async function decide(a: Approval, decision: 'approve' | 'deny', withPin?: string) {
    setBusy(true);
    setErr(null);
    const key = String(a.id);
    try {
      await api(`/api/approvals/${a.id}/decide`, {
        method: 'POST',
        body: JSON.stringify({ decision, via: 'app', ...(withPin ? { pin: withPin } : {}) }),
      });
      setResults((r) => ({ ...r, [key]: decision === 'approve' ? 'Approved' : 'Denied' }));
      setPinFor(null);
      setDenyFor(null);
      window.setTimeout(() => {
        setResults((r) => {
          const n = { ...r };
          delete n[key];
          return n;
        });
        void refresh();
      }, 2000);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      if (/already|decided|expired/i.test(msg) && !/pin/i.test(msg)) {
        setResults((r) => ({ ...r, [key]: 'Already decided' }));
        setPinFor(null);
        setDenyFor(null);
        window.setTimeout(() => {
          setResults((r) => {
            const n = { ...r };
            delete n[key];
            return n;
          });
        }, 2000);
        void refresh();
      } else {
        setErr(msg);
      }
    } finally {
      setBusy(false);
    }
  }

  const showCards = pending.length > 0 || Object.keys(results).length > 0;
  if (!showCards) return null;

  const noPin = pinStatus !== null && !pinStatus.pin_set;
  const lockedUntil = pinStatus?.locked_until ? new Date(pinStatus.locked_until).toLocaleTimeString() : null;
  const elapsed = Math.floor((now - fetchedAt.current) / 1000);
  const btn = 'min-h-[48px] flex-1 rounded-lg px-4 text-sm font-semibold transition disabled:opacity-50';

  return (
    <div className="border-b border-amber-500/40 bg-amber-500/10">
      <div className="mx-auto max-w-6xl px-3 py-2">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setOpen((o) => !o)}
            className="flex min-h-[40px] flex-1 items-center gap-2 text-left text-sm font-semibold text-amber-300"
          >
            <ShieldAlert className="h-4 w-4 shrink-0" />
            <span>
              {pending.length} approval{pending.length === 1 ? '' : 's'} needed
            </span>
            {open ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          </button>
          {perm === 'default' && (
            <button
              type="button"
              onClick={() => {
                void Notification.requestPermission().then((p) => setPerm(p));
              }}
              className="flex min-h-[36px] items-center gap-1 rounded border border-amber-500/40 px-2 text-[11px] text-amber-200 hover:bg-amber-500/20"
            >
              <Bell className="h-3 w-3" /> Enable alerts
            </button>
          )}
        </div>

        {open && (
          <div className="mt-2 space-y-3 pb-2">
            {pending.map((a) => {
              const key = String(a.id);
              const left = Math.max(0, (a.seconds_left ?? 0) - elapsed);
              const result = results[key];
              return (
                <div key={key} className="rounded-lg border border-zinc-700 bg-zinc-900 p-3">
                  <div className="flex items-start justify-between gap-2">
                    <p className="min-w-0 break-words text-sm font-medium text-zinc-100">{a.summary}</p>
                    <span className="shrink-0 rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-[10px] text-zinc-300">
                      {a.kind}
                    </span>
                  </div>
                  {a.seconds_left != null && (
                    <p className="mt-1 font-mono text-[11px] text-amber-300">{fmtLeft(left)}</p>
                  )}
                  {a.command && (
                    <pre className="mt-2 overflow-x-auto whitespace-pre-wrap break-all rounded bg-zinc-950 p-2 font-mono text-[11px] text-zinc-300">
                      {a.command}
                    </pre>
                  )}
                  {a.detail && (
                    <div className="mt-2">
                      <button
                        type="button"
                        onClick={() => setExpandedDetail((d) => ({ ...d, [key]: !d[key] }))}
                        className="text-[11px] text-zinc-400 underline"
                      >
                        {expandedDetail[key] ? 'Hide details' : 'Show details'}
                      </button>
                      {expandedDetail[key] && (
                        <p className="mt-1 whitespace-pre-wrap break-words text-xs text-zinc-400">{a.detail}</p>
                      )}
                    </div>
                  )}
                  {result ? (
                    <p className="mt-3 rounded-lg bg-zinc-800 py-3 text-center text-sm font-semibold text-zinc-200">
                      {result}
                    </p>
                  ) : (
                    <div className="mt-3 flex gap-2">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void startApprove(a)}
                        className={`${btn} bg-emerald-600 text-white hover:bg-emerald-500`}
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => {
                          setErr(null);
                          setDenyFor(a);
                        }}
                        className={`${btn} bg-red-600/90 text-white hover:bg-red-500`}
                      >
                        Deny
                      </button>
                    </div>
                  )}
                </div>
              );
            })}

            <div>
              <button
                type="button"
                onClick={() => setShowRecent((s) => !s)}
                className="text-[11px] text-zinc-400 underline"
              >
                {showRecent ? 'Hide recent approvals' : 'Recent approvals'}
              </button>
              {showRecent && (
                <ul className="mt-1 space-y-1">
                  {recent.length === 0 && <li className="text-[11px] text-zinc-500">None yet.</li>}
                  {recent.map((a) => (
                    <li key={String(a.id)} className="flex justify-between gap-2 text-[11px] text-zinc-400">
                      <span className="min-w-0 truncate">{a.summary}</span>
                      <span className="shrink-0 font-mono">
                        {a.status}
                        {a.decided_via ? ` (${a.decided_via})` : ''}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}
      </div>

      {(pinFor || denyFor) && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-sm rounded-xl border border-zinc-700 bg-zinc-900 p-4">
            {pinFor && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!noPin && pin) void decide(pinFor, 'approve', pin);
                }}
              >
                <h2 className="text-sm font-semibold text-zinc-100">Approve request</h2>
                <p className="mt-1 break-words text-xs text-zinc-400">{pinFor.summary}</p>
                {noPin ? (
                  <p className="mt-3 rounded bg-zinc-800 p-2 font-mono text-xs text-amber-300">{NO_PIN_MSG}</p>
                ) : (
                  <input
                    autoFocus
                    type="password"
                    inputMode="numeric"
                    pattern="[0-9]*"
                    autoComplete="off"
                    value={pin}
                    onChange={(e) => setPin(e.target.value)}
                    placeholder="PIN"
                    className="mt-3 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-3 text-center text-lg tracking-widest text-zinc-100 outline-none focus:border-amber-500"
                  />
                )}
                {lockedUntil && <p className="mt-2 text-xs text-red-400">Locked until {lockedUntil}</p>}
                {err && <p className="mt-2 break-words text-xs text-red-400">{err}</p>}
                <div className="mt-4 flex gap-2">
                  <button
                    type="button"
                    onClick={() => setPinFor(null)}
                    className={`${btn} bg-zinc-800 text-zinc-200`}
                  >
                    Cancel
                  </button>
                  {!noPin && (
                    <button
                      type="submit"
                      disabled={busy || !pin}
                      className={`${btn} bg-emerald-600 text-white`}
                    >
                      {busy ? 'Sending' : 'Approve'}
                    </button>
                  )}
                </div>
              </form>
            )}
            {denyFor && (
              <div>
                <h2 className="text-sm font-semibold text-zinc-100">Deny this request?</h2>
                <p className="mt-1 break-words text-xs text-zinc-400">{denyFor.summary}</p>
                {err && <p className="mt-2 break-words text-xs text-red-400">{err}</p>}
                <div className="mt-4 flex gap-2">
                  <button
                    type="button"
                    onClick={() => setDenyFor(null)}
                    className={`${btn} bg-zinc-800 text-zinc-200`}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void decide(denyFor, 'deny')}
                    className={`${btn} bg-red-600/90 text-white`}
                  >
                    {busy ? 'Sending' : 'Deny'}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
