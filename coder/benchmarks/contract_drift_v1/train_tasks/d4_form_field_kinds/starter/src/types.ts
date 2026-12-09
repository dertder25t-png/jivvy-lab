export const FORM_URL = "http://localhost/api/form";

export const FIELD_KINDS = ["text", "select", "checkbox", "range"] as const;

export type FieldKind = (typeof FIELD_KINDS)[number];

export type FieldSpec =
  | { kind: "text"; name: string; label: string; maxLength: number }
  | { kind: "select"; name: string; label: string; options: string[] }
  | { kind: "checkbox"; name: string; label: string; required: boolean }
  | { kind: "range"; name: string; label: string; min: number; max: number; step: number };

export type Values = Record<string, string>;
export type Errors = Record<string, string>;
