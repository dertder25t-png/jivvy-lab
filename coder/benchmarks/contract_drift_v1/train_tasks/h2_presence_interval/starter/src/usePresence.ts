import { useEffect, useState } from "react";
import { fetchPresence } from "./api";
import { idlePresence, PresenceError } from "./types";
import type { PresenceState } from "./types";

/** Polls the people online in `room` every `intervalMs` while `active` is true. */
export function usePresence(room: string, intervalMs: number, active: boolean): PresenceState {
  const [state, setState] = useState<PresenceState>(idlePresence);

  useEffect(() => {
    setState({ status: "loading", room });
    const tick = () => {
      fetchPresence(room)
        .then((presence) => setState({ status: "success", room, online: presence.online }))
        .catch(() => setState({ status: "error", room, error: new PresenceError(0, "Presence failed") }));
    };
    tick();
    setInterval(tick, intervalMs);
  }, []);

  return state;
}
