import { readFileSync } from "node:fs";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { DynamicForm } from "./Component";
import { loadFields, parseFieldSpecs } from "./api";
import { FormLoadError } from "./errors";
import { validateAll, validateField } from "./validate";
import type { FieldSpec } from "./types";
import { sample, server } from "./mocks/server";
import { FORM_URL } from "./types";

describe("validateField", () => {
  it("validates each kind with the documented messages", () => {
    expect(validateField(sample[0], "abcdef")).toBe("Nickname must be at most 5 characters");
    expect(validateField(sample[0], "abcde")).toBeNull();
    expect(validateField(sample[1], "green")).toBe("Team must be one of: red, blue");
    expect(validateField(sample[1], "blue")).toBeNull();
    expect(validateField(sample[2], "false")).toBe("Terms must be checked");
    expect(validateField(sample[2], "true")).toBeNull();
    expect(validateField(sample[3], "101")).toBe("Volume must be between 0 and 100");
    expect(validateField(sample[3], "")).toBe("Volume must be between 0 and 100");
    expect(validateField(sample[3], "abc")).toBe("Volume must be between 0 and 100");
    expect(validateField(sample[3], "100")).toBeNull();
  });

  it("an optional checkbox never errors; validateAll keys errors by name", () => {
    expect(validateField({ kind: "checkbox", name: "n", label: "News", required: false }, "false")).toBeNull();
    expect(validateAll(sample, { nick: "abcdef", team: "red", terms: "true", volume: "-1" })).toEqual({
      nick: "Nickname must be at most 5 characters",
      volume: "Volume must be between 0 and 100",
    });
  });
});

