import { useEffect, useReducer } from "react";
import { reducer } from "./reducer";
import { initialState } from "./types";
import type { Notification } from "./types";

function describe(n: Notification): string {
  switch (n.kind) {
    case "message":
      return `${n.from}: ${n.text}`;
    case "mention":
      return `${n.by} mentioned you in #${n.channel}`;
    case "reaction":
      return `${n.by} reacted with ${n.emoji}`;
    default: {
      const unhandled: never = n;
      return unhandled;
    }
  }
}

export function NotificationList() {
  const [state, dispatch] = useReducer(reducer, initialState);

  useEffect(() => {
    let active = true;
    fetch("http://localhost/api/notifications")
      .then((res) => res.json())
      .then((items: Notification[]) => {
        if (active) dispatch({ type: "loaded", items });
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <section>
      <p>Unread: {state.unread}</p>
      <ul>
        {state.items.map((n) => (
          <li key={n.id}>
            <span>{describe(n)}</span>
            <button onClick={() => dispatch({ type: "dismiss", id: n.id })}>Dismiss {n.id}</button>
          </li>
        ))}
      </ul>
    </section>
  );
}
