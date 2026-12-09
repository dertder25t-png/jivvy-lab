import {
  Activity,
  ArrowRight,
  BarChart3,
  Brain,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FileCode2,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  Wrench,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import type { ChatMessage } from '../../types';
import type { LiveEvent, MessageMeta } from './types';

export function EventRow({ evt }: { evt: LiveEvent }) {
  if (evt.type === 'phase') {
    return (
      <div className="flex items-center gap-1.5 text-[11px] font-medium text-emerald-300">
        <Activity className="h-3 w-3 shrink-0" />
        <span>{evt.text}</span>
      </div>
    );
  }
  if (evt.type === 'tool_use') {
    return (
      <div className="flex items-start gap-1.5 text-[11px] text-amber-300/90 font-mono">
        <Wrench className="h-3 w-3 mt-0.5 shrink-0" />
        <span className="break-all">
          <strong>{evt.name}</strong>
          {evt.detail ? `: ${evt.detail}` : ''}
        </span>
      </div>
    );
  }
  if (evt.type === 'tool_result') {
    return (
      <div className="flex items-start gap-1.5 text-[10px] text-zinc-400 font-mono pl-4">
        <Terminal className="h-2.5 w-2.5 mt-0.5 shrink-0" />
        <span className="truncate">{evt.detail || `${evt.name} completed`}</span>
      </div>
    );
  }
  if (evt.type === 'thinking') {
    return (
      <div className="flex items-start gap-1.5 text-[11px] text-sky-300/80 italic">
        <Brain className="h-3 w-3 mt-0.5 shrink-0" />
        <span className="line-clamp-2">{evt.text}</span>
      </div>
    );
  }
  if (evt.type === 'heartbeat') {
    return (
      <div
        className={`flex items-center gap-1.5 text-[10px] font-mono ${
          evt.stalled ? 'text-amber-300' : 'text-zinc-500'
        }`}
      >
        {evt.stalled ? (
          <ShieldAlert className="h-3 w-3 shrink-0 text-amber-400" />
        ) : (
          <Activity className="h-2.5 w-2.5 shrink-0 text-emerald-500/70" />
        )}
        <span>{evt.text || 'Working...'}</span>
      </div>
    );
  }
  if (evt.type === 'error') {
    return <div className="text-[11px] text-rose-400 font-mono">{evt.text}</div>;
  }
  if (evt.type === 'log' && evt.text) {
    return <div className="text-[10px] text-zinc-500 font-mono truncate">{evt.text}</div>;
  }
  if (evt.type === 'text_delta') return null;
  // Status / system style events (auto-resumed, retrying, context rotated, and any unknown type).
  const label = (evt.text || evt.detail || evt.status || '').trim();
  const kind = String(evt.type || '').toLowerCase();
  const isResume = /resum/.test(kind);
  const isRetry = /retry|retrying/.test(kind);
  const isRotate = /rotat|compact/.test(kind);
  if (!label && !isResume && !isRetry && !isRotate) {
    return (
      <div className="text-[10px] text-zinc-500 font-mono truncate">
        {evt.type}
      </div>
    );
  }
  const tone = isRetry
    ? 'border-amber-500/30 bg-amber-500/10 text-amber-200'
    : isRotate
      ? 'border-sky-500/30 bg-sky-500/10 text-sky-200'
      : isResume
        ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200'
        : 'border-zinc-700 bg-zinc-800/50 text-zinc-300';
  const defaultLabel = isResume
    ? 'Auto-resumed'
    : isRetry
      ? 'Retrying'
      : isRotate
        ? 'Context rotated'
        : evt.type;
  return (
    <div className={`flex items-start gap-1.5 rounded border px-2 py-1 text-[11px] ${tone}`}>
      <Activity className="h-3 w-3 mt-0.5 shrink-0" />
      <span className="break-words min-w-0">
        {label ? `${isResume || isRetry || isRotate ? defaultLabel + ': ' : ''}${label}` : defaultLabel}
      </span>
    </div>
  );
}

export function ToolTraceCollapsible({
  trace,
  defaultOpen = false,
  labelPrefix = 'Activity',
}: {
  trace: LiveEvent[];
  defaultOpen?: boolean;
  labelPrefix?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);
  if (!trace || trace.length === 0) return null;

  const toolCount = trace.filter((e) => e.type === 'tool_use').length;
  const thinkCount = trace.filter((e) => e.type === 'thinking').length;
  const errCount = trace.filter((e) => e.type === 'error').length;

  return (
    <div className="rounded-md border border-zinc-800/80 bg-zinc-900/40 px-2.5 py-1.5">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-2 text-[11px] text-zinc-400 hover:text-zinc-200 transition"
      >
        <span className="flex items-center gap-1.5">
          {open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
          <span className="font-medium text-zinc-300">{labelPrefix}</span>
          <span className="text-zinc-500">
            {trace.length} step{trace.length === 1 ? '' : 's'}
            {toolCount > 0 ? ` · ${toolCount} tool${toolCount === 1 ? '' : 's'}` : ''}
            {thinkCount > 0 ? ` · ${thinkCount} thought${thinkCount === 1 ? '' : 's'}` : ''}
            {errCount > 0 ? ` · ${errCount} error${errCount === 1 ? '' : 's'}` : ''}
          </span>
        </span>
        <span className="text-[10px] text-zinc-500">{open ? 'Hide' : 'Expand'}</span>
      </button>
      {open && (
        <div className="mt-2 space-y-1 border-t border-zinc-800/70 pt-2 max-h-56 overflow-y-auto">
          {trace.map((evt, idx) => (
            <EventRow key={idx} evt={evt} />
          ))}
        </div>
      )}
    </div>
  );
}

const EDIT_TOOL_NAMES = new Set(['Edit', 'Write', 'MultiEdit', 'write_file', 'edit_file', 'replace_file_content']);

export function extractChangedFiles(trace: LiveEvent[], content: string): string[] {
  const files = new Set<string>();
  for (const evt of trace) {
    if (evt.type === 'tool_use' && evt.name && EDIT_TOOL_NAMES.has(evt.name) && evt.detail) {
      const m = /(?:file_path|path|TargetFile)[=:]\s*([^\s,;]+)/i.exec(evt.detail) || /^([^\s,;:]+\.[a-zA-Z0-9]+)/.exec(evt.detail.trim());
      if (m?.[1]) files.add(m[1].replace(/['"]/g, ''));
    }
  }
  const diffMatches = content.matchAll(/^(?:\+\+\+ b\/|diff --git a\/[^\s]+ b\/)([^\s\n]+)/gm);
  for (const m of diffMatches) {
    if (m[1]) files.add(m[1]);
  }
  return Array.from(files).slice(0, 12);
}

export function FileChangesCard({ trace, content }: { trace: LiveEvent[]; content: string }) {
  const files = useMemo(() => extractChangedFiles(trace, content), [trace, content]);
  if (files.length === 0) return null;

  return (
    <div className="rounded-md border border-zinc-800 bg-zinc-900/50 px-3 py-2">
      <div className="flex items-center gap-1.5 text-[11px] font-medium text-zinc-300 mb-1.5">
        <FileCode2 className="h-3.5 w-3.5 text-sky-400" />
        <span>Files Modified ({files.length})</span>
      </div>
      <div className="flex flex-wrap gap-1.5">
        {files.map((f) => (
          <span
            key={f}
            className="rounded border border-zinc-800 bg-zinc-950 px-2 py-0.5 font-mono text-[10px] text-zinc-300"
          >
            {f}
          </span>
        ))}
      </div>
    </div>
  );
}

interface ExtractedMetric {
  label: string;
  value: string;
}

export function extractBenchmarks(content: string): ExtractedMetric[] {
  const metrics: ExtractedMetric[] = [];
  const patterns: Array<{ label: string; regex: RegExp; suffix?: string }> = [
    { label: 'Pass Rate', regex: /\bpass_rate["']?\s*[:=]\s*([0-9.]+%?)/i },
    { label: 'Accuracy', regex: /\baccuracy["']?\s*[:=]\s*([0-9.]+%?)/i },
    { label: 'Speed', regex: /\btokens_per_sec["']?\s*[:=]\s*([0-9.]+)/i, suffix: ' tok/s' },
    { label: 'Peak VRAM', regex: /\bpeak_vram_mb["']?\s*[:=]\s*([0-9.]+)/i, suffix: ' MB' },
    { label: 'Avg Latency', regex: /\bavg_seconds["']?\s*[:=]\s*([0-9.]+)/i, suffix: 's' },
  ];
  for (const p of patterns) {
    const m = p.regex.exec(content);
    if (m?.[1]) {
      metrics.push({ label: p.label, value: `${m[1]}${p.suffix || ''}` });
    }
  }
  return metrics;
}

export function BenchmarkCard({ content }: { content: string }) {
  const metrics = useMemo(() => extractBenchmarks(content), [content]);
  if (metrics.length < 2) return null;

  return (
    <div className="rounded-md border border-zinc-800 bg-zinc-900/50 px-3 py-2">
      <div className="flex items-center gap-1.5 text-[11px] font-medium text-zinc-300 mb-1.5">
        <BarChart3 className="h-3.5 w-3.5 text-emerald-400" />
        <span>Benchmark Snapshot</span>
      </div>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
        {metrics.map((m) => (
          <div key={m.label} className="rounded border border-zinc-800/80 bg-zinc-950/70 px-2.5 py-1.5">
            <div className="text-[10px] text-zinc-500">{m.label}</div>
            <div className="font-mono text-xs font-semibold text-zinc-100">{m.value}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function HandoffCard({ msg, meta }: { msg: ChatMessage; meta: MessageMeta }) {
  const isAudit = msg.content.startsWith('[AUDIT]') || meta.role === 'Implementation Auditor';
  const isBuilder = meta.role === 'Implementation Engineer';
  if (!isAudit && !isBuilder) return null;

  return (
    <div className="flex items-center justify-between gap-2 rounded-md border border-zinc-800/90 bg-zinc-900/50 px-3 py-1.5 text-[11px]">
      <div className="flex items-center gap-2 text-zinc-300">
        {isAudit ? (
          <ShieldCheck className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
        ) : (
          <ArrowRight className="h-3.5 w-3.5 text-amber-400 shrink-0" />
        )}
        <span className="font-medium">
          {isAudit ? 'Agent Handoff: Audit Review' : 'Agent Handoff: Implementation'}
        </span>
        <span className="text-zinc-500 font-mono text-[10px]">
          {msg.sender.toUpperCase()}
          {meta.model ? ` (${meta.model})` : ''}
        </span>
      </div>
      <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-400">
        {isAudit ? 'Audited' : 'Built'}
      </span>
    </div>
  );
}

export function PlanApprovalCard({
  msg,
  meta,
  busy,
  builderAgent,
  builderModel,
  onDelegate,
}: {
  msg: ChatMessage;
  meta: MessageMeta;
  busy: boolean;
  builderAgent: string;
  builderModel?: string;
  onDelegate: (msgId: number) => void;
}) {
  const [confirming, setConfirming] = useState(false);
  if (msg.plan_status === 'none') return null;

  const targetBuilder = meta.builder_agent || builderAgent;
  const targetModel = builderModel || meta.builder_model;

  const statusStyles: Record<string, string> = {
    proposed: 'border-amber-500/30 bg-amber-500/5 text-amber-300',
    delegated: 'border-sky-500/30 bg-sky-500/5 text-sky-300',
    implemented: 'border-emerald-500/30 bg-emerald-500/5 text-emerald-300',
    audited: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300',
  };

  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs">
          <ShieldAlert className="h-3.5 w-3.5 text-amber-400" />
          <span className="font-medium text-zinc-200">Execution Plan</span>
          <span className="font-mono text-[10px] text-zinc-500">
            → {targetBuilder.toUpperCase()}
            {targetModel ? ` (${targetModel})` : ''}
          </span>
        </div>
        <span
          className={`rounded border px-2 py-0.5 text-[10px] font-medium capitalize ${
            statusStyles[msg.plan_status] || 'border-zinc-700 bg-zinc-800 text-zinc-300'
          }`}
        >
          {msg.plan_status}
        </span>
      </div>

      {msg.plan_status === 'proposed' && (
        <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-zinc-800/70">
          <span className="text-[11px] text-zinc-400">
            Requires approval before {targetBuilder.toUpperCase()} applies edits & runs audit.
          </span>
          {!confirming ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => setConfirming(true)}
              className="inline-flex items-center gap-1.5 rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50 transition"
            >
              <CheckCircle2 className="h-3.5 w-3.5" />
              Approve & Delegate
            </button>
          ) : (
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setConfirming(false);
                  onDelegate(msg.id);
                }}
                className="inline-flex items-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                Confirm Build
              </button>
              <button
                type="button"
                onClick={() => setConfirming(false)}
                className="rounded-md border border-zinc-700 px-2.5 py-1 text-xs text-zinc-300 hover:bg-zinc-800"
              >
                Cancel
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
