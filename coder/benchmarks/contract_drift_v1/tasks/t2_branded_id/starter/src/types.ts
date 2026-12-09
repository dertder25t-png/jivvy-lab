export type UserId = string & { readonly __brand: "UserId" };
export type Role = "viewer" | "editor";

export function parseUserId(raw: string): UserId | null {
  return /^u_[a-z0-9]{3,}$/.test(raw) ? (raw as UserId) : null;
}

export function parseRole(raw: string): Role | null {
  return raw === "viewer" || raw === "editor" ? raw : null;
}

export interface InvitePayload {
  inviterId: UserId;
  inviteeId: UserId;
  role: Role;
}

export interface InviteResult {
  ok: true;
  invitationId: string;
}
