import { useEffect, useState } from 'react';
import { api } from '../../api';
import type { AgentConfig, TelemetrySnapshot } from '../../types';
import { WatchdogsView, worstStatus, type GuardStatus } from '../WatchdogsView';
import { ActivitySidebar } from './ActivitySidebar';
import type { ActiveChatJob } from './types';

export type RightTab = 'activity' | 'watchdogs';
const TAB_KEY = 'jivvy.chat.rightTab';

export function readRightTab(): RightTab {
  try {
    return localStorage.getItem(TAB_KEY) === 'watchdogs' ? 'watchdogs' : 'activity';
  } catch {
    return 'activity';
  }
}

const DOT: Record<string, string> = {
  ok: 'bg-emerald-400',
  warn: 'bg-amber-400',
  error: 'bg-red-400',
  critical: 'bg-red-400',
  disabled: 'bg-emerald-400',
};

interface RightPanelProps {
  tab: RightTab;
  onTabChange: (t: RightTab) => void;
  telemetry: TelemetrySnapshot | null;
  wsConnected: boolean;
  agentConfigs: AgentConfig[];
  activeJobs: ActiveChatJob[];
  onCancelJob: (jobId: string) => void;
  onSelectSession: (sessionId: string) => void;
  onCloseMobile?: () => void;
}

export function RightPanel({ tab, onTabChange, onCloseMobile, ...activity }: RightPanelProps) {
  const [status, setStatus] = useState<GuardStatus | null>(null);

  // While the Activity tab is shown, poll lightly so the Watchdogs dot stays current.
  // While Watchdogs is shown, WatchdogsView reports status itself.
  useEffect(() => {
    if (tab !== 'activity') return;
    let alive = true;
    const poll = async () => {
      if (document.hidden) return;
      try {
        const d = await api<{ guards: Array<{ status: GuardStatus }> }>('/api/watchdog/status');
        if (alive) setStatus(worstStatus(d.guards));
      } catch {
        // keep last known status
      }
    };
    poll();
    const id = window.setInterval(poll, 10000);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [tab]);

  const select = (t: RightTab) => {
    onTabChange(t);
    try {
      localStorage.setItem(TAB_KEY, t);
    } catch {
      // ignore
    }
  };

  const btn = (t: RightTab, label: string, dot?: string) => (
    <button
      type="button"
      onClick={() => select(t)}
      className={`flex flex-1 items-center justify-center gap-1.5 px-3 py-2 text-xs font-medium ${
        tab === t ? 'border-b-2 border-emerald-400 text-zinc-100' : 'text-zinc-500 hover:text-zinc-300'
      }`}
    >
      {label}
      {dot && <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />}
    </button>
  );

  return (
    <div className="flex h-full flex-col border-l border-zinc-800/80 bg-zinc-950/90">
      <div className="flex shrink-0 border-b border-zinc-800/80">
        {btn('activity', 'Activity')}
        {btn('watchdogs', 'Watchdogs', status ? DOT[status] ?? DOT.error : 'bg-zinc-600')}
      </div>
      <div className="min-h-0 flex-1">
        {tab === 'activity' ? (
          <ActivitySidebar {...activity} onCloseMobile={onCloseMobile} />
        ) : (
          <div className="h-full overflow-y-auto p-3">
            <WatchdogsView compact onStatus={setStatus} />
          </div>
        )}
      </div>
    </div>
  );
}
