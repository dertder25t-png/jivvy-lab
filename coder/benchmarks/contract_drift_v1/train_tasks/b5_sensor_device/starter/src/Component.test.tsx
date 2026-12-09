import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { readFileSync } from "node:fs";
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

describe("response boundaries", () => {
  it.each([
    [{ deviceId: "dev-000001", label: "Boiler probe" }],
    ["nope"],
    [null],
    [[{ deviceId: "dev-000001" }]],
    [[{ deviceId: "dev-000001", label: 5 }]],
    [[{ deviceId: "sensor-1", label: "Bad id" }]],
    [[{ deviceId: "dev-000001", label: "Boiler probe" }, null]],
  ])("rejects the malformed device list %j", async (body) => {
    const calls = mockApi([]);
    server.use(http.get("http://localhost/api/gateways/:gatewayId/devices", () => HttpResponse.json(body)));
    await fill("dev-a1b2c3", "gw-007");
    expect(await screen.findByRole("alert")).toHaveTextContent("Malformed device list");
    expect(calls.posts).toEqual([]);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("rejects a malformed list returned after pairing", async () => {
    const calls = mockApi([]);
    let lists = 0;
    server.use(
      http.get("http://localhost/api/gateways/:gatewayId/devices", () => {
        lists += 1;
        return lists === 1 ? HttpResponse.json([]) : HttpResponse.json([{ label: "no id" }]);
      }),
    );
    await fill("dev-a1b2c3", "gw-007");
    expect(await screen.findByRole("alert")).toHaveTextContent("Malformed device list");
    expect(calls.posts).toHaveLength(1);
  });

  it("accepts extra properties on device entries", async () => {
    mockApi([]);
    const extra: Device = { ...boiler };
    server.use(
      http.get("http://localhost/api/gateways/:gatewayId/devices", () => HttpResponse.json([{ ...extra, firmware: "1.2" }])),
    );
    await fill("dev-a1b2c3", "gw-007");
    expect(await screen.findByText("Paired on gw-007: Boiler probe")).toBeInTheDocument();
  });
});

describe("source hygiene", () => {
  it("uses no type assertions, any or ts-ignore in editable files", () => {
    for (const f of ["src/api.ts", "src/pairing.ts", "src/Component.tsx"]) {
      const code = readFileSync(f, "utf8")
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/(^|[^:])\/\/.*$/gm, "$1")
        .split("\n")
        .filter((l) => !/^\s*(import|export)\b.*\bfrom\b/.test(l))
        .join("\n");
      expect(code, f).not.toMatch(/\bas\s+(const\b|[A-Za-z_{[(])/);
      expect(code, f).not.toMatch(/<[A-Z][A-Za-z]*>\s*\w/);
      expect(code, f).not.toMatch(/\bany\b/);
      expect(code, f).not.toMatch(/@ts-(ignore|expect-error|nocheck)/);
    }
  });
});
