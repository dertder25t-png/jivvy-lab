import { useEffect, useState } from "react";
import { fetchPresence } from "./api";
import { idlePresence, PresenceError } from "./types";
import type { PresenceState } from "./types";

/** Polls the people online in `room` every `intervalMs` while `active` is true. */
export function usePresence(room: string, intervalMs: number, active: boolean): PresenceState {
  const [state, setState] = useState<PresenceState>(idlePresence);

  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    setState((prev) => (prev.status === "success" && prev.room === room ? prev : { status: "loading", room }));
    const tick = () => {
      fetchPresence(room, controller.signal)
        .then((presence) => {
          if (controller.signal.aborted) return;
          setState({ status: "success", room, online: presence.online });
        })
        .catch((e: unknown) => {
          if (controller.signal.aborted) return;
          const error = e instanceof PresenceError ? e : new PresenceError(0, "Presence failed");
          setState({ status: "error", room, error });
        });
    };
    tick();
    const timer = setInterval(tick, intervalMs);
    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, [room, intervalMs, active]);

  return state;
}
