import { useState } from "react";
import { usePresence } from "./usePresence";

export function PresencePanel({ intervalMs }: { intervalMs: number }) {
  const [room, setRoom] = useState("lobby");
  const [active, setActive] = useState(true);
  const state = usePresence(room, intervalMs, active);

  return (
    <div>
      <button onClick={() => setRoom("lobby")}>Lobby</button>
      <button onClick={() => setRoom("support")}>Support</button>
      <button onClick={() => setActive((a) => !a)}>{active ? "Pause" : "Resume"}</button>
      {state.status === "loading" && <p role="status">{`Loading ${state.room}`}</p>}
      {state.status === "success" && (
        <p>{`${state.room}: ${state.online.length === 0 ? "nobody" : state.online.join(", ")}`}</p>
      )}
      {state.status === "error" && <p role="alert">{`Presence unavailable (${state.error.status})`}</p>}
    </div>
  );
}
