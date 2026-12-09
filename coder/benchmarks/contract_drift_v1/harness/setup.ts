// Shared test setup (copied into every verification workspace; models cannot edit it).
import { afterAll, afterEach, beforeAll, expect } from "vitest";
import { cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { server } from "./src/mocks/server";

// React act() warnings arrive via console.error: turn them into hard test failures.
const actWarnings: string[] = [];
const origError = console.error;
console.error = (...args: unknown[]) => {
  const msg = args.map(String).join(" ");
  if (/not wrapped in act\(|current testing environment is not configured to support act/.test(msg)) actWarnings.push(msg);
  origError(...args);
};

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  cleanup();
  server.resetHandlers();
  const w = actWarnings.splice(0);
  expect(w, "React act() warnings: " + w.join("\n")).toEqual([]);
});
afterAll(() => server.close());
