import { Check, Copy } from 'lucide-react';
import { Fragment, useState } from 'react';

export function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        navigator.clipboard?.writeText(text).catch(() => {});
        setCopied(true);
        setTimeout(() => setCopied(false), 1400);
      }}
      className="inline-flex items-center gap-1 rounded border border-zinc-800 bg-zinc-950/80 px-1.5 py-0.5 text-[10px] text-zinc-400 hover:border-zinc-700 hover:text-zinc-200 transition"
    >
      {copied ? <Check className="h-2.5 w-2.5 text-emerald-400" /> : <Copy className="h-2.5 w-2.5" />}
      {copied ? 'Copied' : label}
    </button>
  );
}

function renderInline(text: string): React.ReactNode[] {
  // Tokenize inline code, bold, italic, and markdown links
  const pattern = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*|\[[^\]\n]+\]\([^)\s]+\))/g;
  const parts = text.split(pattern);
  return parts.map((part, i) => {
    if (!part) return null;
    if (part.startsWith('`') && part.endsWith('`') && part.length >= 2) {
      return (
        <code
          key={i}
          className="rounded bg-zinc-800/90 px-1.5 py-0.5 font-mono text-[11px] text-emerald-300"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith('**') && part.endsWith('**') && part.length >= 4) {
      return (
        <strong key={i} className="font-semibold text-zinc-100">
          {renderInline(part.slice(2, -2))}
        </strong>
      );
    }
    if (part.startsWith('*') && part.endsWith('*') && part.length >= 2) {
      return (
        <em key={i} className="italic text-zinc-300">
          {renderInline(part.slice(1, -1))}
        </em>
      );
    }
    if (part.startsWith('[') && part.includes('](') && part.endsWith(')')) {
      const splitIdx = part.indexOf('](');
      const label = part.slice(1, splitIdx);
      const href = part.slice(splitIdx + 2, -1);
      const safe = href.startsWith('http://') || href.startsWith('https://') || href.startsWith('/');
      if (safe) {
        return (
          <a
            key={i}
            href={href}
            target="_blank"
            rel="noreferrer"
            className="text-emerald-400 underline decoration-emerald-500/40 underline-offset-2 hover:text-emerald-300"
          >
            {label}
          </a>
        );
      }
    }
    return <Fragment key={i}>{part}</Fragment>;
  });
}

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes('|')) return false;
  return /^\|?(\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?$/.test(trimmed);
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map((c) => c.trim());
}

