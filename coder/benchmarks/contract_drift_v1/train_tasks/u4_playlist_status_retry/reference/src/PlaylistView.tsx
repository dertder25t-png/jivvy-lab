import { useCallback, useEffect, useState } from "react";
import { fetchPlaylist } from "./api";
import { BusyError, MissingPlaylistError } from "./types";
import type { ViewState } from "./types";

export function PlaylistView() {
  const [state, setState] = useState<ViewState>({ kind: "loading" });

  const load = useCallback(() => {
    setState({ kind: "loading" });
    fetchPlaylist().then(
      (playlist) => setState({ kind: "ready", playlist }),
      (err: unknown) => {
        if (err instanceof MissingPlaylistError) setState({ kind: "missing" });
        else if (err instanceof BusyError) setState({ kind: "busy", retryAfterSeconds: err.retryAfterSeconds });
        else setState({ kind: "failed" });
      },
    );
  }, []);

  useEffect(() => {
    load();
  }, [load]);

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
  if (state.kind === "missing") return <p role="alert">Playlist not found</p>;
  const message =
    state.kind === "busy"
      ? state.retryAfterSeconds === null
        ? "Busy, try again shortly"
        : `Busy, try again in ${state.retryAfterSeconds} seconds`
      : "Could not load playlist";
  return (
    <div role="alert">
      <p>{message}</p>
      <button onClick={load}>Retry</button>
    </div>
  );
}
