import { useState } from "react";
import type { FormEvent } from "react";
import { sendInvite } from "./api";
import type { UserId } from "./types";

export function InviteForm({ currentUser }: { currentUser: UserId }) {
  const [invitee, setInvitee] = useState("");
  const [role, setRole] = useState("viewer");
  const [sentId, setSentId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setSentId(null);
    try {
      const result = await sendInvite({ inviterId: currentUser, inviteeId: invitee.trim(), role });
      setSentId(result.invitationId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invite failed");
    }
  }

  return (
    <form onSubmit={submit}>
      <label>
        Invitee ID
        <input value={invitee} onChange={(e) => setInvitee(e.target.value)} />
      </label>
      <label>
        Role
        <select value={role} onChange={(e) => setRole(e.target.value)}>
          <option value="viewer">viewer</option>
          <option value="editor">editor</option>
        </select>
      </label>
      <button type="submit">Send invite</button>
      {sentId !== null && <p role="status">Invitation {sentId} sent</p>}
      {error !== null && <p role="alert">{error}</p>}
    </form>
  );
}
