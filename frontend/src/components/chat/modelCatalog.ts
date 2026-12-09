import type { AgentChoice } from './types';

export type SpeedTag = 'fast' | 'balanced' | 'deep';
export type PermLevel = 'ask' | 'edits' | 'full';
export type Effort = '' | 'low' | 'medium' | 'high' | 'xhigh';

export interface CatalogModel {
  key: string;
  agent: AgentChoice;
  model: string;
  label: string;
  group: string;
  hint: string;
  speed: SpeedTag;
  supports_effort: boolean;
  efforts: Effort[];
  default_effort: Effort;
  effort_models: Record<string, string>;
  available: boolean;
}

export interface ModelCatalog {
  models: CatalogModel[];
  default_key: string;
  permission_modes: Record<string, Record<PermLevel, string>>;
}

export const PERM_LEVELS: { id: PermLevel; label: string; hint: string }[] = [
  { id: 'ask', label: 'Ask before acting', hint: 'Read-only: the agent cannot edit files or run tools' },
  { id: 'edits', label: 'Auto-approve edits', hint: 'File edits go through without prompting' },
  { id: 'full', label: 'Full autonomy', hint: 'Edits and commands run without asking' },
];

export const DEFAULT_MODEL_KEY = 'claude:sonnet-5-5';

const claude = (slug: string, model: string, label: string, hint: string, speed: SpeedTag): CatalogModel => ({
  key: `claude:${slug}`, agent: 'claude', model, label, group: 'Claude', hint, speed,
  supports_effort: false, efforts: [], default_effort: '', effort_models: {}, available: true,
});

/** Used until /api/agents/catalog answers (or if it fails). */
export const FALLBACK_CATALOG: ModelCatalog = {
  default_key: DEFAULT_MODEL_KEY,
  permission_modes: {
    claude: { ask: 'default', edits: 'acceptEdits', full: 'bypassPermissions' },
    agy: { ask: 'plan', edits: 'acceptEdits', full: 'bypassPermissions' },
    gemini: { ask: 'default', edits: 'acceptEdits', full: 'bypassPermissions' },
  },
  models: [
    claude('opus-5-5', 'claude-opus-5-5', 'Opus 5.5', 'Strongest reasoning, slowest', 'deep'),
    claude('sonnet-5-5', 'claude-sonnet-5-5', 'Sonnet 5.5', 'Balanced — recommended default', 'balanced'),
    claude('haiku-5-5', 'claude-haiku-5-5', 'Haiku 5.5', 'Fast and cheap for simple tasks', 'fast'),
    claude('fable-5-2', 'claude-fable-5-2', 'Fable 5.2', 'Fast frontier model', 'fast'),
  ],
};

export interface Selection {
  key: string;
  effort: Effort;
}

export interface ResolvedModel {
  entry: CatalogModel;
  agent: AgentChoice;
  /** exact CLI model id (effort already folded in for AGY families) */
  model: string;
  effort: Effort;
}

export function resolveSelection(catalog: ModelCatalog, sel: Selection): ResolvedModel {
  const entry =
    catalog.models.find((m) => m.key === sel.key) ||
    catalog.models.find((m) => m.key === catalog.default_key) ||
    catalog.models[0];
  const effort: Effort = entry.supports_effort
    ? ((entry.efforts.includes(sel.effort) ? sel.effort : entry.default_effort) as Effort)
    : '';
  const model = entry.supports_effort ? entry.effort_models[effort] || entry.model : entry.model;
  return { entry, agent: entry.agent, model, effort };
}

export function permValue(catalog: ModelCatalog, agent: AgentChoice, level: PermLevel): string {
  return (catalog.permission_modes[agent] || FALLBACK_CATALOG.permission_modes[agent])[level];
}

export function firstModelForAgent(catalog: ModelCatalog, agent: AgentChoice): CatalogModel | undefined {
  const list = catalog.models.filter((m) => m.agent === agent);
  return agent === 'claude' ? list.find((m) => m.key === catalog.default_key) || list[0] : list[0];
}

export interface StoredPrefs {
  model: Selection;
  perm: PermLevel;
  builder: Selection;
}

export const DEFAULT_PREFS: StoredPrefs = {
  model: { key: DEFAULT_MODEL_KEY, effort: '' },
  perm: 'full',
  builder: { key: DEFAULT_MODEL_KEY, effort: '' },
};

const GLOBAL_KEY = 'jivvy.chat.prefs.global';
const sessionKey = (sid: string) => `jivvy.chat.prefs.session.${sid}`;

function readPrefs(key: string): StoredPrefs | null {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return null;
    const p = JSON.parse(raw);
    if (p?.model?.key && p?.builder?.key && ['ask', 'edits', 'full'].includes(p.perm)) return p as StoredPrefs;
  } catch {
    // ignore
  }
  return null;
}

/** Session choice wins, then the last global choice, then first-time defaults. */
export function loadPrefs(sessionId: string): StoredPrefs {
  return readPrefs(sessionKey(sessionId)) || readPrefs(GLOBAL_KEY) || DEFAULT_PREFS;
}

export function savePrefs(sessionId: string, prefs: StoredPrefs): void {
  try {
    const raw = JSON.stringify(prefs);
    localStorage.setItem(GLOBAL_KEY, raw);
    localStorage.setItem(sessionKey(sessionId), raw);
  } catch {
    // ignore
  }
}
