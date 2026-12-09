import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { EnrollForm } from "./Component";
import { server } from "./mocks/server";

interface Calls {
  lookups: string[];
  enrollments: unknown[];
}

function mockApi(seatsLeft: number): Calls {
  const calls: Calls = { lookups: [], enrollments: [] };
  server.use(
    http.get("http://localhost/api/courses/:code", ({ params }) => {
      calls.lookups.push(String(params.code));
      return HttpResponse.json({ code: String(params.code), title: "Intro to Logic", seatsLeft });
    }),
    http.post("http://localhost/api/enrollments", async ({ request }) => {
      calls.enrollments.push(await request.json());
      return HttpResponse.json({ enrollmentId: "enr_31" });
    }),
  );
  return calls;
}

async function fill(student: string, course: string) {
  const user = userEvent.setup();
  render(<EnrollForm />);
  if (student !== "") await user.type(screen.getByLabelText("Student ID"), student);
  if (course !== "") await user.type(screen.getByLabelText("Course code"), course);
  await user.click(screen.getByRole("button", { name: "Enroll" }));
}

describe("EnrollForm", () => {
  it("enrolls a student using normalised values", async () => {
    const calls = mockApi(3);
    await fill(" S1234567 ", "ph-201");
    expect(await screen.findByText("Enrolled in Intro to Logic: enr_31")).toBeInTheDocument();
    expect(calls.lookups).toEqual(["PH-201"]);
    expect(calls.enrollments).toEqual([{ studentId: "S1234567", courseCode: "PH-201" }]);
  });

  it("shows the validator message for a bad student id and sends nothing", async () => {
    const calls = mockApi(3);
    await fill("1234567", "PH-201");
    expect(await screen.findByRole("alert")).toHaveTextContent("Student id must look like S1234567");
    expect(calls.lookups).toEqual([]);
    expect(calls.enrollments).toEqual([]);
  });

  it("shows the validator message for a bad course code and sends nothing", async () => {
    const calls = mockApi(3);
    await fill("S1234567", "PHIL201");
    expect(await screen.findByRole("alert")).toHaveTextContent("Course code must look like CS-101");
    expect(calls.lookups).toEqual([]);
    expect(calls.enrollments).toEqual([]);
  });

  it("does not enroll in a full course", async () => {
    const calls = mockApi(0);
    await fill("S1234567", "PH-201");
    expect(await screen.findByRole("alert")).toHaveTextContent("Course PH-201 is full");
    expect(calls.enrollments).toEqual([]);
  });

  it("shows a missing course", async () => {
    mockApi(3);
    server.use(http.get("http://localhost/api/courses/:code", () => new HttpResponse(null, { status: 404 })));
    await fill("S1234567", "PH-999");
    expect(await screen.findByRole("alert")).toHaveTextContent("Course PH-999 not found");
  });

  it("shows a failed lookup", async () => {
    mockApi(3);
    server.use(http.get("http://localhost/api/courses/:code", () => new HttpResponse(null, { status: 500 })));
    await fill("S1234567", "PH-201");
    expect(await screen.findByRole("alert")).toHaveTextContent("Lookup failed (500)");
  });

  it("shows a failed enrollment", async () => {
    mockApi(3);
    server.use(http.post("http://localhost/api/enrollments", () => new HttpResponse(null, { status: 409 })));
    await fill("S1234567", "PH-201");
    expect(await screen.findByRole("alert")).toHaveTextContent("Enrollment failed (409)");
  });
});
