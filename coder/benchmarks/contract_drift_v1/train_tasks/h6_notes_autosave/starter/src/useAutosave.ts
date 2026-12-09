import { useEffect, useState } from "react";
import { saveNote } from "./api";
import { idleSave, SaveError } from "./types";
import type { SaveState } from "./types";

/** Saves `text` to the note once it has stopped changing for `delayMs`. `flush` saves right away. */
export function useAutosave(noteId: string, text: string, delayMs: number): { state: SaveState; flush: () => void } {
  const [state, setState] = useState<SaveState>(idleSave);

  const save = () => {
    setState({ status: "saving", noteId });
    saveNote(noteId, text)
      .then(() => setState({ status: "saved", noteId, text }))
      .catch(() => setState({ status: "error", noteId, error: new SaveError(0, "Save failed") }));
  };

  useEffect(() => {
    setTimeout(save, delayMs);
  }, [text]);

  return { state, flush: save };
}
