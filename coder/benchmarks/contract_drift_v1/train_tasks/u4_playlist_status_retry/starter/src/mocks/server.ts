import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const PLAYLIST_URL = "http://localhost/api/playlist";

export const defaultHandlers = [
  http.get(PLAYLIST_URL, () =>
    HttpResponse.json({
      name: "Morning Mix",
      tracks: [
        { id: 1, title: "Sunrise" },
        { id: 2, title: "Coffee Break" },
      ],
    }),
  ),
];

export const server = setupServer(...defaultHandlers);
