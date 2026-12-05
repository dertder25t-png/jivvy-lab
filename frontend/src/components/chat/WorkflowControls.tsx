import { ChevronDown, Settings2 } from 'lucide-react';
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
  includeContext: boolean;
  onChangeIncludeContext: (v: boolean) => void;
  includeHistory: boolean;
  onChangeIncludeHistory: (v: boolean) => void;
}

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
  includeContext,
  onChangeIncludeContext,
  includeHistory,
  onChangeIncludeHistory,
}: WorkflowControlsProps) {
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [workflowOpen, setWorkflowOpen] = useState(false);
  const [customModelMode, setCustomModelMode] = useState<{ planner: boolean; builder: boolean }>({
    planner: false,
    builder: false,
  });

  const wfRef = useRef<HTMLDivElement | null>(null);
  const setRef = useRef<HTMLDivElement | null>(null);

  const currentPreset = WORKFLOW_PRESETS.find((p) => p.id === workflow) || WORKFLOW_PRESETS[0];

  useEffect(() => {
    function onDocClick(e: MouseEvent) {
      if (wfRef.current && !wfRef.current.contains(e.target as Node)) {
        setWorkflowOpen(false);
      }
      if (setRef.current && !setRef.current.contains(e.target as Node)) {
        setSettingsOpen(false);
      }
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        setWorkflowOpen(false);
        setSettingsOpen(false);
      }
    }
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onKey);
    };
  }, []);

  function renderModelPicker(targetAgent: AgentChoice, slot: 'planner' | 'builder', disabled = false) {
    const presets = modelOptions[targetAgent] || [{ id: '', label: 'Default (CLI config)' }];
    const current = agentModels[targetAgent] ?? '';
    const isCustom = customModelMode[slot];

    return isCustom ? (
      <div className="flex gap-1">
        <input
          value={current}
          disabled={disabled}
          onChange={(e) => onChangeAgentModel(targetAgent, e.target.value)}
          placeholder="e.g. claude-opus-4-6"
          className="w-full rounded border border-zinc-800 bg-zinc-950 px-2 py-1 font-mono text-xs text-zinc-200"
        />
        <button
          type="button"
          onClick={() => setCustomModelMode((p) => ({ ...p, [slot]: false }))}
          className="rounded border border-zinc-800 bg-zinc-950 px-2 text-[10px] text-zinc-400 hover:text-zinc-200"
        >
          List
        </button>
      </div>
    ) : (
      <select
        value={presets.some((p) => p.id === current) ? current : '__custom__'}
        disabled={disabled}
        onChange={(e) => {
          if (e.target.value === '__custom__') {
            setCustomModelMode((p) => ({ ...p, [slot]: true }));
          } else {
            onChangeAgentModel(targetAgent, e.target.value);
          }
        }}
        className="w-full rounded border border-zinc-800 bg-zinc-950 px-2 py-1 text-xs text-zinc-200 disabled:opacity-40"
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
    <div className="flex items-center gap-1.5">
      {/* Compact Workflow Selector */}
      <div ref={wfRef} className="relative">
        <button
          type="button"
          onClick={() => {
            setWorkflowOpen((v) => !v);
            setSettingsOpen(false);
          }}
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/90 px-2.5 py-1.5 text-xs font-medium text-zinc-100 hover:border-zinc-700 transition"
        >
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
          <span>{currentPreset.label}</span>
          <span className="hidden sm:inline text-[10px] font-mono text-zinc-500">
            · {agent.toUpperCase()}
          </span>
          <ChevronDown className="h-3.5 w-3.5 text-zinc-400" />
        </button>

        {workflowOpen && (
          <div className="absolute left-0 top-full mt-1.5 z-30 w-64 rounded-xl border border-zinc-800 bg-zinc-950 p-1.5 shadow-2xl">
            <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
              Workflow Preset
            </div>
            {WORKFLOW_PRESETS.map((p) => {
              const active = p.id === workflow;
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => {
                    onSelectWorkflow(p.id);
                    setWorkflowOpen(false);
                  }}
                  className={`flex w-full flex-col items-start rounded-lg px-2.5 py-1.5 text-left transition ${
                    active ? 'bg-zinc-800 text-zinc-100' : 'text-zinc-300 hover:bg-zinc-900'
                  }`}
                >
                  <div className="flex w-full items-center justify-between text-xs font-medium">
                    <span>{p.label}</span>
                    {p.requestPlan && (
                      <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[9px] text-zinc-400">
                        plan
                      </span>
                    )}
                  </div>
                  <span className="text-[10px] text-zinc-500">{p.shortDesc}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Compact Settings Popover */}
      <div ref={setRef} className="relative">
        <button
          type="button"
          onClick={() => {
            setSettingsOpen((v) => !v);
            setWorkflowOpen(false);
          }}
          className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs transition ${
            settingsOpen
              ? 'border-emerald-500/40 bg-zinc-800 text-zinc-100'
              : 'border-zinc-800 bg-zinc-900/90 text-zinc-300 hover:border-zinc-700 hover:text-zinc-100'
          }`}
          title="Agent, model & permission settings"
        >
          <Settings2 className="h-3.5 w-3.5" />
          <span className="hidden md:inline font-mono text-[11px] text-zinc-400">
            {permissionMode}
          </span>
        </button>

        {settingsOpen && (
          <div className="absolute right-0 sm:left-0 sm:right-auto top-full mt-1.5 z-30 w-80 rounded-xl border border-zinc-800 bg-zinc-950 p-3.5 shadow-2xl space-y-3">
            <div className="flex items-center justify-between border-b border-zinc-800/80 pb-2">
              <span className="text-xs font-semibold text-zinc-200">Agent & Context Settings</span>
              <span className="font-mono text-[10px] text-zinc-500">{currentPreset.label}</span>
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <label className="space-y-1">
                <span className="block text-[10px] uppercase tracking-wider text-zinc-500">
                  {currentPreset.requestPlan ? 'Planner Agent' : 'Primary Agent'}
                </span>
                <select
                  value={agent}
                  onChange={(e) => onChangeAgent(e.target.value as AgentChoice)}
                  className="w-full rounded border border-zinc-800 bg-zinc-900 px-2 py-1 text-xs text-zinc-200"
                >
                  <option value="agy">Antigravity (agy)</option>
                  <option value="claude">Claude</option>
                  <option value="gemini">Gemini CLI</option>
                </select>
              </label>

              <div className="space-y-1">
                <span className="block text-[10px] uppercase tracking-wider text-zinc-500">
                  Model
                </span>
                {renderModelPicker(agent, 'planner')}
              </div>

              <label className="space-y-1">
                <span className="block text-[10px] uppercase tracking-wider text-zinc-500">
                  Builder Agent
                </span>
                <select
                  value={builderAgent}
                  disabled={!currentPreset.requestPlan}
                  onChange={(e) => onChangeBuilderAgent(e.target.value as AgentChoice)}
                  className="w-full rounded border border-zinc-800 bg-zinc-900 px-2 py-1 text-xs text-zinc-200 disabled:opacity-40"
                >
                  <option value="claude">Claude</option>
                  <option value="agy">Antigravity (agy)</option>
                  <option value="gemini">Gemini CLI</option>
                </select>
              </label>

              <div className="space-y-1">
                <span className="block text-[10px] uppercase tracking-wider text-zinc-500">
                  Builder Model
                </span>
                {renderModelPicker(builderAgent, 'builder', !currentPreset.requestPlan)}
              </div>
            </div>

            <label className="block space-y-1">
              <span className="block text-[10px] uppercase tracking-wider text-zinc-500">
                Permission Mode
              </span>
              <select
                value={permissionMode}
                onChange={(e) => onChangePermissionMode(e.target.value as PermChoice)}
                className="w-full rounded border border-zinc-800 bg-zinc-900 px-2 py-1.5 text-xs text-zinc-200"
              >
                <option value="plan">Plan (No Tools / Read-only)</option>
                <option value="acceptEdits">Accept Edits (Approve Destructive)</option>
                <option value="auto">Auto (Allow Tools)</option>
              </select>
            </label>

            <div className="flex items-center justify-between pt-2 border-t border-zinc-800/80 text-xs text-zinc-300">
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={includeHistory}
                  onChange={(e) => onChangeIncludeHistory(e.target.checked)}
                  className="accent-emerald-500"
                />
                <span>Chat Memory</span>
              </label>
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={includeContext}
                  onChange={(e) => onChangeIncludeContext(e.target.checked)}
                  className="accent-emerald-500"
                />
                <span>Lab State</span>
              </label>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
