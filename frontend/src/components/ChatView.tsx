import {
  Activity,
  AlertTriangle,
  Bot,
  Check,
  Eraser,
  Paperclip,
  PanelLeft,
  PanelRight,
  Send,
  Sparkles,
  Square,
  X,
} from 'lucide-react';
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import type { AgentConfig, ChatMessage, TelemetrySnapshot } from '../types';
import {
  BenchmarkCard,
  FileChangesCard,
  HandoffCard,
  PlanApprovalCard,
  ToolTraceCollapsible,
} from './chat/ActivityCards';
import { ActivitySidebar } from './chat/ActivitySidebar';
import { CopyButton, MarkdownRenderer } from './chat/MarkdownRenderer';
import { SessionSidebar } from './chat/SessionSidebar';
import {
  WORKFLOW_PRESETS,
  estimateTokens,
  parseMeta,
  type ActiveChatJob,
  type AgentChoice,
  type AttachmentItem,
  type ChatSessionInfo,
  type LiveEvent,
  type ModelOption,
  type PermChoice,
  type WorkflowPresetId,
} from './chat/types';
import { WorkflowControls } from './chat/WorkflowControls';

interface ChatViewProps {
  telemetry?: TelemetrySnapshot | null;
  wsConnected?: boolean;
}

const STARTER_PROMPTS = [
  'Summarize our top performing experiment and what to test next.',
  'Propose a plan to reduce latency on our current champion model.',
  'Review recent negative results and suggest a new hypothesis.',
];

const AGENT_BADGE: Record<string, { letter: string; label: string; dot: string; text: string }> = {
  agy: { letter: 'A', label: 'AGY', dot: 'bg-emerald-400', text: 'text-emerald-400' },
  claude: { letter: 'C', label: 'CLAUDE', dot: 'bg-amber-400', text: 'text-amber-400' },
  gemini: { letter: 'G', label: 'GEMINI', dot: 'bg-sky-400', text: 'text-sky-400' },
};

interface ChatMessageItemProps {
  m: ChatMessage;
  busy: boolean;
  builderAgent: AgentChoice;
  builderModel: string;
  onDelegate: (msgId: number) => void;
  onContinue: (agent: AgentChoice, content: string) => void;
}

const ChatMessageItem = memo(function ChatMessageItem({
  m,
  busy,
  builderAgent,
  builderModel,
  onDelegate,
  onContinue,
}: ChatMessageItemProps) {
  const meta = parseMeta(m.plan_json);
  const trace = meta.trace || [];
  const totalTok = (meta.tokens_in || 0) + (meta.tokens_out || 0);
  const isUser = m.sender === 'user';

  if (isUser) {
    const isWatcher = m.content.startsWith('[Watcher ·');
    return (
      <div className="flex flex-col items-end space-y-1.5">
        {isWatcher && (
          <span className="rounded border border-amber-900/50 bg-amber-950/30 px-1.5 py-0.5 font-mono text-[9px] uppercase tracking-wider text-amber-400/80">
            Automatic wake-up
          </span>
        )}
        <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-zinc-800/85 px-4 py-2.5 text-[13px] leading-relaxed text-zinc-100 whitespace-pre-wrap break-words">
          {m.content}
        </div>
        {meta.attachments && meta.attachments.length > 0 && (
          <div className="flex flex-wrap justify-end gap-1.5">
            {meta.attachments.map((a, idx) => (
              <span
                key={idx}
                className="inline-flex items-center gap-1 rounded border border-zinc-800 bg-zinc-900 px-2 py-0.5 font-mono text-[10px] text-zinc-400"
              >
                <Paperclip className="h-2.5 w-2.5" />
                {a.name}
              </span>
            ))}
          </div>
        )}
      </div>
    );
  }

  const badge = AGENT_BADGE[m.sender] || {
    letter: m.sender.slice(0, 1).toUpperCase(),
    label: m.sender.toUpperCase(),
    dot: 'bg-zinc-400',
    text: 'text-zinc-300',
  };

  return (
    <div className="group flex items-start gap-3">
      <div
        className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-zinc-800 bg-zinc-900 text-[11px] font-semibold text-zinc-200"
        title={badge.label}
      >
        <span className={badge.text}>{badge.letter}</span>
      </div>

      <div className="min-w-0 flex-1 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            <span className="font-semibold text-zinc-200">{badge.label}</span>
            {meta.role && <span className="text-zinc-500">{meta.role}</span>}
            {meta.model && (
              <span className="rounded bg-zinc-900 border border-zinc-800 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                {meta.model}
              </span>
            )}
            {meta.duration_ms ? (
              <span className="font-mono text-[10px] text-zinc-500">
                {(meta.duration_ms / 1000).toFixed(1)}s
              </span>
            ) : null}
            {totalTok > 0 && (
              <span className="font-mono text-[10px] text-zinc-500">
                {totalTok.toLocaleString()} tok
              </span>
            )}
          </div>
          <div className="flex items-center gap-1.5 opacity-80 group-hover:opacity-100 transition">
            {(meta.run_status === 'timeout' || meta.run_status === 'error') && !busy && (
              <button
                type="button"
                onClick={() =>
                  onContinue(
                    (m.sender === 'claude' || m.sender === 'gemini' ? m.sender : 'agy') as AgentChoice,
                    m.content
                  )
                }
                className="rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[10px] font-medium text-amber-300 hover:bg-amber-500/20"
              >
                Continue
              </button>
            )}
            <CopyButton text={m.content} />
          </div>
        </div>

        <HandoffCard msg={m} meta={meta} />

        {trace.length > 0 && (
          <ToolTraceCollapsible trace={trace} defaultOpen={false} labelPrefix="Tool & Step Trace" />
        )}

        <MarkdownRenderer content={m.content} />

        <BenchmarkCard content={m.content} />
        <FileChangesCard trace={trace} content={m.content} />
        <PlanApprovalCard
          msg={m}
          meta={meta}
          busy={busy}
          builderAgent={builderAgent}
          builderModel={builderModel}
          onDelegate={onDelegate}
        />
      </div>
    </div>
  );
});

