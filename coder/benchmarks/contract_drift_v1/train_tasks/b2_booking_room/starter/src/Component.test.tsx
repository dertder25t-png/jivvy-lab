import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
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
