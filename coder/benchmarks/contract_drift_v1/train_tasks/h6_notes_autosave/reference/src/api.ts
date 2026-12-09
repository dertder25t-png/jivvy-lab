import { SaveError } from "./types";

export async function saveNote(noteId: string, text: string): Promise<void> {
  const res = await fetch(`http://localhost/api/notes/${encodeURIComponent(noteId)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  if (!res.ok) throw new SaveError(res.status, `HTTP ${res.status}`);
}
