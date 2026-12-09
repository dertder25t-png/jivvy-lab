import type { Status } from "./types";

export async function fetchStatus(id: string): Promise<Status> {
  const res = await fetch(`http://localhost/api/items/${id}/status`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return (await res.json()) as Status;
}
