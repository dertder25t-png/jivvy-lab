import { render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { PlanHistory } from "./Component";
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
