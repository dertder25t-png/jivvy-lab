import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { loadFields } from "./api";
import { FormLoadError } from "./errors";
import { validateAll } from "./validate";
import type { Errors, FieldSpec, Values } from "./types";

function initialValue(f: FieldSpec): string {
  switch (f.kind) {
    case "text":
      return "";
    case "select":
      return f.options[0] ?? "";
    case "checkbox":
      return "false";
    case "range":
      return String(f.min);
    default: {
      const unhandled: never = f;
      return unhandled;
    }
  }
}

export function DynamicForm() {
  const [fields, setFields] = useState<FieldSpec[]>([]);
  const [values, setValues] = useState<Values>({});
  const [errors, setErrors] = useState<Errors>({});
  const [saved, setSaved] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const specs = await loadFields();
        if (!active) return;
        setFields(specs);
        setValues(Object.fromEntries(specs.map((f) => [f.name, initialValue(f)])));
      } catch (err: unknown) {
        if (!active) return;
        setLoadError(err instanceof FormLoadError ? `Form unavailable (HTTP ${err.status})` : "Could not load form");
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, []);

  const set = (name: string, value: string) => setValues((v) => ({ ...v, [name]: value }));

  function renderField(f: FieldSpec): ReactNode {
    const value = values[f.name] ?? "";
    switch (f.kind) {
      case "text":
        return <input id={f.name} type="text" value={value} onChange={(e) => set(f.name, e.target.value)} />;
      case "select":
        return (
          <select id={f.name} value={value} onChange={(e) => set(f.name, e.target.value)}>
            {f.options.map((o) => (
              <option key={o} value={o}>
                {o}
              </option>
            ))}
          </select>
        );
      case "checkbox":
        return <input id={f.name} type="checkbox" checked={value === "true"} onChange={(e) => set(f.name, String(e.target.checked))} />;
      case "range":
        return (
          <input
            id={f.name}
            type="number"
            min={f.min}
            max={f.max}
            step={f.step}
            value={value}
            onChange={(e) => set(f.name, e.target.value)}
          />
        );
      default: {
        const unhandled: never = f;
        return unhandled;
      }
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    const found = validateAll(fields, values);
    setErrors(found);
    setSaved(Object.keys(found).length === 0);
  }

  if (loadError !== null) return <p role="alert">{loadError}</p>;

  return (
    <form noValidate onSubmit={submit}>
      {fields.map((f) => (
        <div key={f.name}>
          <label htmlFor={f.name}>{f.label}</label>
          {renderField(f)}
        </div>
      ))}
      <button type="submit">Save</button>
      {fields.map((f) => (errors[f.name] ? <p key={f.name} role="alert">{errors[f.name]}</p> : null))}
      {saved && <p>Saved</p>}
    </form>
  );
}
