import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { PairingForm } from "./Component";
import { server } from "./mocks/server";

interface Device {
  deviceId: string;
  label: string;
}

interface Calls {
  lists: string[];
  posts: { url: string; body: unknown }[];
}

function mockApi(initial: Device[]): Calls {
  const calls: Calls = { lists: [], posts: [] };
  const paired = [...initial];
  server.use(
    http.get("http://localhost/api/gateways/:gatewayId/devices", ({ params }) => {
      calls.lists.push(String(params.gatewayId));
      return HttpResponse.json(paired);
    }),
    http.post("http://localhost/api/gateways/:gatewayId/devices", async ({ request, params }) => {
      const body: unknown = await request.json();
      calls.posts.push({ url: String(params.gatewayId), body });
      paired.push({ deviceId: "dev-a1b2c3", label: "New sensor" });
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return calls;
}

const boiler: Device = { deviceId: "dev-000001", label: "Boiler probe" };

async function fill(device: string, gateway: string) {
  const user = userEvent.setup();
  render(<PairingForm />);
  if (device !== "") await user.type(screen.getByLabelText("Device ID"), device);
  if (gateway !== "") await user.type(screen.getByLabelText("Gateway ID"), gateway);
  await user.click(screen.getByRole("button", { name: "Pair sensor" }));
}

describe("PairingForm", () => {
  it("pairs a device and lists the gateway's devices", async () => {
    const calls = mockApi([boiler]);
    await fill(" dev-a1b2c3 ", "gw-007");
    expect(await screen.findByText("Paired on gw-007: Boiler probe, New sensor")).toBeInTheDocument();
    expect(calls.posts).toEqual([{ url: "gw-007", body: { gatewayId: "gw-007", deviceId: "dev-a1b2c3" } }]);
    expect(calls.lists).toEqual(["gw-007", "gw-007"]);
  });

  it("rejects an invalid device id without any request", async () => {
    const calls = mockApi([]);
    await fill("gw-007", "gw-007");
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid device id");
    expect(calls.lists).toEqual([]);
    expect(calls.posts).toEqual([]);
  });

  it("rejects an invalid gateway id without any request", async () => {
    const calls = mockApi([]);
    await fill("dev-a1b2c3", "dev-a1b2c3");
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid gateway id");
    expect(calls.lists).toEqual([]);
    expect(calls.posts).toEqual([]);
  });

  it("does not pair a device twice", async () => {
    const calls = mockApi([boiler]);
    await fill("dev-000001", "gw-007");
    expect(await screen.findByRole("alert")).toHaveTextContent("Device dev-000001 is already paired");
    expect(calls.posts).toEqual([]);
  });

  it("reports a pairing failure", async () => {
    mockApi([]);
    server.use(http.post("http://localhost/api/gateways/:gatewayId/devices", () => new HttpResponse(null, { status: 503 })));
    await fill("dev-a1b2c3", "gw-007");
    expect(await screen.findByRole("alert")).toHaveTextContent("Pairing failed (503)");
  });

  it("reports a listing failure", async () => {
    mockApi([]);
    server.use(http.get("http://localhost/api/gateways/:gatewayId/devices", () => new HttpResponse(null, { status: 404 })));
    await fill("dev-a1b2c3", "gw-007");
    expect(await screen.findByRole("alert")).toHaveTextContent("Listing failed (404)");
  });
});
