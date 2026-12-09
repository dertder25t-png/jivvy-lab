import type { Recipe } from "./types";

export async function saveRecipe(title: string): Promise<Recipe> {
  const res = await fetch("http://localhost/api/recipes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title }),
  });
  return (await res.json()) as Recipe;
}
