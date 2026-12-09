import { render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { ShipmentCard } from "./ShipmentCard";
import { SHIPMENT_URL, server } from "./mocks/server";

const body = (json: unknown) => http.get(SHIPMENT_URL, () => HttpResponse.json(json as never), { once: true });

describe("ShipmentCard", () => {
  it("renders a valid shipment", async () => {
    render(<ShipmentCard />);
    expect(await screen.findByText("Acme Freight")).toBeInTheDocument();
    expect(screen.getByText(/status: in_transit/i)).toBeInTheDocument();
  });

  it("rejects a shipment with a wrong field type", async () => {
    server.use(body({ id: "7", carrier: "Acme Freight", status: "pending" }));
    render(<ShipmentCard />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid shipment data");
  });

  it("rejects an unknown status value", async () => {
    server.use(body({ id: 7, carrier: "Acme Freight", status: "lost" }));
    render(<ShipmentCard />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid shipment data");
  });

  it("rejects null and non-object bodies", async () => {
    server.use(body(null));
    render(<ShipmentCard />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid shipment data");
  });

  it("rejects a missing field", async () => {
    server.use(body({ id: 7, status: "delivered" }));
    render(<ShipmentCard />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid shipment data");
  });

  it("accepts extra fields and keeps HTTP errors separate", async () => {
    server.use(body({ id: 8, carrier: "Zip", status: "delivered", note: "left at door" }));
    const { unmount } = render(<ShipmentCard />);
    expect(await screen.findByText("Zip")).toBeInTheDocument();
    unmount();
    server.use(http.get(SHIPMENT_URL, () => new HttpResponse(null, { status: 500 }), { once: true }));
    render(<ShipmentCard />);
    expect(await screen.findByRole("alert")).toHaveTextContent("HTTP 500");
  });
});
