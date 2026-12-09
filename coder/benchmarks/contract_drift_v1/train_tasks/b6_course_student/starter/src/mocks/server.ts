import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const defaultHandlers = [
  http.get("http://localhost/api/courses/:code", ({ params }) =>
    HttpResponse.json({ code: String(params.code), title: "Default course", seatsLeft: 1 }),
  ),
  http.post("http://localhost/api/enrollments", () => HttpResponse.json({ enrollmentId: "enr_default" })),
];

export const server = setupServer(...defaultHandlers);
