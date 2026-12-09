export type ChatMessage =
  | { kind: "text"; id: string; text: string }
  | { kind: "image"; id: string; alt: string; url: string }
  | { kind: "file"; id: string; name: string; sizeKb: number }
  | { kind: "poll"; id: string; question: string; options: string[] };

export type MessageKind = ChatMessage["kind"];
