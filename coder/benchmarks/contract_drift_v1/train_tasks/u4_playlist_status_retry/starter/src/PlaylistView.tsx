import { useEffect, useState } from "react";
import { fetchPlaylist } from "./api";
import type { ViewState } from "./types";

export function PlaylistView() {
  const [state, setState] = useState<ViewState>({ kind: "loading" });

  useEffect(() => {
    fetchPlaylist().then(
      (playlist) => setState({ kind: "ready", playlist }),
      () => setState({ kind: "failed" }),
    );
  }, []);

  if (state.kind === "loading") return <p>Loading…</p>;
  if (state.kind === "ready") {
    return (
      <section>
        <h2>{state.playlist.name}</h2>
        <ul>
          {state.playlist.tracks.map((t) => (
            <li key={t.id}>{t.title}</li>
          ))}
        </ul>
      </section>
    );
  }
  return <p role="alert">Failed</p>;
}