function MarkdownBlocks({ text }: { text: string }) {
  const lines = text.split('\n');
  const nodes: React.ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    // Horizontal rule
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      nodes.push(<hr key={i} className="my-2 border-zinc-800" />);
      i++;
      continue;
    }

    // Headings
    const headingMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const cls =
        level === 1
          ? 'text-base font-semibold text-zinc-100 mt-3 mb-1'
          : level === 2
            ? 'text-sm font-semibold text-zinc-100 mt-2.5 mb-1'
            : 'text-[13px] font-semibold text-zinc-200 mt-2 mb-0.5';
      nodes.push(
        <div key={i} className={cls}>
          {renderInline(headingMatch[2])}
        </div>
      );
      i++;
      continue;
    }

    // GFM Table
    if (line.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const headers = splitTableRow(line);
      i += 2; // skip header and separator
      const rows: string[][] = [];
      while (i < lines.length && lines[i].includes('|') && lines[i].trim() !== '') {
        rows.push(splitTableRow(lines[i]));
        i++;
      }
      nodes.push(
        <div key={`tbl-${i}`} className="my-2 overflow-x-auto rounded-lg border border-zinc-800 bg-zinc-950/70">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="border-b border-zinc-800 bg-zinc-900/80 text-[11px] text-zinc-300">
              <tr>
                {headers.map((h, hi) => (
                  <th key={hi} className="px-3 py-1.5 font-medium whitespace-nowrap">
                    {renderInline(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/60 text-zinc-300">
              {rows.map((row, ri) => (
                <tr key={ri} className="hover:bg-zinc-900/40">
                  {headers.map((_, ci) => (
                    <td key={ci} className="px-3 py-1.5 align-top">
                      {renderInline(row[ci] ?? '')}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Blockquote
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i++;
      }
      nodes.push(
        <blockquote
          key={`bq-${i}`}
          className="my-1.5 border-l-2 border-zinc-700 pl-3 text-xs text-zinc-400 italic space-y-1"
        >
          {quoteLines.map((ql, qi) => (
            <p key={qi}>{renderInline(ql)}</p>
          ))}
        </blockquote>
      );
      continue;
    }

    // Unordered or task list
    if (/^[-*+]\s+/.test(trimmed)) {
      const items: Array<{ text: string; checked?: boolean }> = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        const rawItem = lines[i].replace(/^\s*[-*+]\s+/, '');
        const taskMatch = /^\[( |x|X)\]\s+(.*)$/.exec(rawItem);
        if (taskMatch) {
          items.push({ checked: taskMatch[1].toLowerCase() === 'x', text: taskMatch[2] });
        } else {
          items.push({ text: rawItem });
        }
        i++;
      }
      nodes.push(
        <ul key={`ul-${i}`} className="my-1.5 space-y-1 pl-4 text-[13px] text-zinc-200 list-disc">
          {items.map((it, ii) => (
            <li key={ii} className={it.checked !== undefined ? 'list-none -ml-4 flex items-start gap-2' : ''}>
              {it.checked !== undefined && (
                <input
                  type="checkbox"
                  readOnly
                  checked={it.checked}
                  className="mt-1 h-3 w-3 rounded border-zinc-700 bg-zinc-900 accent-emerald-500"
                />
              )}
              <span>{renderInline(it.text)}</span>
            </li>
          ))}
        </ul>
      );
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+\.\s+/, ''));
        i++;
      }
      nodes.push(
        <ol key={`ol-${i}`} className="my-1.5 space-y-1 pl-5 text-[13px] text-zinc-200 list-decimal">
          {items.map((it, ii) => (
            <li key={ii}>{renderInline(it)}</li>
          ))}
        </ol>
      );
      continue;
    }

    // Paragraph (collect consecutive plain lines)
    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() !== '' &&
      !/^(#{1,4})\s+/.test(lines[i].trim()) &&
      !/^[-*+]\s+/.test(lines[i].trim()) &&
      !/^\d+\.\s+/.test(lines[i].trim()) &&
      !lines[i].trim().startsWith('>') &&
      !/^(-{3,}|\*{3,}|_{3,})$/.test(lines[i].trim()) &&
      !(lines[i].includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
    ) {
      paraLines.push(lines[i]);
      i++;
    }
    nodes.push(
      <p key={`p-${i}`} className="text-[13px] leading-relaxed text-zinc-200 whitespace-pre-wrap break-words">
        {renderInline(paraLines.join('\n'))}
      </p>
    );
  }

  return <div className="space-y-1.5">{nodes}</div>;
}

export function MarkdownRenderer({ content }: { content: string }) {
  // Handle both closed and unclosed (streaming) fenced code blocks
  const segments: Array<{ type: 'text' | 'code'; lang?: string; body: string }> = [];
  const lines = content.split('\n');
  let inCode = false;
  let codeLang = '';
  let buffer: string[] = [];

  for (const line of lines) {
    const fence = /^```([a-zA-Z0-9_+-]*)\s*$/.exec(line.trimEnd());
    if (fence && !inCode) {
      if (buffer.length > 0) {
        segments.push({ type: 'text', body: buffer.join('\n') });
        buffer = [];
      }
      inCode = true;
      codeLang = fence[1] || '';
    } else if (line.trimEnd() === '```' && inCode) {
      segments.push({ type: 'code', lang: codeLang, body: buffer.join('\n') });
      buffer = [];
      inCode = false;
      codeLang = '';
    } else {
      buffer.push(line);
    }
  }
  if (buffer.length > 0) {
    segments.push({ type: inCode ? 'code' : 'text', lang: codeLang, body: buffer.join('\n') });
  }

  return (
    <div className="space-y-2">
      {segments.map((seg, idx) =>
        seg.type === 'code' ? (
          <div key={idx} className="rounded-lg border border-zinc-800 bg-zinc-950 overflow-hidden my-1.5">
            <div className="flex items-center justify-between border-b border-zinc-800/80 bg-zinc-900/70 px-3 py-1.5 text-[11px] text-zinc-400">
              <span className="font-mono">{seg.lang || 'code'}</span>
              <CopyButton text={seg.body} />
            </div>
            <pre className="overflow-x-auto p-3 font-mono text-xs leading-relaxed text-zinc-200">
              {seg.body}
            </pre>
          </div>
        ) : (
          <MarkdownBlocks key={idx} text={seg.body} />
        )
      )}
    </div>
  );
}
