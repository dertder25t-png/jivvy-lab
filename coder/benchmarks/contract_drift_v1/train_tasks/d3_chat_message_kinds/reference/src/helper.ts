import { PREVIEW_LIMIT } from "./types";
import type { ChatMessage, MessageKind } from "./types";

export const kindLabels: Record<MessageKind, string> = {
  text: "Text",
  image: "Image",
  file: "File",
  poll: "Poll",
};

export const kindOrder: MessageKind[] = ["text", "image", "file", "poll"];

export function previewOf(m: ChatMessage): string {
  switch (m.kind) {
    case "text":
      return m.text.length > PREVIEW_LIMIT ? `${m.text.slice(0, PREVIEW_LIMIT)}…` : m.text;
    case "image":
      return `Image: ${m.alt}`;
    case "file":
      return `${m.name} (${m.sizeKb} KB)`;
    case "poll":
      return `Poll: ${m.question} (${m.options.length} options)`;
    default: {
      const unhandled: never = m;
      return unhandled;
    }
  }
}

export function countByKind(messages: ChatMessage[]): Record<MessageKind, number> {
  const counts: Record<MessageKind, number> = { text: 0, image: 0, file: 0, poll: 0 };
  for (const m of messages) counts[m.kind] += 1;
  return counts;
}
