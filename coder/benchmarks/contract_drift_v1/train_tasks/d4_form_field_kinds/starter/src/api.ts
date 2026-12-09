import { FORM_URL } from "./types";
import type { FieldSpec } from "./types";

export function parseFieldSpecs(raw: unknown): FieldSpec[] {
  return [];
}

export async function loadFields(): Promise<FieldSpec[]> {
  const res = await fetch(FORM_URL);
  return res.json();
}
