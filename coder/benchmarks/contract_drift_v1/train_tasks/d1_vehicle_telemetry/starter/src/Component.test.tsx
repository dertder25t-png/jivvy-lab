import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { TelemetryFeed } from "./Component";
import { reducer } from "./reducer";
import { initialState } from "./types";
import type { TelemetryEvent } from "./types";
import { sample, server } from "./mocks/server";

describe("TelemetryFeed", () => {
  it("renders speed and battery events", async () => {
    render(<TelemetryFeed />);
    expect(await screen.findByText("Speed 142 km/h")).toBeInTheDocument();
    expect(await screen.findByText("Battery 80%")).toBeInTheDocument();
  });

  it("renders fault events with code and severity", async () => {
    render(<TelemetryFeed />);
    expect(await screen.findByText("Fault P0301 (low)")).toBeInTheDocument();
    expect(await screen.findByText("Fault U0100 (high)")).toBeInTheDocument();
  });

  it("counts only high severity faults as alerts", async () => {
    render(<TelemetryFeed />);
    expect(await screen.findByText("Alerts: 2")).toBeInTheDocument();
  });

  it("dismissing a low fault keeps alerts, dismissing a high fault lowers them", async () => {
    const user = userEvent.setup();
    render(<TelemetryFeed />);
    await screen.findByText("Alerts: 2");
    await user.click(screen.getByRole("button", { name: "Dismiss f1" }));
    expect(await screen.findByText("Alerts: 2")).toBeInTheDocument();
    expect(screen.queryByText("Fault P0301 (low)")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Dismiss f2" }));
    expect(await screen.findByText("Alerts: 1")).toBeInTheDocument();
  });

  it("shows only a low fault with zero alerts", async () => {
    const only: TelemetryEvent[] = [{ kind: "fault", id: "f9", code: "P0420", severity: "low" }];
    server.use(http.get("http://localhost/api/telemetry", () => HttpResponse.json(only)));
    render(<TelemetryFeed />);
    expect(await screen.findByText("Fault P0420 (low)")).toBeInTheDocument();
    expect(screen.getByText("Alerts: 0")).toBeInTheDocument();
  });
});

describe("reducer", () => {
  it("loaded counts alerts with strict thresholds", () => {
    const s = reducer(initialState, { type: "loaded", events: sample });
    expect(s.alerts).toBe(2);
    expect(s.events).toHaveLength(4);
    const edge: TelemetryEvent[] = [
      { kind: "speed", id: "a", kmh: 130 },
      { kind: "battery", id: "b", percent: 20 },
      { kind: "speed", id: "c", kmh: 131 },
      { kind: "battery", id: "d", percent: 19 },
    ];
    expect(reducer(initialState, { type: "loaded", events: edge }).alerts).toBe(2);
  });

  it("dismiss removes the event and recomputes alerts", () => {
    const loaded = reducer(initialState, { type: "loaded", events: sample });
    expect(reducer(loaded, { type: "dismiss", id: "s1" }).alerts).toBe(1);
    expect(reducer(loaded, { type: "dismiss", id: "f1" }).alerts).toBe(2);
  });
});
