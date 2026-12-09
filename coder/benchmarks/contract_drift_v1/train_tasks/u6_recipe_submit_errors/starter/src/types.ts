export interface Recipe {
  id: number;
  title: string;
}

export class RecipeApiError extends Error {
  readonly status: number;

  constructor(status: number) {
    super(`HTTP ${status}`);
    this.name = "RecipeApiError";
    this.status = status;
  }
}

/** 403: the recipe is private. */
export class PrivateRecipeError extends RecipeApiError {
  constructor() {
    super(403);
    this.name = "PrivateRecipeError";
  }
}

/** 422: the server rejected the input; `problems` are the strings from the response body's `errors` array. */
export class RecipeValidationError extends RecipeApiError {
  readonly problems: string[];

  constructor(problems: string[]) {
    super(422);
    this.name = "RecipeValidationError";
    this.problems = problems;
  }
}

export type SubmitState =
  | { kind: "idle" }
  | { kind: "saving" }
  | { kind: "saved"; recipe: Recipe }
  | { kind: "invalid"; problems: string[] }
  | { kind: "private" }
  | { kind: "failed" };
