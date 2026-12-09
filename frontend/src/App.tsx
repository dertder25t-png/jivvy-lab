import {
  Activity,
  BookOpen,
  Bot,
  Brain,
  FlaskConical,
  GitBranch,
  MessageSquare,
  ShieldCheck,
  Sliders,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from './api';
import { AgentBrainView } from './components/AgentBrainView';
import { AgentsView } from './components/AgentsView';
import { ChatView } from './components/ChatView';
import { DashboardView } from './components/DashboardView';
import { ExperimentsView } from './components/ExperimentsView';
import { HistoryView } from './components/HistoryView';
import { MemoryView } from './components/MemoryView';
import { WatchdogsView } from './components/WatchdogsView';
import { SystemView } from './components/SystemView';
import type { TelemetrySnapshot } from './types';

type Tab = 'dashboard' | 'watchdogs' | 'experiments' | 'brain' | 'memory' | 'chat' | 'agents' | 'history' | 'system';

const TABS: Array<{ id: Tab; label: string; icon: React.ComponentType<{ className?: string }> }> = [
  { id: 'dashboard', label: 'Dashboard', icon: Activity },
  { id: 'watchdogs', label: 'Watchdogs', icon: ShieldCheck },
  { id: 'experiments', label: 'Experiments', icon: FlaskConical },
  { id: 'brain', label: 'Agent Brain', icon: Brain },
  { id: 'memory', label: 'Memory', icon: BookOpen },
  { id: 'chat', label: 'Research Chat', icon: MessageSquare },
  { id: 'agents', label: 'Agents & CLI', icon: Bot },
  { id: 'history', label: 'Dev History', icon: GitBranch },
  { id: 'system', label: 'System & PWA', icon: Sliders },
];

export default function App() {
  const [tab, setTab] = useState<Tab>('dashboard');
  const [telemetry, setTelemetry] = useState<TelemetrySnapshot | null>(null);
  const [wsConnected, setWsConnected] = useState(false);

  useEffect(() => {
    let es: EventSource | null = null;
    let fallbackTimer: number | null = null;
    let unmounted = false;

    api<TelemetrySnapshot>('/api/telemetry')
      .then((snap) => !unmounted && setTelemetry(snap))
      .catch(() => {});

    function connect() {
      es = new EventSource('/api/telemetry/sse?interval_ms=350');
      es.onopen = () => setWsConnected(true);
      es.addEventListener('telemetry', (ev) => {
        try {
          setTelemetry(JSON.parse((ev as MessageEvent).data));
          setWsConnected(true);
        } catch {
          // ignore
        }
      });
      es.onerror = () => {
        setWsConnected(false);
        es?.close();
        if (!unmounted) {
          fallbackTimer = window.setTimeout(connect, 4000);
        }
      };
    }

    connect();
    return () => {
      unmounted = true;
      if (fallbackTimer) clearTimeout(fallbackTimer);
      es?.close();
    };
  }, []);

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <header className="sticky top-0 z-20 border-b border-zinc-800/80 bg-zinc-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3">
          <div className="flex items-center gap-2.5">
            <div className="h-2.5 w-2.5 rounded-full bg-emerald-400" />
            <h1 className="text-sm font-semibold tracking-tight">Jivvy AI Research Lab</h1>
          </div>
          <div className="flex items-center gap-2.5 text-[11px] font-mono text-zinc-400">
            {telemetry?.unresolved_alerts && telemetry.unresolved_alerts.length > 0 && (
              <button
                type="button"
                onClick={() => setTab('chat')}
                className="rounded border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-[10px] font-medium text-amber-300 hover:bg-amber-500/25"
                title={telemetry.unresolved_alerts[0].message}
              >
                {telemetry.unresolved_alerts.length} alert{telemetry.unresolved_alerts.length > 1 ? 's' : ''}
              </button>
            )}
            <span>
              {telemetry ? `RAM ${telemetry.ram.percent}% • Mode: ${telemetry.resource_mode}` : 'Initializing'}
            </span>
          </div>
        </div>
        <nav className="mx-auto flex max-w-6xl gap-1 overflow-x-auto px-4 pb-2">
          {TABS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              aria-current={tab === id ? 'page' : undefined}
              onClick={() => setTab(id)}
              className={`flex shrink-0 items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition ${
                tab === id
                  ? 'bg-zinc-800 text-white'
                  : 'text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </nav>
      </header>

      <main className={tab === 'chat' ? 'mx-auto max-w-[1600px] p-2 sm:p-3' : 'mx-auto max-w-6xl p-4'}>
        {tab === 'dashboard' && <DashboardView telemetry={telemetry} wsConnected={wsConnected} />}
        {tab === 'watchdogs' && <WatchdogsView />}
        {tab === 'experiments' && <ExperimentsView />}
        {tab === 'brain' && <AgentBrainView />}
        {tab === 'memory' && <MemoryView />}
        {tab === 'chat' && <ChatView telemetry={telemetry} wsConnected={wsConnected} />}
        {tab === 'agents' && <AgentsView />}
        {tab === 'history' && <HistoryView />}
        {tab === 'system' && <SystemView />}
      </main>
    </div>
  );
}
