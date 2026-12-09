export interface SearchResult {
  id: string;
  title: string;
}

export interface SearchState {
  results: SearchResult[];
  loading: boolean;
  error: string | null;
}

export const idleState: SearchState = { results: [], loading: false, error: null };
