import { readFileSync } from "node:fs";
import { render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { describeError } from "./errors";
import { parseReading } from "./reading";
import { SensorPanel } from "./SensorPanel";
import { HttpError, Level } from "./types";
import { READING_URL, server } from "./mocks/server";

const good = { sensorId: "s-1", celsius: 21.5, level: "normal" };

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
    expect(describeError({ status: 500 })).toEqual({ status: null, message: "Unknown error" });
    expect(describeError({ status: 500, message: 7 })).toEqual({ status: null, message: "Unknown error" });
  });
});

describe("parseReading", () => {
  it("accepts a valid payload and drops extra fields", () => {
    expect(parseReading(good)).toEqual(good);
    expect(parseReading({ ...good, level: Level.Critical, extra: [1] })).toEqual({ ...good, level: "critical" });
  });

  it("throws the plain string 'Malformed reading' for every malformed payload", () => {
    const bad: unknown[] = [
      null,
      undefined,
      "text",
      7,
      [],
      [good],
      {},
      { ...good, sensorId: 5 },
      { ...good, sensorId: "S-1" },
      { ...good, sensorId: "sensor1" },
      { ...good, celsius: "21" },
      { ...good, celsius: null },
      { ...good, celsius: Number.NaN },
      { ...good, celsius: Number.POSITIVE_INFINITY },
      { ...good, level: "panic" },
      { ...good, level: undefined },
      { sensorId: "s-1", celsius: 1 },
    ];
    for (const payload of bad) {
      let thrown: unknown = "nothing thrown";
      try {
        parseReading(payload);
      } catch (e: unknown) {
        thrown = e;
      }
      expect(thrown, JSON.stringify(payload)).toBe("Malformed reading");
    }
  });
});

describe("SensorPanel", () => {
  it("renders the reading", async () => {
    render(<SensorPanel />);
    expect(await screen.findByText("s-1: 21.5°C")).toBeInTheDocument();
  });

  it("marks a critical reading", async () => {
    server.use(http.get(READING_URL, () => HttpResponse.json({ ...good, level: "critical" }), { once: true }));
    render(<SensorPanel />);
    expect(await screen.findByText("s-1: 21.5°C (critical)")).toBeInTheDocument();
  });

  it("does not mark a warn reading", async () => {
    server.use(http.get(READING_URL, () => HttpResponse.json({ ...good, level: "warn" }), { once: true }));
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

  it("treats a bad sensor id as malformed", async () => {
    server.use(http.get(READING_URL, () => HttpResponse.json({ ...good, sensorId: "S-1" }), { once: true }));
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

describe("source hygiene", () => {
  it("uses no type assertions, any or ts-ignore in editable files", () => {
    for (const f of ["src/errors.ts", "src/reading.ts", "src/SensorPanel.tsx"]) {
      const code = readFileSync(f, "utf8")
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/(^|\s)\/\/.*$/gm, "$1")
        .split("\n")
        .filter((l) => !/^\s*(import|export)\b.*\bfrom\b/.test(l))
        .join("\n");
      expect(code, f).not.toMatch(/\bas\s+(const\b|[A-Za-z_{[(])/);
      expect(code, f).not.toMatch(/<[A-Z][A-Za-z]*>\s*\w/);
      expect(code, f).not.toMatch(/\bany\b/);
      expect(code, f).not.toMatch(/@ts-/);
    }
  });
});
