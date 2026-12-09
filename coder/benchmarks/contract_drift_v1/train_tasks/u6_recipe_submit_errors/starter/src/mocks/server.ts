import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const RECIPES_URL = "http://localhost/api/recipes";

export const defaultHandlers = [
  http.post(RECIPES_URL, async ({ request }) => {
    const body = (await request.json()) as { title: string };
    return HttpResponse.json({ id: 5, title: body.title }, { status: 201 });
  }),
];

export const server = setupServer(...defaultHandlers);
