import { render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { InvoicePanel } from "./InvoicePanel";
import { INVOICE_URL, server } from "./mocks/server";

describe("InvoicePanel", () => {
  it("renders the invoice", async () => {
    render(<InvoicePanel />);
    expect(await screen.findByText("Globex: 250")).toBeInTheDocument();
  });

  it("shows status and message for a 404", async () => {
    server.use(http.get(INVOICE_URL, () => new HttpResponse(null, { status: 404 }), { once: true }));
    render(<InvoicePanel />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invoice problem (404): Invoice not found");
  });

  it("shows status and message for a 503", async () => {
    server.use(http.get(INVOICE_URL, () => new HttpResponse(null, { status: 503 }), { once: true }));
    render(<InvoicePanel />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invoice problem (503): Invoice service failed");
  });

  it("treats a network failure as an unexpected failure", async () => {
    server.use(http.get(INVOICE_URL, () => HttpResponse.error(), { once: true }));
    render(<InvoicePanel />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Unexpected failure");
  });
});
