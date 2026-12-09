import { PresenceError } from "./types";
import type { Presence } from "./types";

export async function fetchPresence(room: string, signal?: AbortSignal): Promise<Presence> {
  const res = await fetch(`http://localhost/api/rooms/${encodeURIComponent(room)}/presence`, { signal });
  if (!res.ok) throw new PresenceError(res.status, `HTTP ${res.status}`);
  const presence: Presence = await res.json();
  return presence;
}
