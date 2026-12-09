import { useState } from "react";
import { useAutosave } from "./useAutosave";

export function NoteEditor({ noteId, delayMs }: { noteId: string; delayMs: number }) {
  const [text, setText] = useState("Draft: ");
  const { state, flush } = useAutosave(noteId, text, delayMs);

  return (
    <div>
      <label>
        Note
        <textarea value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      <button onClick={flush}>Save now</button>
      {state.status === "saving" && <p role="status">Saving</p>}
      {state.status === "saved" && <p>Saved</p>}
      {state.status === "error" && (
        <p role="alert">{state.error.status === 409 ? "Conflict: reload the note" : `Save failed (${state.error.status})`}</p>
      )}
    </div>
  );
}
