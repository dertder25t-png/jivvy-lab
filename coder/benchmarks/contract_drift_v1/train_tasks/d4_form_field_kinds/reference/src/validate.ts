import type { Errors, FieldSpec, Values } from "./types";

export function validateField(field: FieldSpec, value: string): string | null {
  switch (field.kind) {
    case "text":
      return value.length > field.maxLength ? `${field.label} must be at most ${field.maxLength} characters` : null;
    case "select":
      return field.options.includes(value) ? null : `${field.label} must be one of: ${field.options.join(", ")}`;
    case "checkbox":
      return field.required && value !== "true" ? `${field.label} must be checked` : null;
    case "range": {
      const n = Number(value);
      if (value.trim() === "" || Number.isNaN(n) || n < field.min || n > field.max) {
        return `${field.label} must be between ${field.min} and ${field.max}`;
      }
      return null;
    }
    default: {
      const unhandled: never = field;
      return unhandled;
    }
  }
}

export function validateAll(fields: FieldSpec[], values: Values): Errors {
  const errors: Errors = {};
  for (const f of fields) {
    const message = validateField(f, values[f.name] ?? "");
    if (message !== null) errors[f.name] = message;
  }
  return errors;
}
