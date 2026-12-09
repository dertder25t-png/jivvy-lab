import { useState } from "react";
import { usePolling } from "./usePolling";

export function StatusPanel({ intervalMs }: { intervalMs: number }) {
  const [id, setId] = useState("a");
  const [enabled, setEnabled] = useState(true);
  const { data, error } = usePolling(id, intervalMs, enabled);

  return (
    <div>
      <button onClick={() => setId("a")}>Show a</button>
      <button onClick={() => setId("b")}>Show b</button>
      <button onClick={() => setEnabled((e) => !e)}>{enabled ? "Pause" : "Resume"}</button>
      {error ? (
        <p role="alert">{error}</p>
      ) : data && data.id === id ? (
        <p>
          Item {data.id}: count {data.count}
        </p>
      ) : (
        <p>Loading…</p>
      )}
    </div>
  );
}
