import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { CouponForm } from "./Component";
import { server } from "./mocks/server";

interface Calls {
  creates: unknown[];
  loads: string[];
}

function mockApi(): Calls {
  const calls: Calls = { creates: [], loads: [] };
  server.use(
    http.post("http://localhost/api/coupons", async ({ request }) => {
      calls.creates.push(await request.json());
      return new HttpResponse(null, { status: 201 });
    }),
    http.get("http://localhost/api/coupons/:code", ({ params }) => {
      calls.loads.push(String(params.code));
      return HttpResponse.json({ code: String(params.code), usesLeft: 5, expiresInMinutes: 90 });
    }),
  );
  return calls;
}

async function fill(code: string, uses: string, minutes: string) {
  const user = userEvent.setup();
  render(<CouponForm />);
  if (code !== "") await user.type(screen.getByLabelText("Code"), code);
  if (uses !== "") await user.type(screen.getByLabelText("Max uses"), uses);
  if (minutes !== "") await user.type(screen.getByLabelText("Valid minutes"), minutes);
  await user.click(screen.getByRole("button", { name: "Create coupon" }));
}

describe("CouponForm", () => {
  it("creates a coupon from validated numbers and shows its status", async () => {
    const calls = mockApi();
    await fill(" SAVE10 ", " 5 ", "90");
    expect(await screen.findByText("Coupon SAVE10: 5 uses left, expires in 90 min")).toBeInTheDocument();
    expect(calls.creates).toEqual([{ code: "SAVE10", maxUses: 5, validMinutes: 90 }]);
    expect(calls.loads).toEqual(["SAVE10"]);
  });

  it.each(["save10", "SAVE1", "AB10", "SAVE10X", ""])("rejects code %j without any request", async (code) => {
    const calls = mockApi();
    await fill(code, "5", "90");
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid coupon code");
    expect(calls.creates).toEqual([]);
  });

  it.each(["0", "-3", "2.5", "1e3", "abc", "007", ""])("rejects max uses %j without any request", async (uses) => {
    const calls = mockApi();
    await fill("SAVE10", uses, "90");
    expect(await screen.findByRole("alert")).toHaveTextContent("Max uses must be a positive whole number");
    expect(calls.creates).toEqual([]);
  });

  it.each(["0", "1.5", "ten", ""])("rejects valid minutes %j without any request", async (minutes) => {
    const calls = mockApi();
    await fill("SAVE10", "5", minutes);
    expect(await screen.findByRole("alert")).toHaveTextContent("Valid minutes must be a positive whole number");
    expect(calls.creates).toEqual([]);
  });

  it("reports a failed create and skips the status load", async () => {
    const calls = mockApi();
    server.use(http.post("http://localhost/api/coupons", () => new HttpResponse(null, { status: 409 })));
    await fill("SAVE10", "5", "90");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not create coupon (409)");
    expect(calls.loads).toEqual([]);
  });

  it("reports a failed status load", async () => {
    mockApi();
    server.use(http.get("http://localhost/api/coupons/:code", () => new HttpResponse(null, { status: 404 })));
    await fill("SAVE10", "5", "90");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load coupon (404)");
  });
});
