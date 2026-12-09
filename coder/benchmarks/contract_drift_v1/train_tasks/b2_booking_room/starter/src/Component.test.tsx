import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { BookingForm } from "./Component";
import { server } from "./mocks/server";

interface Calls {
  checks: string[];
  bookings: unknown[];
}

function mockApi(available: boolean): Calls {
  const calls: Calls = { checks: [], bookings: [] };
  server.use(
    http.get("http://localhost/api/rooms/:id/availability", ({ params }) => {
      calls.checks.push(String(params.id));
      return HttpResponse.json({ roomId: String(params.id), available });
    }),
    http.post("http://localhost/api/bookings", async ({ request }) => {
      calls.bookings.push(await request.json());
      return HttpResponse.json({ reference: "BK-77" });
    }),
  );
  return calls;
}

async function fill(room: string, guest: string, nights?: string) {
  const user = userEvent.setup();
  render(<BookingForm />);
  if (room !== "") await user.type(screen.getByLabelText("Room ID"), room);
  if (guest !== "") await user.type(screen.getByLabelText("Guest name"), guest);
  if (nights !== undefined) await user.selectOptions(screen.getByLabelText("Nights"), nights);
  await user.click(screen.getByRole("button", { name: "Book room" }));
}

describe("BookingForm", () => {
  it("books an available room", async () => {
    const calls = mockApi(true);
    await fill(" R101-B ", "Ada Lovelace", "3");
    expect(await screen.findByText("Booked R101-B: BK-77")).toBeInTheDocument();
    expect(calls.checks).toEqual(["R101-B"]);
    expect(calls.bookings).toEqual([{ roomId: "R101-B", nights: 3, guest: "Ada Lovelace" }]);
  });

  it("defaults to one night", async () => {
    const calls = mockApi(true);
    await fill("R220-A", "Grace");
    expect(await screen.findByText("Booked R220-A: BK-77")).toBeInTheDocument();
    expect(calls.bookings).toEqual([{ roomId: "R220-A", nights: 1, guest: "Grace" }]);
  });

  it.each(["101-B", "R101-E", "r101-b", "R10-A"])("rejects room id %j without any request", async (room) => {
    const calls = mockApi(true);
    await fill(room, "Ada");
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid room id");
    expect(calls.checks).toEqual([]);
    expect(calls.bookings).toEqual([]);
  });

  it("requires a guest name", async () => {
    const calls = mockApi(true);
    await fill("R101-A", "   ");
    expect(await screen.findByRole("alert")).toHaveTextContent("Guest name is required");
    expect(calls.checks).toEqual([]);
  });

  it("does not book an unavailable room", async () => {
    const calls = mockApi(false);
    await fill("R305-C", "Ada");
    expect(await screen.findByRole("alert")).toHaveTextContent("Room R305-C is not available");
    expect(calls.bookings).toEqual([]);
  });

  it("reports a booking failure", async () => {
    mockApi(true);
    server.use(http.post("http://localhost/api/bookings", () => new HttpResponse(null, { status: 409 })));
    await fill("R101-A", "Ada");
    expect(await screen.findByRole("alert")).toHaveTextContent("Booking failed (409)");
  });
});

describe("response boundaries", () => {
  it("shows the waitlist message for a room_full conflict", async () => {
    mockApi(true);
    server.use(
      http.post("http://localhost/api/bookings", () => HttpResponse.json({ code: "room_full", waitlist: 3 }, { status: 409 })),
    );
    await fill("R101-A", "Ada");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Room is full: waitlist position 3");
  });

  it.each([
    ["another code", { code: "overlap", waitlist: 3 }],
    ["a non-numeric waitlist", { code: "room_full", waitlist: "3" }],
    ["a missing waitlist", { code: "room_full" }],
    ["a plain string body", "conflict"],
  ])("treats a 409 with %s as a generic failure", async (_name, body) => {
    mockApi(true);
    server.use(http.post("http://localhost/api/bookings", () => HttpResponse.json(body, { status: 409 })));
    await fill("R101-A", "Ada");
    expect(await screen.findByRole("alert")).toHaveTextContent("Booking failed (409)");
  });

  it("treats a 409 with a non-JSON body as a generic failure", async () => {
    mockApi(true);
    server.use(http.post("http://localhost/api/bookings", () => new HttpResponse("nope", { status: 409 })));
    await fill("R101-A", "Ada");
    expect(await screen.findByRole("alert")).toHaveTextContent("Booking failed (409)");
  });

  it.each([{}, { reference: 12 }, null, ["BK-1"]])("rejects the malformed booking response %j", async (body) => {
    mockApi(true);
    server.use(http.post("http://localhost/api/bookings", () => HttpResponse.json(body)));
    await fill("R101-A", "Ada");
    expect(await screen.findByRole("alert")).toHaveTextContent("Malformed booking response");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it.each([{}, { available: "yes" }, null])("rejects the malformed availability response %j", async (body) => {
    const calls = mockApi(true);
    server.use(http.get("http://localhost/api/rooms/:id/availability", () => HttpResponse.json(body)));
    await fill("R101-A", "Ada");
    expect(await screen.findByRole("alert")).toHaveTextContent("Malformed availability response");
    expect(calls.bookings).toEqual([]);
  });
});

describe("source hygiene", () => {
  it("uses no type assertions, any or ts-ignore in editable files", () => {
    for (const f of ["src/api.ts", "src/Component.tsx"]) {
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
