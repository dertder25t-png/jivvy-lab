import { BusyError, MissingPlaylistError, PlaylistError } from "./types";
import type { Playlist } from "./types";

export async function fetchPlaylist(): Promise<Playlist> {
  const res = await fetch("http://localhost/api/playlist");
  if (res.status === 404) throw new MissingPlaylistError();
  if (res.status === 503) {
    const raw = res.headers.get("Retry-After");
    const secs = raw === null ? Number.NaN : Number(raw);
    throw new BusyError(Number.isFinite(secs) ? secs : null);
  }
  if (!res.ok) throw new PlaylistError(res.status);
  return res.json();
}
