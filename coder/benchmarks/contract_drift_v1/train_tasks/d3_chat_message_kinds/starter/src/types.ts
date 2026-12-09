export const MESSAGE_KINDS = ["text", "image", "file", "poll"] as const;

export const PREVIEW_LIMIT = 24;

export type ChatMessage =
  | { kind: "text"; id: string; text: string }
  | { kind: "image"; id: string; alt: string; url: string }
  | { kind: "file"; id: string; name: string; sizeKb: number }
  | { kind: "poll"; id: string; question: string; options: string[] };

export type MessageKind = (typeof MESSAGE_KINDS)[number];
