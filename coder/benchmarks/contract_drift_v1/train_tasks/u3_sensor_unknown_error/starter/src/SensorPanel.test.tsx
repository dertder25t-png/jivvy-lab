import { render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { describeError } from "./errors";
import { SensorPanel } from "./SensorPanel";
import { HttpError } from "./types";
import { READING_URL, server } from "./mocks/server";

describe("describeError", () => {
  it("reads status and message from an HttpError", () => {
    expect(describeError(new HttpError(503, "Overloaded"))).toEqual({ status: 503, message: "Overloaded" });
  });
  it("reads the message of a plain Error", () => {
    expect(describeError(new TypeError("Failed to fetch"))).toEqual({ status: null, message: "Failed to fetch" });
  });
  it("accepts a string", () => {
    expect(describeError("boom")).toEqual({ status: null, message: "boom" });
  });
  it("accepts a plain object with status and message", () => {
    expect(describeError({ status: 418, message: "teapot" })).toEqual({ status: 418, message: "teapot" });
  });
  it("falls back for anything else", () => {
    expect(describeError(42)).toEqual({ status: null, message: "Unknown error" });
    expect(describeError(null)).toEqual({ status: null, message: "Unknown error" });
    expect(describeError({ status: "x" })).toEqual({ status: null, message: "Unknown error" });
  });
});

describe("SensorPanel", () => {
  it("renders the reading", async () => {
    render(<SensorPanel />);
    expect(await screen.findByText("s-1: 21.5°C")).toBeInTheDocument();
  });

  it("shows status and message for an HTTP failure", async () => {
    server.use(http.get(READING_URL, () => new HttpResponse("Overloaded", { status: 503 }), { once: true }));
    render(<SensorPanel />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Sensor error (503): Overloaded");
  });

  it("shows just the message for a malformed body (thrown string)", async () => {
    server.use(http.get(READING_URL, () => HttpResponse.json({ sensorId: "s-1" }), { once: true }));
    render(<SensorPanel />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/^Sensor error: Malformed reading$/);
  });

  it("shows a message for a network failure without a status", async () => {
    server.use(http.get(READING_URL, () => HttpResponse.error(), { once: true }));
    render(<SensorPanel />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/^Sensor error: .+/);
    expect(alert).not.toHaveTextContent("(");
  });
});
