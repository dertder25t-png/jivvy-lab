import type { ChatMessage } from "./types";

function isRecord(raw: unknown): raw is Record<string, unknown> {
  return typeof raw === "object" && raw !== null && !Array.isArray(raw);
}

function parseMessage(raw: unknown): ChatMessage | null {
  if (!isRecord(raw)) return null;
  const { kind, id } = raw;
  if (typeof id !== "string") return null;
  if (kind === "text") {
    const { text } = raw;
    return typeof text === "string" ? { kind, id, text } : null;
  }
  if (kind === "image") {
    const { alt, url } = raw;
    return typeof alt === "string" && typeof url === "string" ? { kind, id, alt, url } : null;
  }
  if (kind === "file") {
    const { name, sizeKb } = raw;
    return typeof name === "string" && typeof sizeKb === "number" && Number.isFinite(sizeKb)
      ? { kind, id, name, sizeKb }
      : null;
  }
  if (kind === "poll") {
    const { question, options } = raw;
    if (typeof question !== "string" || !Array.isArray(options)) return null;
    const texts: string[] = [];
    for (const o of options) {
      if (typeof o !== "string") return null;
      texts.push(o);
    }
    return { kind, id, question, options: texts };
  }
  return null;
}

export function parseMessages(raw: unknown): ChatMessage[] {
  if (!Array.isArray(raw)) return [];
  const out: ChatMessage[] = [];
  for (const item of raw) {
    const m = parseMessage(item);
    if (m) out.push(m);
  }
  return out;
}