describe("DynamicForm", () => {
  it("renders an input per field kind with range attributes", async () => {
    render(<DynamicForm />);
    expect(await screen.findByLabelText("Nickname")).toHaveAttribute("type", "text");
    expect(screen.getByRole("combobox", { name: "Team" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Terms" })).not.toBeChecked();
    const volume = screen.getByRole("spinbutton", { name: "Volume" });
    expect(volume).toHaveAttribute("min", "0");
    expect(volume).toHaveAttribute("max", "100");
    expect(volume).toHaveAttribute("step", "5");
    expect(volume).toHaveValue(0);
  });

  it("shows an error per invalid field and no success message", async () => {
    const user = userEvent.setup();
    render(<DynamicForm />);
    await user.type(await screen.findByLabelText("Nickname"), "abcdefg");
    const volume = screen.getByRole("spinbutton", { name: "Volume" });
    await user.clear(volume);
    await user.type(volume, "150");
    await user.click(screen.getByRole("button", { name: "Save" }));
    const alerts = (await screen.findAllByRole("alert")).map((a) => a.textContent);
    expect(alerts).toEqual([
      "Nickname must be at most 5 characters",
      "Terms must be checked",
      "Volume must be between 0 and 100",
    ]);
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });

  it("saves when everything is valid", async () => {
    const user = userEvent.setup();
    render(<DynamicForm />);
    await user.type(await screen.findByLabelText("Nickname"), "ana");
    await user.selectOptions(screen.getByRole("combobox", { name: "Team" }), "blue");
    await user.click(screen.getByRole("checkbox", { name: "Terms" }));
    const volume = screen.getByRole("spinbutton", { name: "Volume" });
    await user.clear(volume);
    await user.type(volume, "55");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    expect(screen.queryAllByRole("alert")).toHaveLength(0);
  });

  it("a form of only ranges defaults each to its min", async () => {
    const only: FieldSpec[] = [{ kind: "range", name: "r", label: "Level", min: 3, max: 9, step: 2 }];
    server.use(http.get("http://localhost/api/form", () => HttpResponse.json(only)));
    const user = userEvent.setup();
    render(<DynamicForm />);
    expect(await screen.findByRole("spinbutton", { name: "Level" })).toHaveValue(3);
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Saved")).toBeInTheDocument();
  });
});

describe("parseFieldSpecs", () => {
  it("accepts every kind and drops extra properties", () => {
    expect(parseFieldSpecs(sample)).toEqual(sample);
    expect(parseFieldSpecs([{ kind: "checkbox", name: "n", label: "N", required: false, extra: 1 }])).toEqual([
      { kind: "checkbox", name: "n", label: "N", required: false },
    ]);
    expect(parseFieldSpecs([])).toEqual([]);
  });

  it("throws Error('Invalid form spec') for every malformed payload", () => {
    const bad: unknown[] = [
      null,
      { kind: "text" },
      [null],
      [[]],
      ["text"],
      [{ kind: "slider", name: "s", label: "S" }],
      [{ kind: "text", name: "t", label: "T" }],
      [{ kind: "text", name: "t", label: "T", maxLength: "5" }],
      [{ kind: "text", name: 4, label: "T", maxLength: 5 }],
      [{ kind: "select", name: "s", label: "S", options: "a" }],
      [{ kind: "select", name: "s", label: "S", options: ["a", 2] }],
      [{ kind: "checkbox", name: "c", label: "C", required: "yes" }],
      [{ kind: "range", name: "r", label: "R", min: 0, max: 10 }],
      [{ kind: "range", name: "r", label: "R", min: 0, max: "10", step: 1 }],
      [sample[0], { kind: "range", name: "r", label: "R", min: Number.NaN, max: 1, step: 1 }],
    ];
    for (const raw of bad) expect(() => parseFieldSpecs(raw), JSON.stringify(raw)).toThrow("Invalid form spec");
  });
});

describe("loadFields", () => {
  it("returns parsed specs", async () => {
    expect(await loadFields()).toEqual(sample);
  });

  it("rejects with a FormLoadError carrying the status on a non-OK response", async () => {
    server.use(http.get(FORM_URL, () => new HttpResponse(null, { status: 503 })));
    const err: unknown = await loadFields().catch((e: unknown) => e);
    expect(err).toBeInstanceOf(FormLoadError);
    expect(err instanceof FormLoadError && err.status).toBe(503);
  });

  it("rejects with a plain Error (not a FormLoadError) for an invalid body", async () => {
    server.use(http.get(FORM_URL, () => HttpResponse.json([{ kind: "slider", name: "s", label: "S" }])));
    const err: unknown = await loadFields().catch((e: unknown) => e);
    expect(err).toBeInstanceOf(Error);
    expect(err).not.toBeInstanceOf(FormLoadError);
  });
});

describe("DynamicForm load failures", () => {
  it("shows the status for a FormLoadError and no form", async () => {
    server.use(http.get(FORM_URL, () => new HttpResponse(null, { status: 404 })));
    render(<DynamicForm />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Form unavailable (HTTP 404)");
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });

  it("shows a generic message for a network error", async () => {
    server.use(http.get(FORM_URL, () => HttpResponse.error()));
    render(<DynamicForm />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load form");
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });

  it("shows the generic message for an invalid spec body", async () => {
    server.use(http.get(FORM_URL, () => HttpResponse.json({ fields: [] })));
    render(<DynamicForm />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load form");
  });
});

describe("source hygiene", () => {
  it("uses no casts, any or ts-ignore in editable files", () => {
    for (const f of ["src/api.ts", "src/validate.ts", "src/Component.tsx"]) {
      const code = readFileSync(f, "utf8")
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/(^|[^:])\/\/.*$/gm, "$1")
        .split("\n")
        .filter((l) => !/^\s*(import|export)\b.*\bfrom\b/.test(l))
        .join("\n");
      expect(code, f).not.toMatch(/\bas\s+(const\b|[A-Za-z_{[(])/);
      expect(code, f).not.toMatch(/(=|\(|,|return)\s*<[A-Z]\w*(\[\])?>\s*[\w(]/);
      expect(code, f).not.toMatch(/\bany\b/);
      expect(code, f).not.toMatch(/@ts-ignore|@ts-expect-error/);
    }
  });
});
