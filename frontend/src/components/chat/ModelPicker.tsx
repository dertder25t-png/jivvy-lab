import { Check, ChevronDown } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { CatalogModel, Effort, ModelCatalog, Selection } from './modelCatalog';
import { resolveSelection } from './modelCatalog';

const SPEED_STYLE: Record<string, string> = {
  fast: 'border-emerald-500/30 text-emerald-300',
  balanced: 'border-sky-500/30 text-sky-300',
  deep: 'border-violet-500/30 text-violet-300',
};

const EFFORT_LABEL: Record<string, string> = { low: 'Low', medium: 'Med', high: 'High', xhigh: 'XHigh' };

function shortName(m: CatalogModel): string {
  const prov = m.agent === 'claude' ? 'Claude' : m.agent === 'agy' ? 'AGY' : 'Gemini';
  return m.label.startsWith(prov) ? m.label : `${prov} · ${m.label}`;
}

interface ModelPickerProps {
  catalog: ModelCatalog;
  value: Selection;
  onChange: (sel: Selection) => void;
  title?: string;
  onRefresh?: () => void;
  refreshing?: boolean;
}

export function ModelPicker({ catalog, value, onChange, title = 'Model', onRefresh, refreshing }: ModelPickerProps) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement | null>(null);
  const resolved = resolveSelection(catalog, value);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const groups: string[] = [];
  for (const m of catalog.models) if (!groups.includes(m.group)) groups.push(m.group);

  return (
    <div className="inline-flex items-center gap-1.5">
      <div ref={ref} className="relative">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          title={`${title}: ${resolved.entry.hint}`}
          aria-haspopup="listbox"
          aria-expanded={open}
          className={`inline-flex items-center gap-1 rounded-lg border bg-zinc-900/90 px-2 py-1 text-[11px] font-medium text-zinc-100 hover:border-zinc-700 ${
            resolved.entry.available ? 'border-zinc-800' : 'border-red-500/40'
          }`}
        >
          <span className="max-w-[190px] truncate">{shortName(resolved.entry)}</span>
          <ChevronDown className="h-3 w-3 text-zinc-500" />
        </button>
        {open && (
          <div
            role="listbox"
            className="absolute left-0 top-full z-40 mt-1.5 max-h-[60vh] w-80 overflow-y-auto rounded-xl border border-zinc-800 bg-zinc-950 p-1.5 shadow-2xl"
          >
            {groups.map((g) => (
              <div key={g} className="mb-1">
                <div className="flex items-center justify-between px-2 pb-0.5 pt-1.5 text-[10px] uppercase tracking-wider text-zinc-500">
                  <span>{g}</span>
                  {g.startsWith('AGY') && onRefresh && (
                    <button
                      type="button"
                      onClick={onRefresh}
                      className="normal-case tracking-normal text-zinc-500 hover:text-zinc-300"
                    >
                      {refreshing ? 'refreshing…' : 'refresh list'}
                    </button>
                  )}
                </div>
                {catalog.models
                  .filter((m) => m.group === g)
                  .map((m) => {
                    const selected = m.key === resolved.entry.key;
                    return (
                      <button
                        key={m.key}
                        type="button"
                        role="option"
                        aria-selected={selected}
                        disabled={!m.available}
                        onClick={() => {
                          onChange({ key: m.key, effort: m.default_effort });
                          setOpen(false);
                        }}
                        title={m.available ? m.hint : `${g} CLI is not installed`}
                        className={`flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left transition ${
                          m.available ? 'hover:bg-zinc-900' : 'cursor-not-allowed opacity-40'
                        } ${selected ? 'bg-zinc-900' : ''}`}
                      >
                        <Check className={`mt-0.5 h-3 w-3 shrink-0 ${selected ? 'text-emerald-400' : 'opacity-0'}`} />
                        <span className="min-w-0 flex-1">
                          <span className="block text-xs font-medium text-zinc-100">{m.label}</span>
                          <span className="block truncate text-[10px] text-zinc-500">
                            {m.available ? m.hint : 'CLI not installed'}
                          </span>
                        </span>
                        <span
                          className={`mt-0.5 shrink-0 rounded border px-1 py-px text-[9px] uppercase ${SPEED_STYLE[m.speed]}`}
                        >
                          {m.speed}
                        </span>
                      </button>
                    );
                  })}
              </div>
            ))}
          </div>
        )}
      </div>

      {resolved.entry.supports_effort && (
        <div
          className="inline-flex items-center rounded-lg border border-zinc-800 bg-zinc-900/80 p-0.5"
          role="group"
          aria-label="Effort"
          title="Reasoning effort: higher is slower and more thorough"
        >
          {resolved.entry.efforts.map((e: Effort) => (
            <button
              key={e}
              type="button"
              onClick={() => onChange({ key: resolved.entry.key, effort: e })}
              className={`rounded-md px-1.5 py-0.5 text-[10px] font-medium transition ${
                resolved.effort === e ? 'bg-emerald-600/90 text-white' : 'text-zinc-400 hover:text-zinc-200'
              }`}
            >
              {EFFORT_LABEL[e] || e}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
