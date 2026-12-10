import { ClipboardList, MessageSquare } from 'lucide-react';
import { ModelPicker } from './ModelPicker';
import { PERM_LEVELS, type ModelCatalog, type PermLevel, type Selection } from './modelCatalog';
import { WORKFLOW_PRESETS, type WorkflowPresetId } from './types';

interface WorkflowControlsProps {
  workflow: WorkflowPresetId;
  onSelectWorkflow: (preset: WorkflowPresetId) => void;
  catalog: ModelCatalog;
  model: Selection;
  onChangeModel: (sel: Selection) => void;
  perm: PermLevel;
  onChangePerm: (perm: PermLevel) => void;
  builder: Selection;
  onChangeBuilder: (sel: Selection) => void;
  auditMode?: 'smart' | 'always' | 'skip';
  onChangeAuditMode?: (mode: 'smart' | 'always' | 'skip') => void;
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
  catalog,
  model,
  onChangeModel,
  perm,
  onChangePerm,
  builder,
  onChangeBuilder,
  auditMode = 'smart',
  onChangeAuditMode,
  onRefreshModels,
  refreshingModels = false,
  contextBudget = null,
  onCompactSession,
  compacting = false,
}: WorkflowControlsProps) {
  const currentPreset = WORKFLOW_PRESETS.find((p) => p.id === workflow) || WORKFLOW_PRESETS[0];
  const isPlanMode = currentPreset.requestPlan;
  const subPresets = WORKFLOW_PRESETS.filter((p) =>
    isPlanMode ? PLAN_PRESETS.includes(p.id) : CHAT_PRESETS.includes(p.id)
  );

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
        title={`Style: ${currentPreset.shortDesc}`}
        aria-label="Style"
        className="rounded-lg border border-zinc-800 bg-zinc-900/90 px-2 py-1 text-[11px] text-zinc-300 hover:border-zinc-700 focus:outline-none"
      >
        {subPresets.map((p) => (
          <option key={p.id} value={p.id}>
            {p.label}
          </option>
        ))}
      </select>

      {/* One model picker (agent + model + effort) */}
      <ModelPicker
        catalog={catalog}
        value={model}
        onChange={onChangeModel}
        title="Model"
        onRefresh={onRefreshModels}
        refreshing={refreshingModels}
      />

      {/* Permission level */}
      <select
        value={perm}
        onChange={(e) => onChangePerm(e.target.value as PermLevel)}
        title={PERM_LEVELS.find((p) => p.id === perm)?.hint}
        aria-label="Permissions"
        className="rounded-lg border border-zinc-800 bg-zinc-900/90 px-2 py-1 text-[11px] text-zinc-300 hover:border-zinc-700 focus:outline-none"
      >
        {PERM_LEVELS.map((p) => (
          <option key={p.id} value={p.id}>
            {p.label}
          </option>
        ))}
      </select>

      {/* Plan mode only: who builds once the plan is approved */}
      {isPlanMode && (
        <div
          className="inline-flex flex-wrap items-center gap-1.5 rounded-lg border border-amber-500/30 bg-amber-500/5 px-2 py-0.5"
          title="In Plan mode the model above writes the plan; this model builds it after you approve"
        >
          <span className="text-[10px] font-medium uppercase tracking-wider text-amber-300/90">
            Plan mode: builder model
          </span>
          <ModelPicker
            catalog={catalog}
            value={builder}
            onChange={onChangeBuilder}
            title="Builder model"
            onRefresh={onRefreshModels}
            refreshing={refreshingModels}
          />
          {onChangeAuditMode && (
            <select
              value={auditMode}
              onChange={(e) => onChangeAuditMode(e.target.value as 'smart' | 'always' | 'skip')}
              title="How thoroughly the finished build is audited"
              aria-label="Audit policy"
              className="rounded-lg border border-zinc-800 bg-zinc-900/90 px-2 py-1 text-[11px] text-zinc-300"
            >
              <option value="smart">Audit: smart</option>
              <option value="always">Audit: always full</option>
              <option value="skip">Audit: skip</option>
            </select>
          )}
        </div>
      )}

      <div className="relative">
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

      </div>
    </div>
  );
}
