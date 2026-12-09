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
      {state.status === "error" && <p role="alert">Save failed</p>}
    </div>
  );
}
