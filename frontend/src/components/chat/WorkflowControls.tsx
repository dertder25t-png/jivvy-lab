import { ChevronDown, ClipboardList, MessageSquare, RefreshCw, Settings2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import {
  WORKFLOW_PRESETS,
  type AgentChoice,
  type ModelOption,
  type PermChoice,
  type WorkflowPresetId,
} from './types';

interface WorkflowControlsProps {
  workflow: WorkflowPresetId;
  onSelectWorkflow: (preset: WorkflowPresetId) => void;
  agent: AgentChoice;
  onChangeAgent: (agent: AgentChoice) => void;
  builderAgent: AgentChoice;
  onChangeBuilderAgent: (agent: AgentChoice) => void;
  permissionMode: PermChoice;
  onChangePermissionMode: (perm: PermChoice) => void;
  agentModels: Record<AgentChoice, string>;
  onChangeAgentModel: (target: AgentChoice, model: string) => void;
  modelOptions: Record<string, ModelOption[]>;
  auditMode?: 'smart' | 'always' | 'skip';
  onChangeAuditMode?: (mode: 'smart' | 'always' | 'skip') => void;
  builderEffort?: '' | 'low' | 'medium' | 'high';
  onChangeBuilderEffort?: (effort: '' | 'low' | 'medium' | 'high') => void;
  onRefreshModels?: () => void;
  refreshingModels?: boolean;
  contextBudget?: { estimated_tokens: number; token_limit: number; pct_used: number } | null;
  onCompactSession?: () => void;
  compacting?: boolean;
}

const CHAT_PRESETS: WorkflowPresetId[] = ['chat', 'research', 'audit'];
const PLAN_PRESETS: WorkflowPresetId[] = ['build', 'experiment', 'debate', 'autonomous'];

export function WorkflowControls({
  workflow,
  onSelectWorkflow,
  agent,
  onChangeAgent,
  builderAgent,
  onChangeBuilderAgent,
  permissionMode,
  onChangePermissionMode,
  agentModels,
  onChangeAgentModel,
  modelOptions,
  auditMode = 'smart',
  onChangeAuditMode,
  builderEffort = '',
  onChangeBuilderEffort,
  onRefreshModels,
  refreshingModels = false,
  contextBudget = null,
  onCompactSession,
  compacting = false,
}: WorkflowControlsProps) {
  const [builderOpen, setBuilderOpen] = useState(false);
  const [customModelMode, setCustomModelMode] = useState<{ primary: boolean; builder: boolean }>({
    primary: false,
    builder: false,
  });

  const builderRef = useRef<HTMLDivElement | null>(null);
  const currentPreset = WORKFLOW_PRESETS.find((p) => p.id === workflow) || WORKFLOW_PRESETS[0];
  const isPlanMode = currentPreset.requestPlan;
  const subPresets = WORKFLOW_PRESETS.filter((p) =>
    isPlanMode ? PLAN_PRESETS.includes(p.id) : CHAT_PRESETS.includes(p.id)
  );

  useEffect(() => {
    function onDocClick(e: MouseEvent) {
      if (builderRef.current && !builderRef.current.contains(e.target as Node)) {
        setBuilderOpen(false);
      }
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        setBuilderOpen(false);
      }
    }
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onKey);
    };
  }, []);

  const primaryPresets = modelOptions[agent] || [{ id: '', label: 'Default (CLI config)' }];
  const currentPrimaryModel = agentModels[agent] ?? '';

  function renderModelSelect(
    targetAgent: AgentChoice,
    slot: 'primary' | 'builder',
    compact = false
  ) {
    const presets = modelOptions[targetAgent] || [{ id: '', label: 'Default (CLI config)' }];
    const current = agentModels[targetAgent] ?? '';
    const isCustom = customModelMode[slot];

    if (isCustom) {
      return (
        <div className="flex items-center gap-1">
          <input
            value={current}
            onChange={(e) => onChangeAgentModel(targetAgent, e.target.value)}
            placeholder="model-id"
            className={`${
              compact ? 'w-32' : 'w-full'
            } rounded-md border border-zinc-800 bg-zinc-950 px-2 py-1 font-mono text-[11px] text-zinc-200 focus:border-zinc-700 focus:outline-none`}
          />
          <button
            type="button"
            onClick={() => setCustomModelMode((p) => ({ ...p, [slot]: false }))}
            className="rounded border border-zinc-800 bg-zinc-900 px-1.5 py-1 text-[10px] text-zinc-400 hover:text-zinc-200"
          >
            List
          </button>
        </div>
      );
    }

    return (
      <select
        value={presets.some((p) => p.id === current) ? current : '__custom__'}
        onChange={(e) => {
          if (e.target.value === '__custom__') {
            setCustomModelMode((p) => ({ ...p, [slot]: true }));
          } else {
            onChangeAgentModel(targetAgent, e.target.value);
          }
        }}
        title={`Select ${targetAgent.toUpperCase()} model`}
        className={`${
          compact ? 'max-w-[175px]' : 'w-full'
        } rounded-lg border border-zinc-800 bg-zinc-900/90 px-2 py-1 text-[11px] text-zinc-200 hover:border-zinc-700 focus:border-emerald-500/40 focus:outline-none truncate`}
      >
        {presets.map((p) => (
          <option key={p.id || 'default'} value={p.id}>
            {p.label}
          </option>
        ))}
        {!presets.some((p) => p.id === current) && current && (
          <option value={current}>{current}</option>
        )}
        <option value="__custom__">Custom model ID...</option>
      </select>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5 min-w-0">
      {/* Clear Chat vs Plan Mode Switch */}
      <div
        className="inline-flex items-center rounded-lg border border-zinc-800 bg-zinc-900/80 p-0.5"
        role="group"
        aria-label="Interaction mode"
      >
        <button
          type="button"
          onClick={() => {
            if (isPlanMode) onSelectWorkflow('chat');
          }}
          className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
            !isPlanMode
              ? 'bg-emerald-600/90 text-white shadow-xs'
              : 'text-zinc-400 hover:text-zinc-200'
          }`}
          title="Direct conversation mode (no plan-approval gate)"
        >
          <MessageSquare className="h-3 w-3" />
          <span>Chat</span>
        </button>
        <button
          type="button"
          onClick={() => {
            if (!isPlanMode) onSelectWorkflow('build');
          }}
          className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
            isPlanMode
              ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
              : 'text-zinc-400 hover:text-zinc-200'
          }`}
          title="Structured Plan → Approve → Build → Audit workflow"
        >
          <ClipboardList className="h-3 w-3" />
          <span>Plan</span>
        </button>
      </div>

      {/* Sub-style selector for the active mode */}
      <select
        value={workflow}
        onChange={(e) => onSelectWorkflow(e.target.value as WorkflowPresetId)}
        title={currentPreset.shortDesc}
        className="rounded-lg border border-zinc-800 bg-zinc-900/90 px-2 py-1 text-[11px] text-zinc-300 hover:border-zinc-700 focus:outline-none"
      >
        {subPresets.map((p) => (
          <option key={p.id} value={p.id}>
            {p.label}
          </option>
        ))}
      </select>

      {/* Primary Agent Selector */}
      <select
        value={agent}
        onChange={(e) => {
          setCustomModelMode((p) => ({ ...p, primary: false }));
          onChangeAgent(e.target.value as AgentChoice);
        }}
        title="Active agent"
        className="rounded-lg border border-zinc-800 bg-zinc-900/90 px-2 py-1 text-[11px] font-medium text-zinc-100 hover:border-zinc-700 focus:outline-none"
      >
        <option value="agy">AGY</option>
        <option value="claude">Claude</option>
        <option value="gemini">Gemini</option>
      </select>

      {/* Direct Model Selector (always visible for AGY, Claude, Gemini) */}
      <div className="flex items-center gap-1">
        {renderModelSelect(agent, 'primary', true)}
        {!primaryPresets.some((p) => p.id === currentPrimaryModel) && currentPrimaryModel && (
          <span className="hidden xl:inline font-mono text-[10px] text-zinc-500">custom</span>
        )}
      </div>

      {/* Permission Mode Selector */}
      <select
        value={permissionMode}
        onChange={(e) => onChangePermissionMode(e.target.value as PermChoice)}
        title="Tool permission mode"
        className="rounded-lg border border-zinc-800 bg-zinc-900/90 px-2 py-1 font-mono text-[11px] text-zinc-300 hover:border-zinc-700 focus:outline-none"
      >
        <option value="auto">auto</option>
        <option value="acceptEdits">acceptEdits</option>
        <option value="plan">read-only</option>
      </select>

      {/* Builder / Advanced Popover (always accessible, highlighted in Plan mode) */}
      <div ref={builderRef} className="relative">
        <button
          type="button"
          onClick={() => setBuilderOpen((v) => !v)}
          className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] transition ${
            builderOpen
              ? 'border-emerald-500/40 bg-zinc-800 text-zinc-100'
              : isPlanMode
                ? 'border-amber-500/30 bg-amber-500/5 text-amber-200 hover:border-amber-500/50'
                : 'border-zinc-800 bg-zinc-900/90 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200'
          }`}
          title="Builder agent, builder model & refresh model list"
        >
          {isPlanMode ? (
            <>
              <span className="text-[10px] text-amber-300/80">Builder:</span>
              <span className="font-mono font-medium">{builderAgent.toUpperCase()}</span>
              <ChevronDown className="h-3 w-3" />
            </>
          ) : (
            <Settings2 className="h-3.5 w-3.5" />
          )}
        </button>

        {contextBudget && (
          <div
            className="hidden sm:flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-2 py-1 text-[10px]"
            title={`Estimated ${contextBudget.estimated_tokens.toLocaleString()} / ${contextBudget.token_limit.toLocaleString()} tokens`}
          >
            <span className="text-zinc-500">Ctx</span>
            <div className="h-1.5 w-14 overflow-hidden rounded-full bg-zinc-800">
              <div
                className={`h-full transition-all ${
                  contextBudget.pct_used >= 80
                    ? 'bg-red-400'
                    : contextBudget.pct_used >= 50
                      ? 'bg-amber-400'
                      : 'bg-emerald-400'
                }`}
                style={{ width: `${Math.min(100, Math.max(2, contextBudget.pct_used))}%` }}
              />
            </div>
            <span className="font-mono text-zinc-300">{Math.round(contextBudget.pct_used)}%</span>
            {onCompactSession && (
              <button
                type="button"
                onClick={onCompactSession}
                disabled={compacting}
                className="ml-0.5 rounded border border-zinc-700 bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-200 hover:bg-zinc-700 disabled:opacity-50"
                title="Summarize older turns and reset active thread"
              >
                {compacting ? '...' : 'Compact'}
              </button>
            )}
          </div>
        )}

        {builderOpen && (
          <div className="absolute right-0 sm:left-0 sm:right-auto top-full mt-1.5 z-30 w-72 rounded-xl border border-zinc-800 bg-zinc-950 p-3 shadow-2xl space-y-3">
            <div className="flex items-center justify-between border-b border-zinc-800/80 pb-2">
              <span className="text-xs font-semibold text-zinc-200">
                {isPlanMode ? 'Plan Builder & Models' : 'Model & Builder Options'}
              </span>
              {onRefreshModels && (
                <button
                  type="button"
                  onClick={onRefreshModels}
                  disabled={refreshingModels}
                  className="inline-flex items-center gap-1 rounded border border-zinc-800 bg-zinc-900 px-2 py-0.5 text-[10px] text-zinc-300 hover:bg-zinc-800 disabled:opacity-50"
                  title="Refresh live AGY model list"
                >
                  <RefreshCw className={`h-2.5 w-2.5 ${refreshingModels ? 'animate-spin' : ''}`} />
                  Refresh AGY
                </button>
              )}
            </div>

            <div className="space-y-2">
              <label className="block space-y-1">
                <span className="block text-[10px] uppercase tracking-wider text-zinc-500">
                  Plan Builder Agent
                </span>
                <select
                  value={builderAgent}
                  onChange={(e) => onChangeBuilderAgent(e.target.value as AgentChoice)}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2 py-1 text-xs text-zinc-200"
                >
                  <option value="claude">Claude (Builder)</option>
                  <option value="agy">Antigravity (agy)</option>
                  <option value="gemini">Gemini CLI</option>
                </select>
              </label>

              <div className="space-y-1">
                <span className="block text-[10px] uppercase tracking-wider text-zinc-500">
                  Builder Model
                </span>
                {renderModelSelect(builderAgent, 'builder', false)}
              </div>

              {onChangeAuditMode && (
                <div className="grid grid-cols-2 gap-2 pt-1">
                  <label className="block space-y-1">
                    <span className="block text-[10px] uppercase tracking-wider text-zinc-500">
                      Audit Policy
                    </span>
                    <select
                      value={auditMode}
                      onChange={(e) => onChangeAuditMode(e.target.value as 'smart' | 'always' | 'skip')}
                      className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-200"
                    >
                      <option value="smart">Smart (Fast)</option>
                      <option value="always">Always Full</option>
                      <option value="skip">Skip Audit</option>
                    </select>
                  </label>
                  {onChangeBuilderEffort && (
                    <label className="block space-y-1">
                      <span className="block text-[10px] uppercase tracking-wider text-zinc-500">
                        Builder Effort
                      </span>
                      <select
                        value={builderEffort}
                        onChange={(e) =>
                          onChangeBuilderEffort(e.target.value as '' | 'low' | 'medium' | 'high')
                        }
                        className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-200"
                      >
                        <option value="">Auto</option>
                        <option value="low">Low (Cheapest)</option>
                        <option value="medium">Medium</option>
                        <option value="high">High</option>
                      </select>
                    </label>
                  )}
                </div>
              )}
            </div>

            <p className="text-[10px] text-zinc-500 leading-relaxed">
              {isPlanMode
                ? 'Plan mode proposes an execution plan first; you approve before Builder applies edits & runs audit.'
                : 'Chat mode streams directly with full conversation continuity across turns.'}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
