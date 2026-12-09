import type { IngredientId, IngredientInfo, RecipeLine, RecipeSummary } from "./types";

export async function addLine(slug: string, line: RecipeLine): Promise<RecipeSummary> {
  const res = await fetch(`http://localhost/api/recipes/${slug}/lines`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(line),
  });
  if (!res.ok) throw new Error(`Could not add line (${res.status})`);
  const summary: RecipeSummary = await res.json();
  return summary;
}

export async function fetchIngredient(id: IngredientId): Promise<IngredientInfo> {
  const res = await fetch(`http://localhost/api/ingredients/${id}`);
  if (!res.ok) throw new Error(`Ingredient lookup failed (${res.status})`);
  const info: IngredientInfo = await res.json();
  return info;
}
