import { readFileSync } from "node:fs";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { EnrollForm } from "./Component";
import { parseCourseInfo, parseReceipt, parseWaitlistPosition } from "./parse";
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

  it("shows the waitlist position when the course filled up (409 with a position)", async () => {
    mockApi(3);
    server.use(http.post("http://localhost/api/enrollments", () => HttpResponse.json({ position: 3 }, { status: 409 })));
    await fill("S1234567", "PH-201");
    expect(await screen.findByRole("alert")).toHaveTextContent("You are number 3 on the waitlist");
  });

  it("treats a 409 without a valid position as a plain failed enrollment", async () => {
    mockApi(3);
    server.use(http.post("http://localhost/api/enrollments", () => HttpResponse.json({ position: "3" }, { status: 409 })));
    await fill("S1234567", "PH-201");
    expect(await screen.findByRole("alert")).toHaveTextContent("Enrollment failed (409)");
  });

  it("shows a generic message when the request itself throws", async () => {
    mockApi(3);
    server.use(http.post("http://localhost/api/enrollments", () => HttpResponse.error()));
    await fill("S1234567", "PH-201");
    expect(await screen.findByRole("alert")).toHaveTextContent(/^Something went wrong$/);
  });

  it("shows a generic message when the lookup request throws", async () => {
    mockApi(3);
    server.use(http.get("http://localhost/api/courses/:code", () => HttpResponse.error()));
    await fill("S1234567", "PH-201");
    expect(await screen.findByRole("alert")).toHaveTextContent(/^Something went wrong$/);
  });

  it("rejects a malformed course body", async () => {
    mockApi(3);
    server.use(
      http.get("http://localhost/api/courses/:code", () => HttpResponse.json({ code: "PH-201", title: 5, seatsLeft: 2 })),
    );
    await fill("S1234567", "PH-201");
    expect(await screen.findByRole("alert")).toHaveTextContent(/^Invalid course data$/);
  });

  it("rejects a malformed enrollment receipt", async () => {
    mockApi(3);
    server.use(http.post("http://localhost/api/enrollments", () => HttpResponse.json({ enrollmentId: 12 })));
    await fill("S1234567", "PH-201");
    expect(await screen.findByRole("alert")).toHaveTextContent(/^Invalid enrollment data$/);
  });
});

describe("parsers", () => {
  const info = { code: "PH-201", title: "Intro to Logic", seatsLeft: 0 };

  it("parseCourseInfo accepts a valid body and normalises the code", () => {
    expect(parseCourseInfo(info)).toEqual(info);
    expect(parseCourseInfo({ ...info, code: " ph-201 ", extra: true })).toEqual(info);
  });

  it("parseCourseInfo rejects malformed bodies", () => {
    const bad: unknown[] = [
      null,
      "x",
      [],
      [info],
      {},
      { ...info, code: "PHIL201" },
      { ...info, code: 7 },
      { ...info, title: undefined },
      { ...info, seatsLeft: -1 },
      { ...info, seatsLeft: 1.5 },
      { ...info, seatsLeft: "2" },
      { ...info, seatsLeft: Number.POSITIVE_INFINITY },
    ];
    for (const b of bad) expect(parseCourseInfo(b), JSON.stringify(b)).toBeNull();
  });

  it("parseReceipt needs a non-empty string enrollmentId", () => {
    expect(parseReceipt({ enrollmentId: "enr_1", more: 1 })).toEqual({ enrollmentId: "enr_1" });
    for (const b of [null, [], {}, { enrollmentId: "" }, { enrollmentId: 4 }, "enr_1"]) {
      expect(parseReceipt(b), JSON.stringify(b)).toBeNull();
    }
  });

  it("parseWaitlistPosition needs an integer position of at least 1", () => {
    expect(parseWaitlistPosition({ position: 4 })).toBe(4);
    for (const b of [null, [], {}, { position: 0 }, { position: 2.5 }, { position: "2" }, 3]) {
      expect(parseWaitlistPosition(b), JSON.stringify(b)).toBeNull();
    }
  });
});

describe("source hygiene", () => {
  it("uses no type assertions, any or ts-ignore in editable files", () => {
    for (const f of ["src/api.ts", "src/parse.ts", "src/Component.tsx"]) {
      const code = readFileSync(f, "utf8")
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/(^|\s)\/\/.*$/gm, "$1")
        .split("\n")
        .filter((l) => !/^\s*(import|export)\b.*\bfrom\b/.test(l))
        .join("\n");
      expect(code, f).not.toMatch(/\bas\s+(const\b|[A-Za-z_{[(])/);
      expect(code, f).not.toMatch(/<[A-Z][A-Za-z]*>\s*\w/);
      expect(code, f).not.toMatch(/\bany\b/);
      expect(code, f).not.toMatch(/@ts-/);
    }
  });
});
