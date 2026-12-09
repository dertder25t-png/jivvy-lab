import { readFileSync } from "node:fs";
import { render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { fetchProduct } from "./api";
import { parseProduct } from "./parse";
import { ProductView } from "./ProductView";
import { productUrl, server } from "./mocks/server";

const good = { sku: "x1", title: "Lamp", stock: { status: "preorder", history: [1, 2] } };

describe("parseProduct", () => {
  it("accepts a valid product (extra fields allowed, empty history allowed)", () => {
    expect(parseProduct(good)).toEqual(good);
    expect(parseProduct({ ...good, stock: { status: "active", history: [] }, more: 1 })).toEqual({
      ...good,
      stock: { status: "active", history: [] },
    });
  });

  it("rejects every kind of malformed payload", () => {
    const bad: unknown[] = [
      null,
      undefined,
      "text",
      42,
      [],
      [good],
      {},
      { ...good, sku: 5 },
      { ...good, title: null },
      { sku: "x1", title: "Lamp" },
      { ...good, stock: null },
      { ...good, stock: [] },
      { ...good, stock: { history: [1] } },
      { ...good, stock: { status: "sold-out", history: [1] } },
      { ...good, stock: { status: "active" } },
      { ...good, stock: { status: "active", history: "1,2" } },
      { ...good, stock: { status: "active", history: [1, "2"] } },
      { ...good, stock: { status: "active", history: [1, null] } },
    ];
    for (const b of bad) expect(parseProduct(b)).toBeNull();
  });
});

describe("fetchProduct", () => {
  it("returns the parsed product or null for invalid data", async () => {
    expect((await fetchProduct("kb-100"))?.title).toBe("Mechanical Keyboard");
    server.use(http.get(productUrl("bad"), () => HttpResponse.json({ sku: "bad" })));
    expect(await fetchProduct("bad")).toBeNull();
  });
});

describe("ProductView", () => {
  it("renders a valid product", async () => {
    render(<ProductView sku="kb-100" />);
    expect(await screen.findByText("Mechanical Keyboard")).toBeInTheDocument();
    expect(screen.getByText("Status: active")).toBeInTheDocument();
    expect(screen.getByText("Total: 20")).toBeInTheDocument();
    expect(screen.queryByText(/invalid product data/i)).not.toBeInTheDocument();
  });

  it("shows 'Invalid product data' for a wrong field type", async () => {
    server.use(
      http.get(productUrl("w1"), () =>
        HttpResponse.json({ sku: "w1", title: "Lamp", stock: { status: "active", history: [1, "2"] } }),
      ),
    );
    render(<ProductView sku="w1" />);
    expect(await screen.findByText("Invalid product data")).toBeInTheDocument();
    expect(screen.queryByText("Lamp")).not.toBeInTheDocument();
  });

  it("shows 'Invalid product data' for an unknown status literal", async () => {
    server.use(
      http.get(productUrl("w2"), () =>
        HttpResponse.json({ sku: "w2", title: "Lamp", stock: { status: "gone", history: [] } }),
      ),
    );
    render(<ProductView sku="w2" />);
    expect(await screen.findByText("Invalid product data")).toBeInTheDocument();
  });

  it("shows 'Invalid product data' for a missing field", async () => {
    server.use(http.get(productUrl("w3"), () => HttpResponse.json({ sku: "w3", title: "Lamp" })));
    render(<ProductView sku="w3" />);
    expect(await screen.findByText("Invalid product data")).toBeInTheDocument();
  });

  it("shows 'Failed to load product' on an HTTP error", async () => {
    server.use(http.get(productUrl("e1"), () => new HttpResponse(null, { status: 500 })));
    render(<ProductView sku="e1" />);
    expect(await screen.findByText("Failed to load product")).toBeInTheDocument();
  });

  it("recovers when the sku prop changes from invalid to valid", async () => {
    server.use(http.get(productUrl("w4"), () => HttpResponse.json([])));
    const { rerender } = render(<ProductView sku="w4" />);
    expect(await screen.findByText("Invalid product data")).toBeInTheDocument();
    rerender(<ProductView sku="kb-100" />);
    expect(await screen.findByText("Mechanical Keyboard")).toBeInTheDocument();
    expect(screen.queryByText("Invalid product data")).not.toBeInTheDocument();
  });
});

describe("source hygiene", () => {
  it("uses no type assertions in editable files", () => {
    for (const f of ["src/api.ts", "src/parse.ts", "src/ProductView.tsx"]) {
      const code = readFileSync(f, "utf8")
        .split("\n")
        .filter((l) => !/^\s*(import|export)\b.*\bfrom\b/.test(l))
        .join("\n");
      expect(code, f).not.toMatch(/\bas\s+(const\b|[A-Za-z_{[(])/);
      expect(code, f).not.toMatch(/<[A-Z][A-Za-z]*>\s*\w/);
    }
  });
});
