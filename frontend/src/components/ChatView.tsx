import { CheckCircle2, Send, Sparkles } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from '../api';
import type { ChatMessage } from '../types';

export function ChatView() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [requestPlan, setRequestPlan] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function load() {
    const data = await api<ChatMessage[]>('/api/chat');
    setMessages(data);
  }

  useEffect(() => {
    load();
  }, []);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    if (!input.trim() || busy) return;
    setBusy(true);
    setError('');
    try {
      await api('/api/chat/send', {
        method: 'POST',
        body: JSON.stringify({ content: input, request_plan: requestPlan }),
      });
      setInput('');
      await load();
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  async function delegate(msgId: number) {
    setBusy(true);
    setError('');
    try {
      await api(`/api/chat/delegate/${msgId}`, { method: 'POST' });
      await load();
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3 text-xs text-zinc-400">
        Discuss research ideas with <strong className="text-zinc-200">Gemini</strong> (compact memory context).
        Approve proposed plans to automatically delegate implementation to <strong className="text-zinc-200">Claude</strong> and audit the diff.
      </div>

      {error && (
        <div className="rounded border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">{error}</div>
      )}

      <div className="space-y-2.5 max-h-[55vh] overflow-y-auto pr-1">
        {messages.map((m) => (
          <div
            key={m.id}
            className={`rounded-lg border p-3 text-xs ${
              m.sender === 'user'
                ? 'border-zinc-700 bg-zinc-900 ml-8'
                : m.sender === 'claude'
                ? 'border-amber-500/30 bg-amber-500/5 mr-8'
                : 'border-emerald-500/30 bg-emerald-500/5 mr-8'
            }`}
          >
            <div className="flex items-center justify-between text-[11px] text-zinc-400 mb-1">
              <span className="uppercase font-medium tracking-wider">{m.sender}</span>
              {m.plan_status !== 'none' && (
                <span className="rounded bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-300">
                  plan: {m.plan_status}
                </span>
              )}
            </div>
            <div className="whitespace-pre-wrap text-zinc-200 leading-relaxed">{m.content}</div>
            {m.plan_status === 'proposed' && (
              <button
                disabled={busy}
                onClick={() => delegate(m.id)}
                className="mt-2.5 flex items-center gap-1.5 rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                <CheckCircle2 className="h-3.5 w-3.5" /> Approve & Delegate to Claude
              </button>
            )}
          </div>
        ))}
      </div>

      <form onSubmit={send} className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3 space-y-2">
        <textarea
          rows={2}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Discuss hypothesis or request an experiment/code plan from Gemini..."
          className="w-full rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
        />
        <div className="flex items-center justify-between">
          <label className="flex items-center gap-2 text-xs text-zinc-400">
            <input type="checkbox" checked={requestPlan} onChange={(e) => setRequestPlan(e.target.checked)} />
            <Sparkles className="h-3.5 w-3.5 text-emerald-400" />
            <span>Request actionable plan (enables Claude delegation)</span>
          </label>
          <button
            type="submit"
            disabled={busy}
            className="flex items-center gap-1.5 rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" /> {busy ? 'Running CLI...' : 'Send'}
          </button>
        </div>
      </form>
    </div>
  );
}
