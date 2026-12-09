import type { Action, Notification, State } from "./types";

export function countsAsUnread(n: Notification): boolean {
  switch (n.kind) {
    case "message":
      return true;
    case "mention":
      return true;
    case "reaction":
      return false;
    default: {
      const unhandled: never = n;
      return unhandled;
    }
  }
}

function unreadOf(items: Notification[]): number {
  return items.filter(countsAsUnread).length;
}

export function reducer(state: State, action: Action): State {
  switch (action.type) {
    case "loaded":
      return { items: action.items, unread: unreadOf(action.items) };
    case "dismiss": {
      const items = state.items.filter((n) => n.id !== action.id);
      return { items, unread: unreadOf(items) };
    }
  }
}
