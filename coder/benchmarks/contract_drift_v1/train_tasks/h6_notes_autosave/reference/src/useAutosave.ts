import { useCallback, useEffect, useRef, useState } from "react";
import { saveNote } from "./api";
import { idleSave, SaveError } from "./types";
import type { SaveState } from "./types";

/** Saves `text` to the note once it has stopped changing for `delayMs`. `flush` saves right away. */
export function useAutosave(noteId: string, text: string, delayMs: number): { state: SaveState; flush: () => void } {
  const [state, setState] = useState<SaveState>(idleSave);
  const latestText = useRef(text);
  const latestId = useRef(noteId);
  const savedText = useRef(text);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const alive = useRef(true);
  latestText.current = text;
  latestId.current = noteId;

  const clearTimer = useCallback(() => {
    if (timer.current !== undefined) clearTimeout(timer.current);
    timer.current = undefined;
  }, []);

  const flush = useCallback(() => {
    clearTimer();
    const id = latestId.current;
    const value = latestText.current;
    if (value === savedText.current) return;
    setState({ status: "saving", noteId: id });
    saveNote(id, value)
      .then(() => {
        if (!alive.current || latestId.current !== id) return;
        savedText.current = value;
        setState({ status: "saved", noteId: id, text: value });
      })
      .catch((e: unknown) => {
        if (!alive.current || latestId.current !== id) return;
        const error = e instanceof SaveError ? e : new SaveError(0, "Save failed");
        setState({ status: "error", noteId: id, error });
      });
  }, [clearTimer]);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  useEffect(() => {
    savedText.current = latestText.current;
    setState(idleSave);
  }, [noteId]);

  useEffect(() => {
    if (text === savedText.current) return;
    timer.current = setTimeout(flush, delayMs);
    return clearTimer;
  }, [noteId, text, delayMs, flush, clearTimer]);

  return { state, flush };
}
