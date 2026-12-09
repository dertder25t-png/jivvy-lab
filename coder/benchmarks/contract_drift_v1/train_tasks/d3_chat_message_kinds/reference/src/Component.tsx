import { useEffect, useState } from "react";
import { parseMessages } from "./parse";
import { countByKind, kindLabels, kindOrder, previewOf } from "./helper";
import type { ChatMessage, MessageKind } from "./types";

function Body({ m }: { m: ChatMessage }) {
  switch (m.kind) {
    case "text":
      return null;
    case "image":
      return <img src={m.url} alt={m.alt} />;
    case "file":
      return <a href={`/files/${m.id}`}>Download {m.name}</a>;
    case "poll":
      return (
        <ul aria-label={`Options for ${m.id}`}>
          {m.options.map((o) => (
            <li key={o}>{o}</li>
          ))}
        </ul>
      );
    default: {
      const unhandled: never = m;
      return unhandled;
    }
  }
}

export function MessageLog() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [filter, setFilter] = useState<MessageKind | "all">("all");

  useEffect(() => {
    let active = true;
    fetch("http://localhost/api/messages")
      .then((res) => res.json())
      .then((body: unknown) => {
        if (active) setMessages(parseMessages(body));
      });
    return () => {
      active = false;
    };
  }, []);

  const counts = countByKind(messages);
  const visible = filter === "all" ? messages : messages.filter((m) => m.kind === filter);

  return (
    <section>
      <div>
        <button onClick={() => setFilter("all")}>All ({messages.length})</button>
        {kindOrder.map((k) => (
          <button key={k} onClick={() => setFilter(k)}>
            {kindLabels[k]} ({counts[k]})
          </button>
        ))}
      </div>
      <ul>
        {visible.map((m) => (
          <li key={m.id}>
            <span>{previewOf(m)}</span>
            <Body m={m} />
          </li>
        ))}
      </ul>
    </section>
  );
}
