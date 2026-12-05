import { useState } from 'react';
import type { Experiment } from '../types';

interface ChartPoint {
  id: number;
  label: string;
  title: string;
  model: string;
  accuracyPct: number | null;
  tokensPerSec: number | null;
  latencyText: string;
}

function parseJson(raw: string): Record<string, unknown> {
  try {
    return JSON.parse(raw || '{}');
  } catch {
    return {};
  }
}

function toChartPoints(experiments: Experiment[]): ChartPoint[] {
  return [...experiments]
    .filter((e) => e.status === 'completed')
    .sort((a, b) => a.id - b.id)
    .map((e) => {
      const m = parseJson(e.metrics_json);
      const s = parseJson(e.spec_json);
      const accRaw = typeof m.accuracy === 'number' ? m.accuracy : typeof m.pass_rate === 'number' ? m.pass_rate : null;
      const tps = typeof m.tokens_per_sec === 'number' ? m.tokens_per_sec : null;
      const lat =
        typeof m.latency_ms === 'number'
          ? `${m.latency_ms} ms`
          : typeof m.avg_seconds === 'number'
          ? `${m.avg_seconds.toFixed(1)} s/task`
          : '—';
      return {
        id: e.id,
        label: `E${e.id}`,
        title: e.title,
        model: typeof s.model === 'string' && s.model ? s.model : 'lab',
        accuracyPct: accRaw !== null ? Number((accRaw * 100).toFixed(1)) : null,
        tokensPerSec: tps !== null ? Number(tps.toFixed(1)) : null,
        latencyText: lat,
      };
    })
    .filter((p) => p.accuracyPct !== null || p.tokensPerSec !== null);
}

interface Props {
  experiments: Experiment[];
  subtitle?: string;
}

