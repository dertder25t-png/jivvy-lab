export interface Track {
  id: number;
  title: string;
}

export interface Playlist {
  name: string;
  tracks: Track[];
}

export class PlaylistError extends Error {
  readonly status: number;

  constructor(status: number) {
    super(`HTTP ${status}`);
    this.name = "PlaylistError";
    this.status = status;
  }
}

/** 404: the playlist does not exist. */
export class MissingPlaylistError extends PlaylistError {
  constructor() {
    super(404);
    this.name = "MissingPlaylistError";
  }
}

/** 503: the service is busy; retryAfterSeconds is null when the Retry-After header is absent/invalid. */
export class BusyError extends PlaylistError {
  readonly retryAfterSeconds: number | null;

  constructor(retryAfterSeconds: number | null) {
    super(503);
    this.name = "BusyError";
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

export type ViewState =
  | { kind: "loading" }
  | { kind: "ready"; playlist: Playlist }
  | { kind: "missing" }
  | { kind: "busy"; retryAfterSeconds: number | null }
  | { kind: "failed" };
