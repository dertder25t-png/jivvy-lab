import type { Playlist } from "./types";

export async function fetchPlaylist(): Promise<Playlist> {
  const res = await fetch("http://localhost/api/playlist");
  return (await res.json()) as Playlist;
}
