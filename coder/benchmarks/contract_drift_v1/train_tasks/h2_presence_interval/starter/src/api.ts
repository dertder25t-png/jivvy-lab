import type { Presence } from "./types";

export async function fetchPresence(room: string): Promise<Presence> {
  const res = await fetch(`http://localhost/api/rooms/${encodeURIComponent(room)}/presence`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const presence: Presence = await res.json();
  return presence;
}
