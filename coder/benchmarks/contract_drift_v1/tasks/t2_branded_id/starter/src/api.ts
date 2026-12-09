import type { InvitePayload, InviteResult } from "./types";

interface LegacyInvite {
  inviterId: string;
  inviteeId: string;
  role: string;
}

export async function sendInvite(invite: LegacyInvite): Promise<InviteResult> {
  const body: InvitePayload = invite;
  const res = await fetch("http://localhost/api/invites", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`Invite failed (${res.status})`);
  const result: InviteResult = await res.json();
  return result;
}
