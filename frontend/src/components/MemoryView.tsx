import { BookOpen, Loader2, Plus, Scissors, Search, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import type { MemoryItem } from '../types';

const CATEGORIES = ['paper', 'discovery', 'idea', 'failed_approach', 'hypothesis', 'next_step', 'environment'];

export function MemoryView() {
  const [items, setItems] = useState<MemoryItem[]>([]);
  const [filterCat, setFilterCat] = useState('');
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('hypothesis');
  const [title, setTitle] = useState('');
  const [summary, setSummary] = useState('');
  const [evidence, setEvidence] = useState('');
  const [showArchived, setShowArchived] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [pruning, setPruning] = useState(false);

  const load = useCallback(async () => {
    const params = new URLSearchParams();
    if (filterCat) params.set('category', filterCat);
    if (query.trim()) params.set('q', query.trim());
    params.set('limit', '200');
    setLoading(true);
    try {
      const data = await api<MemoryItem[]>(`/api/memory?${params.toString()}`);
      setItems(Array.isArray(data) ? data : []);
      setError('');
    } catch (err) {
      setError(`Could not load memory: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setLoading(false);
    }
  }, [filterCat, query]);

  // Debounced reload on filter/search change.
  useEffect(() => {
    const t = setTimeout(() => {
      load();
    }, 250);
    return () => clearTimeout(t);
  }, [load]);

  async function pruneOld() {
    if (!window.confirm('Archive old, low-value memory entries? This calls the backend prune job.')) return;
    setPruning(true);
    setNotice('');
    try {
      const res = await api<Record<string, unknown>>('/api/memory/prune', { method: 'POST', body: '{}' });
      const n = res?.archived ?? res?.pruned ?? res?.count;
      setNotice(n !== undefined ? `Pruned: ${String(n)} entries.` : 'Prune complete.');
      await load();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setNotice(/404|not found/i.test(msg) ? 'Prune is not available on this backend yet.' : `Prune failed: ${msg}`);
    } finally {
      setPruning(false);
    }
  }

  async function addMemory(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api('/api/memory', {
        method: 'POST',
        body: JSON.stringify({ category, title, summary, evidence }),
      });
      setTitle('');
      setSummary('');
      setEvidence('');
      setError('');
      await load();
    } catch (err) {
      setError(`Could not save entry: ${err instanceof Error ? err.message : String(err)}`);
    }
  }

  async function remove(id: number) {
    if (!window.confirm('Delete this memory entry?')) return;
    try {
      await api(`/api/memory/${id}`, { method: 'DELETE' });
      await load();
    } catch (err) {
      setError(`Could not delete entry: ${err instanceof Error ? err.message : String(err)}`);
    }
  }

  const isArchived = (i: MemoryItem) => /archiv/i.test(i.status || '');
  const visible = items.filter((i) => showArchived || !isArchived(i));

  return (
    <div className="space-y-4">
      <form onSubmit={addMemory} className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
        <h3 className="flex items-center gap-2 text-sm font-medium text-zinc-200">
          <BookOpen className="h-4 w-4 text-emerald-400" /> Add Research Memory
        </h3>
        <div className="grid gap-3 md:grid-cols-3">
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100"
          >
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>{c.replace('_', ' ')}</option>
            ))}
          </select>
          <input
            required
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Title"
            className="md:col-span-2 rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100"
          />
        </div>
        <textarea
          required
          rows={2}
          value={summary}
          onChange={(e) => setSummary(e.target.value)}
          placeholder="Concise summary (used for token-efficient agent context)"
          className="w-full rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100"
        />
        <div className="flex flex-wrap gap-2 justify-between">
          <input
            value={evidence}
            onChange={(e) => setEvidence(e.target.value)}
            placeholder="Evidence / paper link / exp ID"
            className="flex-1 min-w-48 rounded border border-zinc-800 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100"
          />
          <button
            type="submit"
            className="flex items-center gap-1 rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
          >
            <Plus className="h-3.5 w-3.5" /> Save Entry
          </button>
        </div>
      </form>

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-48">
          <Search className="absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && load()}
            aria-label="Search research memory"
            placeholder="Search research memory..."
            className="w-full rounded border border-zinc-800 bg-zinc-900 pl-8 pr-3 py-1.5 text-xs text-zinc-100"
          />
        </div>
        <select
          value={filterCat}
          aria-label="Filter by category"
          onChange={(e) => setFilterCat(e.target.value)}
          className="rounded border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-200"
        >
          <option value="">All Categories</option>
          {CATEGORIES.map((c) => (
            <option key={c} value={c}>{c.replace('_', ' ')}</option>
          ))}
        </select>
        <label className="flex items-center gap-1.5 text-xs text-zinc-300">
          <input
            type="checkbox"
            checked={showArchived}
            onChange={(e) => setShowArchived(e.target.checked)}
          />
          Show archived
        </label>
        <button
          type="button"
          onClick={pruneOld}
          disabled={pruning}
          className="flex items-center gap-1 rounded border border-zinc-700 px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
        >
          {pruning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Scissors className="h-3.5 w-3.5" />} Prune old
        </button>
      </div>

      {error && (
        <div role="alert" className="rounded border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {error}
        </div>
      )}
      {notice && (
        <div role="status" className="rounded border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-zinc-300">
          {notice}
        </div>
      )}
      {loading && items.length === 0 && (
        <div className="flex items-center gap-2 text-xs text-zinc-400">
          <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading memory...
        </div>
      )}
      {!loading && !error && visible.length === 0 && (
        <div className="rounded border border-dashed border-zinc-800 p-6 text-center text-xs text-zinc-400">
          No memory entries match.
        </div>
      )}

      <div className="space-y-2">
        {visible.map((item) => (
          <div
            key={item.id}
            className={`rounded-lg border border-zinc-800 bg-zinc-900/60 p-3.5 ${isArchived(item) ? 'opacity-50' : ''}`}
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <span className="rounded bg-zinc-800 px-2 py-0.5 text-[10px] uppercase tracking-wider text-zinc-300">
                  {item.category.replace('_', ' ')}
                </span>
                {isArchived(item) && (
                  <span className="ml-1.5 rounded bg-zinc-700 px-1.5 py-0.5 text-[10px] uppercase text-zinc-300">archived</span>
                )}
                <h4 className="mt-1.5 text-sm font-medium text-zinc-100">{item.title}</h4>
              </div>
              <button type="button" aria-label={`Delete ${item.title}`} onClick={() => remove(item.id)} className="text-zinc-500 hover:text-rose-400">
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
            <p className="mt-1.5 text-xs text-zinc-300 whitespace-pre-wrap">{item.summary}</p>
            {item.evidence && (
              <div className="mt-1.5 text-[11px] font-mono text-zinc-500">Evidence: {item.evidence}</div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
