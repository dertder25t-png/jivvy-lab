export class SaveError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "SaveError";
    this.status = status;
  }
}

export type SaveState =
  | { status: "idle" }
  | { status: "saving"; noteId: string }
  | { status: "saved"; noteId: string; text: string }
  | { status: "error"; noteId: string; error: SaveError };

export const idleSave: SaveState = { status: "idle" };
