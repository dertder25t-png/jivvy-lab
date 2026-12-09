import { readFileSync } from "node:fs";
import { render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { isShipment } from "./api";
import { ShipmentCard } from "./ShipmentCard";
import { SHIPMENT_URL, server } from "./mocks/server";

const body = (json: unknown) => http.get(SHIPMENT_URL, () => HttpResponse.json(json as never), { once: true });
const ok = { id: 8, carrier: "Zip", status: "delivered", stops: [], eta: null };

describe("isShipment", () => {
  it("accepts a full shipment and ignores extra fields", () => {
    expect(isShipment(ok)).toBe(true);
    expect(isShipment({ ...ok, eta: 2.5, stops: ["a"], note: "x" })).toBe(true);
  });

  it("rejects every malformed shape", () => {
    expect(isShipment(null)).toBe(false);
    expect(isShipment(undefined)).toBe(false);
    expect(isShipment("shipment")).toBe(false);
    expect(isShipment([ok])).toBe(false);
    expect(isShipment({ ...ok, id: "8" })).toBe(false);
    expect(isShipment({ ...ok, id: Number.NaN })).toBe(false);
    expect(isShipment({ ...ok, status: "lost" })).toBe(false);
    expect(isShipment({ ...ok, stops: "Oslo" })).toBe(false);
    expect(isShipment({ ...ok, stops: ["Oslo", 4] })).toBe(false);
    expect(isShipment({ ...ok, eta: "3" })).toBe(false);
    expect(isShipment({ ...ok, eta: Number.POSITIVE_INFINITY })).toBe(false);
    const { eta, ...noEta } = ok;
    expect(eta).toBeNull();
    expect(isShipment(noEta)).toBe(false);
  });
});

describe("ShipmentCard", () => {
  it("renders a valid shipment", async () => {
    render(<ShipmentCard />);
    expect(await screen.findByText("Acme Freight")).toBeInTheDocument();
    expect(screen.getByText(/status: in_transit/i)).toBeInTheDocument();
    expect(screen.getByText("Stops: Oslo, Hamburg")).toBeInTheDocument();
    expect(screen.getByText("ETA: 3 days")).toBeInTheDocument();
  });

  it("renders empty stops and null eta", async () => {
    server.use(body(ok));
    render(<ShipmentCard />);
    expect(await screen.findByText("Zip")).toBeInTheDocument();
    expect(screen.getByText("Stops: none")).toBeInTheDocument();
    expect(screen.getByText("ETA: unknown")).toBeInTheDocument();
  });

  it("rejects wrong field types, unknown status, bad stops, bad eta", async () => {
    for (const bad of [
      { ...ok, id: "7" },
      { ...ok, status: "lost" },
      { ...ok, stops: [1, 2] },
      { ...ok, eta: "soon" },
    ]) {
      server.use(body(bad));
      const { unmount } = render(<ShipmentCard />);
      expect(await screen.findByRole("alert")).toHaveTextContent("Invalid shipment data");
      unmount();
    }
  });

  it("rejects null, array and missing-field bodies", async () => {
    for (const bad of [null, [ok], { id: 7, status: "delivered", stops: [], eta: null }]) {
      server.use(body(bad));
      const { unmount } = render(<ShipmentCard />);
      expect(await screen.findByRole("alert")).toHaveTextContent("Invalid shipment data");
      unmount();
    }
  });

  it("keeps HTTP errors separate from invalid data", async () => {
    server.use(http.get(SHIPMENT_URL, () => new HttpResponse(null, { status: 500 }), { once: true }));
    render(<ShipmentCard />);
    expect(await screen.findByRole("alert")).toHaveTextContent("HTTP 500");
  });
});

describe("source hygiene", () => {
  it("uses no casts, any or ts-ignore in editable files", () => {
    for (const f of ["src/api.ts", "src/ShipmentCard.tsx"]) {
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
