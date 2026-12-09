import type { InvitePayload, InviteResult } from "./types";

export async function sendInvite(payload: InvitePayload): Promise<InviteResult> {
  const res = await fetch("http://localhost/api/invites", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`Invite failed (${res.status})`);
  const result: InviteResult = await res.json();
  return result;
}
