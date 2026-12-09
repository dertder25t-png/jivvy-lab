export type Notification =
  | { kind: "message"; id: string; from: string; text: string }
  | { kind: "mention"; id: string; by: string; channel: string }
  | { kind: "reaction"; id: string; by: string; emoji: string };

export interface State {
  items: Notification[];
  unread: number;
}

export type Action =
  | { type: "loaded"; items: Notification[] }
  | { type: "dismiss"; id: string };

export const initialState: State = { items: [], unread: 0 };
