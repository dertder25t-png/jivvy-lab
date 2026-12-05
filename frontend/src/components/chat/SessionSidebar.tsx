import { MessageSquare, MessageSquarePlus, Search, Trash2, X } from 'lucide-react';
import { useMemo, useState } from 'react';
import type { ActiveChatJob, ChatSessionInfo } from './types';

interface SessionSidebarProps {
  sessions: ChatSessionInfo[];
  currentSessionId: string;
  activeJobs: ActiveChatJob[];
  onSelectSession: (sessionId: string) => void;
  onNewChat: () => void;
  onDeleteSession: (sessionId: string) => void;
  onCloseMobile?: () => void;
}

export function SessionSidebar({
  sessions,
  currentSessionId,
  activeJobs,
  onSelectSession,
  onNewChat,
  onDeleteSession,
  onCloseMobile,
}: SessionSidebarProps) {
  const [query, setQuery] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const activeSessionSet = useMemo(
    () => new Set(activeJobs.map((j) => j.session_id)),
    [activeJobs]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = sessions.some((s) => s.session_id === currentSessionId)
      ? sessions
      : [
          {
            session_id: currentSessionId,
            message_count: 0,
            last_at: '',
            preview: 'New conversation',
          },
          ...sessions,
        ];
    if (!q) return list;
    return list.filter(
      (s) =>
        s.session_id.toLowerCase().includes(q) ||
        (s.preview || '').toLowerCase().includes(q)
    );
  }, [sessions, currentSessionId, query]);

  return (
    <div className="flex h-full flex-col bg-zinc-950/90 border-r border-zinc-800/80">
      <div className="flex items-center justify-between gap-2 p-3 border-b border-zinc-800/80">
        <button
          type="button"
          onClick={() => {
            onNewChat();
            onCloseMobile?.();
          }}
          className="flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-100 hover:border-emerald-500/40 hover:bg-zinc-800/80 transition"
        >
          <MessageSquarePlus className="h-3.5 w-3.5 text-emerald-400" />
          New Chat
        </button>
        {onCloseMobile && (
          <button
            type="button"
            onClick={onCloseMobile}
            className="rounded-md p-1.5 text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200 lg:hidden"
            aria-label="Close conversations"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      <div className="px-3 py-2">
        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter sessions..."
            className="w-full rounded-md border border-zinc-800/80 bg-zinc-900/60 pl-8 pr-2.5 py-1.5 text-xs text-zinc-200 placeholder:text-zinc-600 focus:border-zinc-700 focus:outline-none"
          />
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-2 pb-3 space-y-1">
        {filtered.map((s) => {
          const selected = s.session_id === currentSessionId;
          const isRunning = activeSessionSet.has(s.session_id);
          const title = s.preview || s.session_id;
          const isConfirming = confirmDeleteId === s.session_id;

          return (
            <div
              key={s.session_id}
              className={`group relative rounded-lg px-2.5 py-2 transition ${
                selected
                  ? 'bg-zinc-800/90 text-zinc-100'
                  : 'text-zinc-400 hover:bg-zinc-900/70 hover:text-zinc-200'
              }`}
            >
              <button
                type="button"
                onClick={() => {
                  onSelectSession(s.session_id);
                  onCloseMobile?.();
                }}
                className="flex w-full items-start gap-2 text-left"
              >
                <div className="mt-0.5 shrink-0">
                  {isRunning ? (
                    <span className="block h-2 w-2 rounded-full bg-emerald-400 animate-pulse mt-1" />
                  ) : (
                    <MessageSquare className="h-3.5 w-3.5 text-zinc-500" />
                  )}
                </div>
                <div className="min-w-0 flex-1 pr-5">
                  <div className="truncate text-xs font-medium">{title}</div>
                  <div className="mt-0.5 flex items-center gap-1.5 text-[10px] text-zinc-500 font-mono">
                    <span className="truncate max-w-[90px]">{s.session_id}</span>
                    <span>·</span>
                    <span>{s.message_count}</span>
                  </div>
                </div>
              </button>

              {s.message_count > 0 && (
                <div className="absolute right-1.5 top-2">
                  {isConfirming ? (
                    <div className="flex items-center gap-1 rounded bg-zinc-950 border border-zinc-700 px-1 py-0.5">
                      <button
                        type="button"
                        onClick={() => {
                          setConfirmDeleteId(null);
                          onDeleteSession(s.session_id);
                        }}
                        className="text-[10px] text-rose-400 hover:text-rose-300 px-1"
                      >
                        Del
                      </button>
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(null)}
                        className="text-[10px] text-zinc-400 hover:text-zinc-200 px-1"
                      >
                        No
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        setConfirmDeleteId(s.session_id);
                      }}
                      className="opacity-0 group-hover:opacity-100 rounded p-1 text-zinc-500 hover:bg-zinc-800 hover:text-rose-400 transition"
                      title="Clear session"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