export function PerformanceChart({ experiments, subtitle }: Props) {
  const [range, setRange] = useState<'6' | '10' | '20' | 'all'>('10');
  const [modelFilter, setModelFilter] = useState<string>('all');
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);

  const allPoints = toChartPoints(experiments);
  const models = Array.from(new Set(allPoints.map((p) => p.model))).sort();
  const filtered = modelFilter === 'all' ? allPoints : allPoints.filter((p) => p.model === modelFilter);
  const points = range === 'all' ? filtered : filtered.slice(-Number(range));

  const W = 760;
  const H = 240;
  const PAD_L = 44;
  const PAD_R = 24;
  const PAD_T = 18;
  const PAD_B = 34;
  const plotW = W - PAD_L - PAD_R;
  const plotH = H - PAD_T - PAD_B;

  const numericVals = points.flatMap((p) => [p.accuracyPct ?? 0, p.tokensPerSec ?? 0]);
  const rawMax = Math.max(60, ...numericVals);
  const yMax = Math.ceil(rawMax / 15) * 15;
  const ticks = [0.25, 0.5, 0.75, 1].map((f) => Math.round(yMax * f));

  const xAt = (i: number) =>
    points.length <= 1 ? PAD_L + plotW / 2 : PAD_L + (i / (points.length - 1)) * plotW;
  const yAt = (val: number) => PAD_T + plotH - (Math.max(0, val) / yMax) * plotH;

  const buildPath = (vals: (number | null)[]) => {
    let d = '';
    vals.forEach((v, i) => {
      if (v === null) return;
      const cmd = d === '' ? 'M' : 'L';
      d += `${cmd}${xAt(i).toFixed(1)},${yAt(v).toFixed(1)} `;
    });
    return d.trim();
  };

  const accPath = buildPath(points.map((p) => p.accuracyPct));
  const tpsPath = buildPath(points.map((p) => p.tokensPerSec));
  const lastAccIdx = [...points].reverse().findIndex((p) => p.accuracyPct !== null);
  const lastAccRealIdx = lastAccIdx >= 0 ? points.length - 1 - lastAccIdx : -1;
  const hovered = hoveredIdx !== null ? points[hoveredIdx] : null;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-medium text-zinc-100">Performance history</h3>
          <p className="text-[11px] text-zinc-500">
            {subtitle || `Showing ${points.length} of ${filtered.length} completed runs`}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          {models.length > 1 && (
            <select
              value={modelFilter}
              onChange={(e) => setModelFilter(e.target.value)}
              className="rounded border border-zinc-800 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-200"
            >
              <option value="all">All models</option>
              {models.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          )}
          <div className="flex rounded border border-zinc-800 bg-zinc-950 p-0.5 text-[11px]">
            {(['6', '10', '20', 'all'] as const).map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => setRange(r)}
                className={`rounded px-2 py-0.5 transition ${
                  range === r ? 'bg-zinc-800 text-zinc-100' : 'text-zinc-400 hover:text-zinc-200'
                }`}
              >
                {r === 'all' ? 'All' : `Last ${r}`}
              </button>
            ))}
          </div>
        </div>
      </div>

      {points.length === 0 ? (
        <div className="py-10 text-center text-xs text-zinc-500">
          No completed benchmark runs match this filter.
        </div>
      ) : (
        <div className="relative">
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto select-none">
            {ticks.map((t) => {
              const y = yAt(t);
              return (
                <g key={t}>
                  <line x1={PAD_L} y1={y} x2={W - PAD_R} y2={y} stroke="#27272a" strokeWidth={1} />
                  <text x={PAD_L - 10} y={y + 4} textAnchor="end" fill="#71717a" fontSize={11}>
                    {t}
                  </text>
                </g>
              );
            })}

            {tpsPath && (
              <path d={tpsPath} fill="none" stroke="#6ee7b7" strokeWidth={3} strokeLinecap="round" strokeLinejoin="round" />
            )}
            {accPath && (
              <path d={accPath} fill="none" stroke="#10b981" strokeWidth={3} strokeLinecap="round" strokeLinejoin="round" />
            )}

            {lastAccRealIdx >= 0 && points[lastAccRealIdx].accuracyPct !== null && (
              <circle
                cx={xAt(lastAccRealIdx)}
                cy={yAt(points[lastAccRealIdx].accuracyPct!)}
                r={5.5}
                fill="#10b981"
              />
            )}

            {points.map((p, i) => {
              const x = xAt(i);
              const showLabel = points.length <= 12 || i === 0 || i === points.length - 1 || i % Math.ceil(points.length / 8) === 0;
              return (
                <g key={p.id}>
                  {showLabel && (
                    <text x={x} y={H - 8} textAnchor="middle" fill="#a1a1aa" fontSize={11}>
                      {p.label}
                    </text>
                  )}
                  <rect
                    x={x - Math.max(8, plotW / Math.max(points.length, 1) / 2)}
                    y={PAD_T}
                    width={Math.max(16, plotW / Math.max(points.length, 1))}
                    height={plotH}
                    fill="transparent"
                    onMouseEnter={() => setHoveredIdx(i)}
                    onMouseLeave={() => setHoveredIdx(null)}
                  />
                  {hoveredIdx === i && (
                    <line x1={x} y1={PAD_T} x2={x} y2={PAD_T + plotH} stroke="#3f3f46" strokeDasharray="3 3" />
                  )}
                </g>
              );
            })}
          </svg>

          {hovered && (
            <div className="mt-1 rounded border border-zinc-800 bg-zinc-950/90 px-3 py-1.5 text-[11px] text-zinc-300 flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-zinc-100 truncate">
                #{hovered.id} ({hovered.model}) — {hovered.title}
              </span>
              <span className="font-mono text-emerald-400">
                Accuracy: {hovered.accuracyPct !== null ? `${hovered.accuracyPct}%` : '—'} • Speed:{' '}
                {hovered.tokensPerSec !== null ? `${hovered.tokensPerSec} tok/s` : '—'} • {hovered.latencyText}
              </span>
            </div>
          )}

          <div className="mt-2 flex flex-wrap items-center gap-4 text-[11px]">
            <span className="flex items-center gap-1.5 text-emerald-500">
              <span className="inline-block h-2 w-2 rounded-full bg-emerald-500" />
              Accuracy (%)
            </span>
            <span className="flex items-center gap-1.5 text-emerald-300">
              <span className="inline-block h-2 w-2 rounded-full bg-emerald-300" />
              Generation speed (tok/s)
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
