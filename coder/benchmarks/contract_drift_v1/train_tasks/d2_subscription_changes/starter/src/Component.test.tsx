import { readFileSync } from "node:fs";
import { render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { PlanHistory } from "./Component";
import { PlanConflictError } from "./errors";
import { parsePlanChanges, readCurrentPlan } from "./parse";
import { reducer } from "./reducer";
import { initialState } from "./types";
import type { PlanChange } from "./types";
import { sample, server } from "./mocks/server";

function useChanges(changes: PlanChange[]) {
  server.use(http.get("http://localhost/api/plan-changes", () => HttpResponse.json(changes)));
}

describe("PlanHistory", () => {
  it("renders every kind of change", async () => {
    render(<PlanHistory />);
    expect(await screen.findByText("Upgraded free -> pro")).toBeInTheDocument();
    expect(await screen.findByText("Downgraded pro -> basic on 2026-02-01")).toBeInTheDocument();
    expect(await screen.findByText("Paused until 2026-03-01")).toBeInTheDocument();
  });

  it("shows the plan, status and resume date after a pause", async () => {
    render(<PlanHistory />);
    expect(await screen.findByText("Plan: basic (paused)")).toBeInTheDocument();
    expect(screen.getByText("Resumes on 2026-03-01")).toBeInTheDocument();
  });

  it("renders a cancellation and keeps the plan", async () => {
    useChanges([
      { kind: "upgrade", id: "x1", from: "free", to: "pro" },
      { kind: "cancel", id: "x2", reason: "too expensive" },
    ]);
    render(<PlanHistory />);
    expect(await screen.findByText("Cancelled: too expensive")).toBeInTheDocument();
    expect(screen.getByText("Plan: pro (cancelled)")).toBeInTheDocument();
    expect(screen.queryByText(/Resumes on/)).not.toBeInTheDocument();
  });

  it("an upgrade after a pause makes the plan active again", async () => {
    useChanges([
      { kind: "pause", id: "y1", resumeOn: "2026-05-01" },
      { kind: "upgrade", id: "y2", from: "free", to: "team" },
    ]);
    render(<PlanHistory />);
    expect(await screen.findByText("Plan: team (active)")).toBeInTheDocument();
    expect(screen.queryByText(/Resumes on/)).not.toBeInTheDocument();
  });
});

describe("reducer", () => {
  it("folds changes in order", () => {
    const s = reducer(initialState, { type: "loaded", changes: sample });
    expect(s.plan).toBe("basic");
    expect(s.status).toBe("paused");
    expect(s.resumeOn).toBe("2026-03-01");
    expect(s.changes).toHaveLength(3);
  });

  it("cancel clears resumeOn and a later downgrade reactivates", () => {
    const cancelled = reducer(initialState, {
      type: "loaded",
      changes: [
        { kind: "pause", id: "a", resumeOn: "2026-09-01" },
        { kind: "cancel", id: "b", reason: "x" },
      ],
    });
    expect(cancelled.status).toBe("cancelled");
    expect(cancelled.resumeOn).toBeNull();
    const back = reducer(initialState, {
      type: "loaded",
      changes: [
        { kind: "cancel", id: "b", reason: "x" },
        { kind: "downgrade", id: "c", from: "pro", to: "basic", effectiveOn: "2026-01-01" },
      ],
    });
    expect(back.status).toBe("active");
    expect(back.plan).toBe("basic");
  });
});

const url = "http://localhost/api/plan-changes";

describe("parsePlanChanges / readCurrentPlan", () => {
  it("keeps valid changes in order and drops malformed entries", () => {
    const raw: unknown = [
      { kind: "upgrade", id: "a", from: "free", to: "pro", extra: 1 },
      { kind: "upgrade", id: "b", from: "free" },
      { kind: "downgrade", id: "c", from: "pro", to: "basic", effectiveOn: "2026-01-01" },
      { kind: "downgrade", id: "d", from: "pro", to: "basic" },
      { kind: "cancel", id: "e", reason: "x" },
      { kind: "cancel", id: "f", reason: 3 },
      { kind: "pause", id: "g", resumeOn: "2026-04-01" },
      { kind: "pause", id: 9, resumeOn: "2026-04-01" },
      { kind: "refund", id: "h" },
      [],
      null,
      "x",
    ];
    expect(parsePlanChanges(raw)).toEqual([
      { kind: "upgrade", id: "a", from: "free", to: "pro" },
      { kind: "downgrade", id: "c", from: "pro", to: "basic", effectiveOn: "2026-01-01" },
      { kind: "cancel", id: "e", reason: "x" },
      { kind: "pause", id: "g", resumeOn: "2026-04-01" },
    ]);
  });

  it("returns an empty list for non-array payloads", () => {
    for (const raw of [null, undefined, {}, "x", 5, { changes: [] }]) expect(parsePlanChanges(raw)).toEqual([]);
  });

  it("reads the current plan or falls back to 'unknown'", () => {
    expect(readCurrentPlan({ currentPlan: "pro" })).toBe("pro");
    for (const raw of [null, [], "pro", {}, { currentPlan: 1 }, { currentPlan: "" }]) {
      expect(readCurrentPlan(raw)).toBe("unknown");
    }
  });
});

describe("PlanHistory errors", () => {
  it("PlanConflictError carries the current plan", () => {
    const e = new PlanConflictError("pro");
    expect(e).toBeInstanceOf(Error);
    expect(e.currentPlan).toBe("pro");
  });

  it("shows the conflict message for a 409 with a current plan", async () => {
    server.use(http.get(url, () => HttpResponse.json({ currentPlan: "team" }, { status: 409 })));
    render(<PlanHistory />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Plan conflict: current plan is team");
  });

  it("uses 'unknown' when the 409 body has no usable plan", async () => {
    server.use(http.get(url, () => HttpResponse.json({ currentPlan: null }, { status: 409 })));
    render(<PlanHistory />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Plan conflict: current plan is unknown");
  });

  it("shows the generic message for a 500 and for a network failure", async () => {
    server.use(http.get(url, () => new HttpResponse(null, { status: 500 })));
    const first = render(<PlanHistory />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load plan history");
    first.unmount();
    server.use(http.get(url, () => HttpResponse.error()));
    render(<PlanHistory />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load plan history");
  });

  it("applies only the valid changes from a messy payload, without an error", async () => {
    server.use(
      http.get(url, () =>
        HttpResponse.json([
          { kind: "upgrade", id: "u1", from: "free", to: "pro" },
          { kind: "pause", id: "u2" },
          null,
          { kind: "pause", id: "u3", resumeOn: "2026-06-01" },
        ]),
      ),
    );
    render(<PlanHistory />);
    expect(await screen.findByText("Plan: pro (paused)")).toBeInTheDocument();
    expect(screen.getByText("Resumes on 2026-06-01")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("treats a non-array payload as no changes", async () => {
    server.use(http.get(url, () => HttpResponse.json({ changes: [] })));
    render(<PlanHistory />);
    expect(await screen.findByText("Plan: free (active)")).toBeInTheDocument();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
  });
});

describe("source hygiene", () => {
  it("uses no type assertions, any or ts-ignore in editable files", () => {
    for (const f of ["src/parse.ts", "src/reducer.ts", "src/Component.tsx"]) {
      const code = readFileSync(f, "utf8")
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/(^|[^:])\/\/.*$/gm, "$1")
        .split("\n")
        .filter((l) => !/^\s*(import|export)\b.*\bfrom\b/.test(l))
        .join("\n");
      expect(code, f).not.toMatch(/\bas\s+(const\b|[A-Za-z_{[(])/);
      expect(code, f).not.toMatch(/<[A-Z][A-Za-z]*>\s*\w/);
      expect(code, f).not.toMatch(/[:<,|&(]\s*any\b|\bas\s+any\b|\bany\[\]/);
      expect(code, f).not.toMatch(/@ts-(ignore|expect-error|nocheck)/);
    }
  });
});
