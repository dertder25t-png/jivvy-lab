import { PrivateRecipeError, RecipeApiError, RecipeValidationError } from "./types";
import type { Recipe } from "./types";

async function readProblems(res: Response): Promise<string[]> {
  try {
    const body: unknown = await res.json();
    if (typeof body === "object" && body !== null && "errors" in body && Array.isArray(body.errors)) {
      return body.errors.filter((e: unknown): e is string => typeof e === "string");
    }
  } catch {
    // body was not JSON
  }
  return [];
}

export async function saveRecipe(title: string): Promise<Recipe> {
  const res = await fetch("http://localhost/api/recipes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title }),
  });
  if (res.status === 403) throw new PrivateRecipeError();
  if (res.status === 422) throw new RecipeValidationError(await readProblems(res));
  if (!res.ok) throw new RecipeApiError(res.status);
  return res.json();
}
