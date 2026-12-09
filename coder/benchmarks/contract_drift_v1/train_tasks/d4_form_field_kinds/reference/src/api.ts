import { FIELD_KINDS, FORM_URL } from "./types";
import type { FieldKind, FieldSpec } from "./types";
import { FormLoadError } from "./errors";

const INVALID = "Invalid form spec";

function fieldKind(value: unknown): FieldKind | null {
  return FIELD_KINDS.find((k) => k === value) ?? null;
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function parseField(raw: unknown): FieldSpec {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) throw new Error(INVALID);
  if (!("kind" in raw) || !("name" in raw) || !("label" in raw)) throw new Error(INVALID);
  const kind = fieldKind(raw.kind);
  if (kind === null || typeof raw.name !== "string" || typeof raw.label !== "string") throw new Error(INVALID);
  const { name, label } = raw;
  switch (kind) {
    case "text":
      if (!("maxLength" in raw) || !isFiniteNumber(raw.maxLength)) throw new Error(INVALID);
      return { kind, name, label, maxLength: raw.maxLength };
    case "select":
      if (!("options" in raw) || !Array.isArray(raw.options)) throw new Error(INVALID);
      if (!raw.options.every((o) => typeof o === "string")) throw new Error(INVALID);
      return { kind, name, label, options: raw.options.map(String) };
    case "checkbox":
      if (!("required" in raw) || typeof raw.required !== "boolean") throw new Error(INVALID);
      return { kind, name, label, required: raw.required };
    case "range":
      if (!("min" in raw) || !("max" in raw) || !("step" in raw)) throw new Error(INVALID);
      if (!isFiniteNumber(raw.min) || !isFiniteNumber(raw.max) || !isFiniteNumber(raw.step)) throw new Error(INVALID);
      return { kind, name, label, min: raw.min, max: raw.max, step: raw.step };
    default: {
      const unhandled: never = kind;
      return unhandled;
    }
  }
}

export function parseFieldSpecs(raw: unknown): FieldSpec[] {
  if (!Array.isArray(raw)) throw new Error(INVALID);
  return raw.map(parseField);
}

export async function loadFields(): Promise<FieldSpec[]> {
  const res = await fetch(FORM_URL);
  if (!res.ok) throw new FormLoadError(res.status);
  const body: unknown = await res.json();
  return parseFieldSpecs(body);
}