const MENTION_AGENTS: Array<{ id: AgentChoice; label: string; desc: string }> = [
  { id: 'agy', label: '@agy', desc: 'Antigravity researcher & planner' },
  { id: 'claude', label: '@claude', desc: 'Claude engineer & critic' },
  { id: 'gemini', label: '@gemini', desc: 'Gemini CLI analyst' },
];

const CONTEXT_WINDOW_TOKENS = 32000;

function readBoolPref(key: string, fallback: boolean): boolean {
  try {
    const v = localStorage.getItem(key);
    return v === null ? fallback : v === 'true';
  } catch {
    return fallback;
  }
}

export function ChatView({ telemetry = null, wsConnected = false }: ChatViewProps) {
  const [sessions, setSessions] = useState<ChatSessionInfo[]>([]);
  const [sessionId, setSessionId] = useState<string>(() => {
    try {
      return localStorage.getItem('jivvy.chat.sessionId') || 'default';
    } catch {
      return 'default';
    }
  });
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [attachments, setAttachments] = useState<AttachmentItem[]>([]);

  // Sidebar collapse state (desktop) & mobile drawer state
  const [leftOpen, setLeftOpen] = useState<boolean>(() => readBoolPref('jivvy.chat.leftOpen', true));
  const [rightOpen, setRightOpen] = useState<boolean>(() => readBoolPref('jivvy.chat.rightOpen', true));
  const [mobileDrawer, setMobileDrawer] = useState<'left' | 'right' | null>(null);

  // Workflow, agent, model, permission, context
  const [workflow, setWorkflow] = useState<WorkflowPresetId>(() => {
    try {
      const saved = localStorage.getItem('jivvy.chat.workflow') as WorkflowPresetId | null;
      return WORKFLOW_PRESETS.some((p) => p.id === saved) ? (saved as WorkflowPresetId) : 'chat';
    } catch {
      return 'chat';
    }
  });
  const [agent, setAgent] = useState<AgentChoice>(() => {
    try {
      const saved = localStorage.getItem('jivvy.chat.agent');
      return saved === 'agy' || saved === 'claude' || saved === 'gemini' ? saved : 'agy';
    } catch {
      return 'agy';
    }
  });
  const [builderAgent, setBuilderAgent] = useState<AgentChoice>(() => {
    try {
      const saved = localStorage.getItem('jivvy.chat.builderAgent');
      return saved === 'agy' || saved === 'claude' || saved === 'gemini' ? saved : 'claude';
    } catch {
      return 'claude';
    }
  });
  const [permissionMode, setPermissionMode] = useState<PermChoice>(() => {
    try {
      const saved = localStorage.getItem('jivvy.chat.permissionMode');
      return saved === 'auto' || saved === 'acceptEdits' || saved === 'plan' ? saved : 'auto';
    } catch {
      return 'auto';
    }
  });
  const [includeContext, setIncludeContext] = useState(true);
  const [includeHistory, setIncludeHistory] = useState(true);
  const [auditMode, setAuditMode] = useState<'smart' | 'always' | 'skip'>(() => {
    try {
      const s = localStorage.getItem('jivvy.chat.auditMode');
      return s === 'always' || s === 'skip' ? s : 'smart';
    } catch {
      return 'smart';
    }
  });
  const [builderEffort, setBuilderEffort] = useState<'' | 'low' | 'medium' | 'high'>(() => {
    try {
      const s = localStorage.getItem('jivvy.chat.builderEffort');
      return s === 'low' || s === 'medium' || s === 'high' ? s : '';
    } catch {
      return '';
    }
  });

  const [agentConfigs, setAgentConfigs] = useState<AgentConfig[]>([]);
  const [modelOptions, setModelOptions] = useState<Record<string, ModelOption[]>>({});
  const [refreshingModels, setRefreshingModels] = useState(false);
  const [agentModels, setAgentModels] = useState<Record<AgentChoice, string>>(() => {
    const defaults: Record<AgentChoice, string> = {
      agy: '',
      claude: 'sonnet',
      gemini: 'gemini-2.5-pro',
    };
    try {
      const saved = localStorage.getItem('jivvy.chat.agentModels');
      if (saved) {
        return { ...defaults, ...JSON.parse(saved) };
      }
    } catch {
      // ignore
    }
    return defaults;
  });

  // Live streaming & independent job state
  const [activeJobs, setActiveJobs] = useState<ActiveChatJob[]>([]);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [liveEvents, setLiveEvents] = useState<LiveEvent[]>([]);
  const [livePreview, setLivePreview] = useState('');
  const [livePhase, setLivePhase] = useState('');
  const [elapsedS, setElapsedS] = useState(0);
  const [liveIdleS, setLiveIdleS] = useState(0);
  const [liveStalled, setLiveStalled] = useState(false);
  const [steerBusy, setSteerBusy] = useState(false);
  const [error, setError] = useState('');
  const [visibleCount, setVisibleCount] = useState(200);
  const [contextBudget, setContextBudget] = useState<{
    estimated_tokens: number;
    token_limit: number;
    pct_used: number;
  } | null>(null);
  const [compacting, setCompacting] = useState(false);

  // @mention autocomplete
  const [mentionQuery, setMentionQuery] = useState<string | null>(null);

  const bottomRef = useRef<HTMLDivElement | null>(null);
  const eventSourceRef = useRef<EventSource | null>(null);
  const reconnectRef = useRef<{ attempts: number; timer: ReturnType<typeof setTimeout> | null }>({
    attempts: 0,
    timer: null,
  });
  const sessionRef = useRef(sessionId);
  sessionRef.current = sessionId;
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const stickToBottomRef = useRef(true);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const busy = activeJobId !== null;
  const currentPreset = WORKFLOW_PRESETS.find((p) => p.id === workflow) || WORKFLOW_PRESETS[0];
  const requestPlan = currentPreset.requestPlan;

  // Persist UI preferences independently
  useEffect(() => {
    try {
      localStorage.setItem('jivvy.chat.sessionId', sessionId);
      localStorage.setItem('jivvy.chat.leftOpen', String(leftOpen));
      localStorage.setItem('jivvy.chat.rightOpen', String(rightOpen));
      localStorage.setItem('jivvy.chat.workflow', workflow);
      localStorage.setItem('jivvy.chat.agent', agent);
      localStorage.setItem('jivvy.chat.builderAgent', builderAgent);
      localStorage.setItem('jivvy.chat.permissionMode', permissionMode);
      localStorage.setItem('jivvy.chat.agentModels', JSON.stringify(agentModels));
      localStorage.setItem('jivvy.chat.auditMode', auditMode);
      localStorage.setItem('jivvy.chat.builderEffort', builderEffort);
    } catch {
      // ignore storage errors
    }
  }, [sessionId, leftOpen, rightOpen, workflow, agent, builderAgent, permissionMode, agentModels, auditMode, builderEffort]);

  function applyWorkflowPreset(presetId: WorkflowPresetId) {
    const cfg = WORKFLOW_PRESETS.find((p) => p.id === presetId);
    if (!cfg) return;
    setWorkflow(presetId);
    setAgent(cfg.defaultAgent);
    setBuilderAgent(cfg.defaultBuilder);
    setPermissionMode(cfg.defaultPerm);
  }

  const loadSession = useCallback(async (targetSession: string) => {
    const [msgs, sessList, budget] = await Promise.all([
      api<ChatMessage[]>(`/api/chat?session_id=${encodeURIComponent(targetSession)}`),
      api<ChatSessionInfo[]>('/api/chat/sessions').catch(() => []),
      api<{ estimated_tokens: number; token_limit: number; pct_used: number }>(
        `/api/chat/context-budget?session_id=${encodeURIComponent(targetSession)}`
      ).catch(() => null),
    ]);
    setMessages(msgs);
    setSessions(sessList);
    setVisibleCount(200);
    if (budget) setContextBudget(budget);
  }, []);

  const compactSession = useCallback(async () => {
    setCompacting(true);
    setError('');
    try {
      await api('/api/chat/compact', {
        method: 'POST',
        body: JSON.stringify({ session_id: sessionId, token_limit: 16000, force: true }),
      });
      await loadSession(sessionId);
    } catch (err) {
      setError(String(err));
    } finally {
      setCompacting(false);
    }
  }, [sessionId, loadSession]);

  const visibleMessages = useMemo(
    () => (messages.length > visibleCount ? messages.slice(-visibleCount) : messages),
    [messages, visibleCount]
  );

  const refreshActiveJobs = useCallback(async () => {
    const jobs = await api<ActiveChatJob[]>('/api/chat/jobs/active').catch(() => []);
    setActiveJobs(jobs);
    return jobs;
  }, []);

  // Load model presets and configured defaults once
  useEffect(() => {
    Promise.all([
      api<Record<string, ModelOption[]>>('/api/agents/models').catch(() => ({})),
      api<{ configs: AgentConfig[] }>('/api/agents').catch(() => ({ configs: [] })),
    ]).then(([models, agentsData]) => {
      setModelOptions(models);
      if (agentsData.configs?.length) {
        setAgentConfigs(agentsData.configs);
        setAgentModels((prev) => {
          const next = { ...prev };
          for (const c of agentsData.configs) {
            if (c.agent === 'agy' || c.agent === 'claude' || c.agent === 'gemini') {
              if (!next[c.agent] && c.model_name) {
                next[c.agent] = c.model_name;
              }
            }
          }
          return next;
        });
      }
    });
  }, []);

  async function refreshModels() {
    setRefreshingModels(true);
    try {
      const models = await api<Record<string, ModelOption[]>>('/api/agents/models?refresh=true');
      setModelOptions(models);
    } catch (err) {
      setError(String(err));
    } finally {
      setRefreshingModels(false);
    }
  }

  const attachStream = useCallback(
    (jobId: string, targetSession: string, isReconnect = false): void => {
      eventSourceRef.current?.close();
      setActiveJobId(jobId);
      if (!isReconnect) {
        reconnectRef.current.attempts = 0;
        setLiveEvents([]);
        setLivePreview('');
        setElapsedS(0);
      } else {
        // The server replays events on reconnect; reset to avoid duplicated text.
        setLiveEvents([]);
        setLivePreview('');
      }
      setLivePhase(isReconnect ? 'Reconnected, catching up...' : 'Connecting...');
      setLiveIdleS(0);
      setLiveStalled(false);

      const es = new EventSource(`/api/chat/stream/${encodeURIComponent(jobId)}`);
      eventSourceRef.current = es;

      es.onmessage = (ev) => {
        reconnectRef.current.attempts = 0;
        try {
          const parsed = JSON.parse(ev.data) as LiveEvent;
          if (parsed.type === 'heartbeat') {
            setLiveIdleS(Number(parsed.idle_s || 0));
            setLiveStalled(Boolean(parsed.stalled));
            setLiveEvents((prev) => [...prev.slice(-80), parsed]);
          } else if (parsed.type === 'text_delta' && parsed.text) {
            setLiveIdleS(0);
            setLiveStalled(false);
            setLivePreview((prev) => prev + parsed.text);
          } else if (parsed.type === 'phase' && parsed.text) {
            setLiveIdleS(0);
            setLiveStalled(false);
            setLivePhase(parsed.text);
            setLiveEvents((prev) => [...prev.slice(-80), parsed]);
          } else if (parsed.type === 'done') {
            es.close();
            eventSourceRef.current = null;
            const finalMsg = (parsed as LiveEvent & { message?: ChatMessage }).message;
            if (finalMsg && typeof finalMsg.id === 'number') {
              setMessages((prev) =>
                prev.some((m) => m.id === finalMsg.id) ? prev : [...prev, finalMsg]
              );
              setActiveJobId(null);
              setLivePreview('');
              setLivePhase('');
              setLiveIdleS(0);
              setLiveStalled(false);
              api<ChatSessionInfo[]>('/api/chat/sessions')
                .then(setSessions)
                .catch(() => {});
              refreshActiveJobs().catch(() => {});
            } else {
              loadSession(targetSession)
                .catch(() => {})
                .finally(() => {
                  setActiveJobId(null);
                  setLivePreview('');
                  setLivePhase('');
                  setLiveIdleS(0);
                  setLiveStalled(false);
                });
              refreshActiveJobs().catch(() => {});
            }
          } else {
            setLiveIdleS(0);
            setLiveStalled(false);
            setLiveEvents((prev) => [...prev.slice(-80), parsed]);
          }
        } catch {
          // ignore malformed event
        }
      };

      es.onerror = () => {
        es.close();
        if (eventSourceRef.current === es) eventSourceRef.current = null;
        if (reconnectRef.current.timer) clearTimeout(reconnectRef.current.timer);
        const attempt = reconnectRef.current.attempts + 1;
        reconnectRef.current.attempts = attempt;
        setLivePhase(attempt <= 6 ? `Connection lost, reconnecting (${attempt}/6)...` : 'Connection lost');
        const give_up = () => {
          setActiveJobId(null);
          setLivePhase('');
          setError('Lost connection to the live stream. Reloaded the saved conversation.');
          loadSession(targetSession).catch(() => {});
          refreshActiveJobs().catch(() => {});
        };
        if (attempt > 6) {
          give_up();
          return;
        }
        reconnectRef.current.timer = setTimeout(async () => {
          if (sessionRef.current !== targetSession) return;
          const jobs = await api<ActiveChatJob[]>('/api/chat/jobs/active').catch(() => null);
          if (sessionRef.current !== targetSession) return;
          if (jobs && !jobs.some((j) => j.job_id === jobId)) {
            // Job finished while we were disconnected.
            reconnectRef.current.attempts = 0;
            setActiveJobId(null);
            setLivePhase('');
            setLivePreview('');
            loadSession(targetSession).catch(() => {});
            api<ChatSessionInfo[]>('/api/chat/sessions').then(setSessions).catch(() => {});
            refreshActiveJobs().catch(() => {});
            return;
          }
          attachStream(jobId, targetSession, true);
        }, Math.min(1000 * 2 ** (attempt - 1), 10000));
      };
    },
    [loadSession, refreshActiveJobs]
  );

  // Load session & re-attach to any running job for this session
  useEffect(() => {
    eventSourceRef.current?.close();
    eventSourceRef.current = null;
    if (reconnectRef.current.timer) clearTimeout(reconnectRef.current.timer);
    reconnectRef.current.attempts = 0;
    stickToBottomRef.current = true;
    setError('');
    setActiveJobId(null);
    setLiveStalled(false);
    setLiveIdleS(0);
    setLiveEvents([]);
    setLivePreview('');
    setLivePhase('');

    loadSession(sessionId).catch((e) => setError(String(e)));
    refreshActiveJobs().then((jobs) => {
      if (sessionRef.current !== sessionId) return;
      const match = jobs.find((j) => j.session_id === sessionId);
      if (match) {
        attachStream(match.job_id, sessionId);
      }
    });

    return () => {
      eventSourceRef.current?.close();
      if (reconnectRef.current.timer) clearTimeout(reconnectRef.current.timer);
    };
  }, [sessionId, loadSession, refreshActiveJobs, attachStream]);

  // Idle poll: pick up jobs started server-side (watcher / experiment-finished wake-ups) in this session.
  const activeJobRef = useRef<string | null>(null);
  activeJobRef.current = activeJobId;
  useEffect(() => {
    if (busy) return;
    const id = setInterval(async () => {
      if (activeJobRef.current || document.hidden) return;
      const jobs = await api<ActiveChatJob[]>('/api/chat/jobs/active').catch(() => null);
      if (!jobs || activeJobRef.current || sessionRef.current !== sessionId) return;
      const match = jobs.find((j) => j.session_id === sessionId);
      if (match) {
        setActiveJobs(jobs);
        await loadSession(sessionId).catch(() => {});
        if (!activeJobRef.current && sessionRef.current === sessionId) attachStream(match.job_id, sessionId);
      }
    }, 5000);
    return () => clearInterval(id);
  }, [busy, sessionId, loadSession, attachStream]);

  useEffect(() => {
    if (!busy) return;
    const t0 = Date.now();
    const id = setInterval(() => {
      setElapsedS((Date.now() - t0) / 1000);
    }, 200);
    return () => clearInterval(id);
  }, [busy]);

  useEffect(() => {
    if (stickToBottomRef.current) {
      bottomRef.current?.scrollIntoView({ behavior: 'auto', block: 'end' });
    }
  }, [messages.length, liveEvents.length, livePreview]);

  // Deterministic context usage calculation
  const contextEstimate = useMemo(() => {
    const historyChars = includeHistory
      ? messages
          .slice(-8)
          .reduce((acc, m) => acc + Math.min(450, (m.content || '').length), 0)
      : 0;
    const labContextTokens = includeContext ? 850 : 0;
    const draftTokens = estimateTokens(input);
    const attachmentTokens = attachments.reduce((acc, a) => acc + estimateTokens(a.content), 0);
    const total = Math.ceil(historyChars / 4) + labContextTokens + draftTokens + attachmentTokens;
    const pct = Math.min(100, Math.round((total / CONTEXT_WINDOW_TOKENS) * 100));
    return { total, pct };
  }, [messages, includeHistory, includeContext, input, attachments]);

  function handleInputChange(val: string) {
    setInput(val);
    const match = /(?:^|\s)@([a-zA-Z]*)$/.exec(val);
    if (match) {
      setMentionQuery(match[1].toLowerCase());
    } else {
      setMentionQuery(null);
    }
  }

  function insertMention(target: AgentChoice) {
    setInput((prev) =>
      prev.replace(/(?:^|\s)@([a-zA-Z]*)$/, (m) => (m.startsWith(' ') ? ` @${target} ` : `@${target} `))
    );
    setAgent(target);
    setMentionQuery(null);
    textareaRef.current?.focus();
  }

  async function handleFileAttach(files: FileList | null) {
    if (!files || files.length === 0) return;
    const next: AttachmentItem[] = [];
    for (const file of Array.from(files).slice(0, 5 - attachments.length)) {
      if (file.size > 200_000) {
        setError(`Skipped ${file.name}: file exceeds 200 KB limit.`);
        continue;
      }
      const text = await file.text().catch(() => '');
      next.push({
        id: `${file.name}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        name: file.name,
        content: text.slice(0, 6000),
        size: file.size,
      });
    }
    if (next.length > 0) {
      setAttachments((prev) => [...prev, ...next].slice(0, 5));
    }
    if (fileInputRef.current) fileInputRef.current.value = '';
  }

  async function send(e?: React.FormEvent) {
    e?.preventDefault();
    if (!input.trim() || busy) return;
    stickToBottomRef.current = true;
    const rawText = input;

    // Optional @agent mention routing at start of message
    const mentionMatch = /^@(agy|claude|gemini)\b\s*/i.exec(rawText.trim());
    const targetAgent = (mentionMatch ? mentionMatch[1].toLowerCase() : agent) as AgentChoice;

    setInput('');
    setMentionQuery(null);
    const sentAttachments = attachments;
    setAttachments([]);
    setError('');

    try {
      const res = await api<{ job_id: string; user_message: ChatMessage }>('/api/chat/send-async', {
        method: 'POST',
        body: JSON.stringify({
          content: rawText,
          session_id: sessionId,
          request_plan: requestPlan,
          agent: targetAgent,
          builder_agent: builderAgent,
          permission_mode: permissionMode,
          include_context: includeContext,
          include_history: includeHistory,
          model: agentModels[targetAgent] || '',
          builder_model: agentModels[builderAgent] || '',
          workflow_preset: workflow,
          attachments: sentAttachments.map((a) => ({ name: a.name, content: a.content })),
        }),
      });
      setMessages((prev) => [...prev, res.user_message]);
      attachStream(res.job_id, sessionId);
      refreshActiveJobs().catch(() => {});
    } catch (err) {
      setInput(rawText);
      setAttachments(sentAttachments);
      setError(String(err));
    }
  }

  async function delegate(msgId: number) {
    if (busy) return;
    setError('');
    try {
      const res = await api<{ job_id: string }>(`/api/chat/delegate-async/${msgId}`, {
        method: 'POST',
        body: JSON.stringify({
          builder_model: agentModels[builderAgent] || undefined,
          planner_model: agentModels[agent] || undefined,
          audit_mode: auditMode,
          effort: builderEffort || undefined,
        }),
      });
      attachStream(res.job_id, sessionId);
      refreshActiveJobs().catch(() => {});
    } catch (err) {
      setError(String(err));
    }
  }

  async function continueInterrupted(targetAgent: AgentChoice, msgContent: string) {
    if (busy) return;
    setError('');
    try {
      const res = await api<{ job_id: string; user_message: ChatMessage }>('/api/chat/send-async', {
        method: 'POST',
        body: JSON.stringify({
          content: `Continue where you left off. Previous partial response ended with:\n${msgContent.slice(-600)}`,
          session_id: sessionId,
          request_plan: false,
          agent: targetAgent,
          builder_agent: builderAgent,
          permission_mode: permissionMode,
          include_context: includeContext,
          include_history: true,
          model: agentModels[targetAgent] || null,
          builder_model: agentModels[builderAgent] || null,
          workflow_preset: workflow,
        }),
      });
      setMessages((prev) => [...prev, res.user_message]);
      attachStream(res.job_id, sessionId);
      refreshActiveJobs().catch(() => {});
    } catch (err) {
      setError(String(err));
    }
  }

  async function cancelJob(jobId: string) {
    await api(`/api/chat/cancel/${jobId}`, { method: 'POST' }).catch(() => {});
    refreshActiveJobs().catch(() => {});
  }

  async function steerJob(mode: 'interrupt' | 'followup') {
    const msg = input.trim();
    if (!activeJobId || !msg || steerBusy) return;
    setSteerBusy(true);
    setError('');
    try {
      const res = await api<{ job_id: string; queued: boolean; new_job_id: string | null }>(
        `/api/chat/jobs/${activeJobId}/message`,
        {
          method: 'POST',
          body: JSON.stringify({ message: msg, mode }),
        }
      );
      setInput('');
      setMentionQuery(null);
      if (res.new_job_id) {
        await loadSession(sessionId);
        attachStream(res.new_job_id, sessionId);
        refreshActiveJobs().catch(() => {});
      }
    } catch (err) {
      setError(String(err));
    } finally {
      setSteerBusy(false);
    }
  }

  async function resolveAlert(alertId: number) {
    await api(`/api/watchdog/resolve/${alertId}`, { method: 'POST' }).catch(() => {});
  }

  function askClaudeAboutAlert(alert: { id: number; severity: string; event_type: string; message: string }) {
    setWorkflow('chat');
    setAgent('claude');
    setPermissionMode('auto');
    setInput(
      `@claude Investigate watchdog alert #${alert.id} ([${alert.severity}] ${alert.event_type}): ${alert.message}. Check telemetry/logs, fix or mitigate if needed, and resolve the alert via POST /api/watchdog/resolve/${alert.id}.`
    );
    textareaRef.current?.focus();
  }

  function startNewChat() {
    const nextId = `chat-${new Date().toISOString().slice(11, 19).replace(/:/g, '')}`;
    setSessionId(nextId);
    setMessages([]);
    setError('');
  }

  async function clearSession(targetId: string) {
    setError('');
    try {
      await api(`/api/chat?session_id=${encodeURIComponent(targetId)}`, { method: 'DELETE' });
      if (targetId === sessionId) {
        await loadSession(sessionId);
      } else {
        const sessList = await api<ChatSessionInfo[]>('/api/chat/sessions').catch(() => []);
        setSessions(sessList);
      }
    } catch (err) {
      setError(String(err));
    }
  }

  const filteredMentions =
    mentionQuery === null
      ? []
      : MENTION_AGENTS.filter((m) => m.id.includes(mentionQuery));

  return (
    <div className="relative flex h-[calc(100vh-7.5rem)] min-h-[540px] w-full overflow-hidden rounded-xl border border-zinc-800/80 bg-zinc-950">
      {/* Desktop Left Sidebar */}
      {leftOpen && (
        <aside className="hidden lg:block w-64 shrink-0 h-full">
          <SessionSidebar
            sessions={sessions}
            currentSessionId={sessionId}
            activeJobs={activeJobs}
            onSelectSession={setSessionId}
            onNewChat={startNewChat}
            onDeleteSession={clearSession}
          />
        </aside>
      )}

      {/* Mobile Drawer Backdrop */}
      {mobileDrawer && (
        <div
          className="fixed inset-0 z-40 bg-black/60 backdrop-blur-xs lg:hidden"
          onClick={() => setMobileDrawer(null)}
        />
      )}

      {/* Mobile Left Drawer */}
      {mobileDrawer === 'left' && (
        <aside className="fixed inset-y-0 left-0 z-50 w-72 lg:hidden">
          <SessionSidebar
            sessions={sessions}
            currentSessionId={sessionId}
            activeJobs={activeJobs}
            onSelectSession={setSessionId}
            onNewChat={startNewChat}
            onDeleteSession={clearSession}
            onCloseMobile={() => setMobileDrawer(null)}
          />
        </aside>
      )}

      {/* Center Command Center */}
      <div className="flex min-w-0 flex-1 flex-col bg-zinc-950">
        {/* Compact Top Bar */}
        <div className="flex items-center justify-between gap-2 border-b border-zinc-800/80 px-3 py-2 bg-zinc-950/90">
          <div className="flex items-center gap-2 min-w-0">
            <button
              type="button"
              onClick={() => setLeftOpen((v) => !v)}
              className="hidden lg:inline-flex rounded-md p-1.5 text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200 transition"
              title={leftOpen ? 'Collapse conversations' : 'Expand conversations'}
            >
              <PanelLeft className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => setMobileDrawer('left')}
              className="inline-flex lg:hidden rounded-md p-1.5 text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
              title="Conversations"
            >
              <PanelLeft className="h-4 w-4" />
            </button>

            <WorkflowControls
              workflow={workflow}
              onSelectWorkflow={applyWorkflowPreset}
              agent={agent}
              onChangeAgent={setAgent}
              builderAgent={builderAgent}
              onChangeBuilderAgent={setBuilderAgent}
              permissionMode={permissionMode}
              onChangePermissionMode={setPermissionMode}
              agentModels={agentModels}
              onChangeAgentModel={(target, model) =>
                setAgentModels((prev) => ({ ...prev, [target]: model }))
              }
              modelOptions={modelOptions}
              auditMode={auditMode}
              onChangeAuditMode={setAuditMode}
              builderEffort={builderEffort}
              onChangeBuilderEffort={setBuilderEffort}
              onRefreshModels={refreshModels}
              refreshingModels={refreshingModels}
              contextBudget={contextBudget}
              onCompactSession={compactSession}
              compacting={compacting}
            />
          </div>

          <div className="flex items-center gap-1.5">
            <span className="hidden sm:inline font-mono text-[11px] text-zinc-500 truncate max-w-[130px]">
              {sessionId}
            </span>
            {messages.length > 0 && !busy && (
              <button
                type="button"
                onClick={() => clearSession(sessionId)}
                className="rounded-md p-1.5 text-zinc-500 hover:bg-zinc-900 hover:text-rose-400 transition"
                title="Clear current conversation"
              >
                <Eraser className="h-3.5 w-3.5" />
              </button>
            )}
            <button
              type="button"
              onClick={() => setRightOpen((v) => !v)}
              className="hidden lg:inline-flex rounded-md p-1.5 text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200 transition"
              title={rightOpen ? 'Collapse activity panel' : 'Expand activity panel'}
            >
              <PanelRight className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => setMobileDrawer('right')}
              className="inline-flex lg:hidden items-center gap-1 rounded-md p-1.5 text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
              title="Live Activity"
            >
              <Activity className="h-4 w-4" />
            </button>
          </div>
        </div>

        {telemetry?.unresolved_alerts && telemetry.unresolved_alerts.length > 0 && (
          <div className="border-b border-amber-500/30 bg-amber-500/10 px-3 sm:px-6 py-2">
            <div className="mx-auto max-w-3xl flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2 min-w-0 text-amber-200">
                <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-400" />
                <span className="font-semibold">
                  {telemetry.unresolved_alerts.length} Watchdog Alert{telemetry.unresolved_alerts.length > 1 ? 's' : ''}:
                </span>
                <span className="truncate text-amber-100/90">
                  [{telemetry.unresolved_alerts[0].severity}] {telemetry.unresolved_alerts[0].message}
                </span>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                <button
                  type="button"
                  onClick={() => askClaudeAboutAlert(telemetry.unresolved_alerts![0])}
                  className="rounded border border-amber-400/40 bg-amber-500/20 px-2 py-0.5 text-[11px] font-medium text-amber-200 hover:bg-amber-500/30"
                >
                  Ask Claude
                </button>
                <button
                  type="button"
                  onClick={() => resolveAlert(telemetry.unresolved_alerts![0].id)}
                  className="inline-flex items-center gap-1 rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-[11px] text-zinc-300 hover:bg-zinc-800"
                  title="Mark alert resolved"
                >
                  <Check className="h-3 w-3" /> Resolve
                </button>
              </div>
            </div>
          </div>
        )}

        {error && (
          <div className="mx-auto mt-2 w-full max-w-3xl px-4">
            <div className="flex items-center justify-between rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
              <span>{error}</span>
              <button type="button" onClick={() => setError('')} className="text-rose-400 hover:text-rose-200">
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}

        {/* Scrollable Conversation Stream */}
        <div
          ref={scrollRef}
          onScroll={(e) => {
            const el = e.currentTarget;
            stickToBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
          }}
          className="flex-1 overflow-y-auto px-3 sm:px-6 py-5"
        >
          <div className="mx-auto max-w-3xl space-y-6">
            {messages.length === 0 && !busy ? (
              <div className="flex flex-col items-center justify-center py-14 text-center space-y-4">
                <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-zinc-800 bg-zinc-900/80">
                  <Sparkles className="h-5 w-5 text-emerald-400" />
                </div>
                <div className="space-y-1">
                  <h2 className="text-sm font-semibold text-zinc-100">
                    Multi-Agent Research Command Center
                  </h2>
                  <p className="text-xs text-zinc-500">
                    Preset <strong className="text-zinc-300">{currentPreset.label}</strong> ·{' '}
                    <span className="font-mono text-zinc-300">{agent.toUpperCase()}</span>
                    {agentModels[agent] ? ` (${agentModels[agent]})` : ''} ·{' '}
                    <span className="font-mono">{permissionMode}</span>
                  </p>
                </div>
                <div className="flex flex-wrap justify-center gap-2 max-w-xl pt-1">
                  {STARTER_PROMPTS.map((p) => (
                    <button
                      key={p}
                      type="button"
                      onClick={() => setInput(p)}
                      className="rounded-xl border border-zinc-800 bg-zinc-900/60 px-3 py-2 text-left text-xs text-zinc-300 hover:border-emerald-500/40 hover:bg-zinc-900 hover:text-white transition"
                    >
                      {p}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <>
                {messages.length > visibleMessages.length && (
                  <div className="flex justify-center pb-2">
                    <button
                      type="button"
                      onClick={() => setVisibleCount((c) => c + 200)}
                      className="rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1 text-xs text-zinc-300 hover:bg-zinc-800"
                    >
                      Load earlier ({messages.length - visibleMessages.length} hidden)
                    </button>
                  </div>
                )}
                {visibleMessages.map((m) => (
                  <ChatMessageItem
                    key={m.id}
                    m={m}
                    busy={busy}
                    builderAgent={builderAgent}
                    builderModel={agentModels[builderAgent]}
                    onDelegate={delegate}
                    onContinue={continueInterrupted}
                  />
                ))}
              </>
            )}

            {/* Live Streaming Turn */}
            {busy && (
              <div className="flex items-start gap-3">
                <div className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-emerald-500/40 bg-zinc-900">
                  <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
                </div>
                <div className="min-w-0 flex-1 space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="font-semibold text-emerald-300">
                        {livePhase || 'Running agent...'}
                      </span>
                      <span className="font-mono text-[11px] text-zinc-500">
                        {elapsedS.toFixed(1)}s
                      </span>
                      {liveStalled ? (
                        <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                          No output for {Math.round(liveIdleS)}s — may be stalled
                        </span>
                      ) : liveIdleS >= 15 ? (
                        <span className="text-[10px] font-mono text-zinc-500">
                          quiet {Math.round(liveIdleS)}s
                        </span>
                      ) : null}
                    </div>
                    <button
                      type="button"
                      onClick={() => activeJobId && cancelJob(activeJobId)}
                      className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 bg-rose-500/10 px-2 py-1 text-[11px] text-rose-300 hover:bg-rose-500/20"
                    >
                      <Square className="h-2.5 w-2.5 fill-current" /> Stop
                    </button>
                  </div>

                  {liveEvents.length > 0 && (
                    <ToolTraceCollapsible
                      trace={liveEvents}
                      defaultOpen={true}
                      labelPrefix="Live Tool Output"
                    />
                  )}

                  {livePreview && <MarkdownRenderer content={livePreview} />}
                </div>
              </div>
            )}

            <div ref={bottomRef} />
          </div>
        </div>

        {/* Sticky Message Composer */}
        <div className="sticky bottom-0 border-t border-zinc-800/80 bg-zinc-950/95 backdrop-blur px-3 sm:px-6 py-3">
          <form onSubmit={send} className="mx-auto max-w-3xl relative">
            {/* @mention autocomplete popover */}
            {filteredMentions.length > 0 && (
              <div className="absolute bottom-full left-0 mb-2 z-30 w-64 rounded-xl border border-zinc-800 bg-zinc-950 p-1 shadow-2xl">
                {filteredMentions.map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() => insertMention(m.id)}
                    className="flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-xs hover:bg-zinc-900"
                  >
                    <span className="font-mono font-medium text-emerald-300">{m.label}</span>
                    <span className="text-[10px] text-zinc-500 truncate ml-2">{m.desc}</span>
                  </button>
                ))}
              </div>
            )}

            <div className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-2.5 focus-within:border-zinc-700 transition">
              {attachments.length > 0 && (
                <div className="mb-2 flex flex-wrap gap-1.5">
                  {attachments.map((att) => (
                    <span
                      key={att.id}
                      className="inline-flex items-center gap-1.5 rounded-md border border-zinc-700/80 bg-zinc-950 px-2 py-1 font-mono text-[11px] text-zinc-300"
                    >
                      <Paperclip className="h-3 w-3 text-zinc-500" />
                      <span className="max-w-[160px] truncate">{att.name}</span>
                      <button
                        type="button"
                        onClick={() =>
                          setAttachments((prev) => prev.filter((x) => x.id !== att.id))
                        }
                        className="text-zinc-500 hover:text-zinc-200"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  ))}
                </div>
              )}

              <textarea
                ref={textareaRef}
                rows={2}
                value={input}
                onChange={(e) => handleInputChange(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    if (busy) {
                      steerJob('followup');
                    } else {
                      send();
                    }
                  }
                }}
                placeholder={
                  busy
                    ? `Agent running — type a follow-up to queue or steer ${agent.toUpperCase()}...`
                    : requestPlan
                      ? `Describe what to plan with ${agent.toUpperCase()} (then approve ${builderAgent.toUpperCase()} to build)...`
                      : `Message ${agent.toUpperCase()} · type @ to mention an agent...`
                }
                className="w-full resize-none bg-transparent px-1.5 py-1 text-[13px] text-zinc-100 placeholder:text-zinc-500 focus:outline-none"
              />

              <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 pt-1.5 border-t border-zinc-800/70">
                <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                  <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    accept=".txt,.md,.py,.ts,.tsx,.js,.json,.jsonl,.csv,.yaml,.yml,.sh,.log"
                    className="hidden"
                    onChange={(e) => handleFileAttach(e.target.files)}
                  />
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200 transition"
                    title="Attach file snippet"
                  >
                    <Paperclip className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">Attach</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setMentionQuery((q) => (q === null ? '' : null))}
                    className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200 transition"
                    title="Mention agent (@agy, @claude, @gemini)"
                  >
                    <Bot className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">@{agent}</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setIncludeHistory((v) => !v)}
                    className={`rounded-md px-2 py-0.5 text-[10px] font-medium border transition ${
                      includeHistory
                        ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                        : 'border-zinc-800 text-zinc-500 hover:text-zinc-300'
                    }`}
                    title="Include recent chat memory"
                  >
                    Memory
                  </button>
                  <button
                    type="button"
                    onClick={() => setIncludeContext((v) => !v)}
                    className={`rounded-md px-2 py-0.5 text-[10px] font-medium border transition ${
                      includeContext
                        ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                        : 'border-zinc-800 text-zinc-500 hover:text-zinc-300'
                    }`}
                    title="Include lab state context"
                  >
                    Lab State
                  </button>
                </div>

                <div className="flex items-center gap-2.5">
                  <div
                    className="hidden sm:flex items-center gap-1.5 text-[10px] font-mono text-zinc-500"
                    title={`Estimated prompt context: ~${contextEstimate.total.toLocaleString()} / ${CONTEXT_WINDOW_TOKENS.toLocaleString()} tokens`}
                  >
                    <div className="h-1.5 w-12 overflow-hidden rounded-full bg-zinc-800">
                      <div
                        className={`h-full rounded-full ${
                          contextEstimate.pct > 80 ? 'bg-amber-400' : 'bg-emerald-500/70'
                        }`}
                        style={{ width: `${contextEstimate.pct}%` }}
                      />
                    </div>
                    <span>~{(contextEstimate.total / 1000).toFixed(1)}k tok</span>
                  </div>

                  {busy ? (
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={steerBusy || !input.trim()}
                        onClick={() => steerJob('followup')}
                        className="rounded-lg border border-zinc-700 bg-zinc-800 px-2.5 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-700 disabled:opacity-40 transition"
                        title="Queue follow-up for when current turn finishes"
                      >
                        Queue
                      </button>
                      <button
                        type="button"
                        disabled={steerBusy || !input.trim()}
                        onClick={() => steerJob('interrupt')}
                        className="rounded-lg bg-amber-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-40 transition"
                        title="Interrupt current turn and redirect now"
                      >
                        Steer
                      </button>
                    </div>
                  ) : (
                    <button
                      type="submit"
                      disabled={!input.trim()}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-40 transition"
                    >
                      <Send className="h-3.5 w-3.5" />
                      <span>{requestPlan ? 'Create Plan' : 'Send'}</span>
                    </button>
                  )}
                </div>
              </div>
            </div>
          </form>
        </div>
      </div>

      {/* Desktop Right Sidebar */}
      {rightOpen && (
        <aside className="hidden lg:block w-72 shrink-0 h-full">
          <ActivitySidebar
            telemetry={telemetry}
            wsConnected={wsConnected}
            agentConfigs={agentConfigs}
            activeJobs={activeJobs}
            onCancelJob={cancelJob}
            onSelectSession={setSessionId}
          />
        </aside>
      )}

      {/* Mobile Right Drawer */}
      {mobileDrawer === 'right' && (
        <aside className="fixed inset-y-0 right-0 z-50 w-80 lg:hidden">
          <ActivitySidebar
            telemetry={telemetry}
            wsConnected={wsConnected}
            agentConfigs={agentConfigs}
            activeJobs={activeJobs}
            onCancelJob={cancelJob}
            onSelectSession={(sid) => {
              setSessionId(sid);
              setMobileDrawer(null);
            }}
            onCloseMobile={() => setMobileDrawer(null)}
          />
        </aside>
      )}
    </div>
  );
}
