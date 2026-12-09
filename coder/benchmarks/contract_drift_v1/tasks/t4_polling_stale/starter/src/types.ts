export interface Status {
  id: string;
  count: number;
}

export interface PollState {
  data: Status | null;
  error: string | null;
}
