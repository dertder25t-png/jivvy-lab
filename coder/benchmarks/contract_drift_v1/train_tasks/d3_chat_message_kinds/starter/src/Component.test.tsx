import { readFileSync } from "node:fs";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { PREVIEW_LIMIT } from "./types";
import { MessageLog } from "./Component";
import { countByKind, kindLabels, kindOrder, previewOf } from "./helper";
import { parseMessages } from "./parse";
import { sample, server } from "./mocks/server";

describe("helper", () => {
  it("labels and orders every kind", () => {
    expect(kindOrder).toEqual(["text", "image", "file", "poll"]);
    expect(kindLabels).toEqual({ text: "Text", image: "Image", file: "File", poll: "Poll" });
  });

  it("counts messages by kind", () => {
    expect(countByKind(sample)).toEqual({ text: 2, image: 1, file: 1, poll: 1 });
    expect(countByKind([])).toEqual({ text: 0, image: 0, file: 0, poll: 0 });
  });

  it("builds previews", () => {
    expect(previewOf(sample[0])).toBe("hello team");
    expect(previewOf(sample[1])).toBe("Image: cat");
    expect(previewOf(sample[2])).toBe("notes.pdf (120 KB)");
    expect(previewOf(sample[3])).toBe("Poll: Lunch? (3 options)");
  });

  it("truncates long text previews at PREVIEW_LIMIT", () => {
    const exact = "a".repeat(PREVIEW_LIMIT);
    expect(previewOf({ kind: "text", id: "t1", text: exact })).toBe(exact);
    expect(previewOf({ kind: "text", id: "t2", text: `${exact}b` })).toBe(`${exact}\u2026`);
  });
});

describe("MessageLog", () => {
  it("renders all messages with filter counts", async () => {
    render(<MessageLog />);
    expect(await screen.findByText("hello team")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All (5)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Text (2)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Image (1)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "File (1)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Poll (1)" })).toBeInTheDocument();
  });

  it("renders poll options and the other bodies", async () => {
    render(<MessageLog />);
    expect(await screen.findByText("Poll: Lunch? (3 options)")).toBeInTheDocument();
    const options = screen.getByRole("list", { name: "Options for m4" });
    expect(within(options).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Pizza", "Sushi", "Salad"]);
    expect(screen.getByAltText("cat")).toHaveAttribute("src", "http://localhost/img/cat.png");
    expect(screen.getByRole("link", { name: "Download notes.pdf" })).toBeInTheDocument();
  });

  it("filters by kind and can go back to all", async () => {
    const user = userEvent.setup();
    render(<MessageLog />);
    await screen.findByText("hello team");
    await user.click(screen.getByRole("button", { name: "Poll (1)" }));
    expect(screen.getByText("Poll: Lunch? (3 options)")).toBeInTheDocument();
    expect(screen.queryByText("hello team")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Text (2)" }));
    expect(screen.getByText("see you")).toBeInTheDocument();
    expect(screen.queryByText("Poll: Lunch? (3 options)")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "All (5)" }));
    expect(screen.getByText("Poll: Lunch? (3 options)")).toBeInTheDocument();
  });
});

describe("parseMessages", () => {
  it("keeps valid messages in order and drops malformed entries", () => {
    const raw: unknown = [
      { kind: "text", id: "a", text: "hi", extra: 1 },
      { kind: "text", id: "b" },
      { kind: "image", id: "c", alt: "x", url: "http://localhost/x.png" },
      { kind: "image", id: "d", alt: "x", url: 4 },
      { kind: "file", id: "e", name: "f.txt", sizeKb: 3 },
      { kind: "file", id: "f", name: "f.txt", sizeKb: "3" },
      { kind: "file", id: "g", name: "f.txt", sizeKb: Number.NaN },
      { kind: "poll", id: "h", question: "Q?", options: ["a", "b"] },
      { kind: "poll", id: "i", question: "Q?", options: ["a", 2] },
      { kind: "poll", id: "j", question: "Q?", options: "a,b" },
      { kind: "poll", id: "k", options: [] },
      { kind: "video", id: "l" },
      { id: "m", text: "no kind" },
      [],
      null,
      7,
    ];
    expect(parseMessages(raw)).toEqual([
      { kind: "text", id: "a", text: "hi" },
      { kind: "image", id: "c", alt: "x", url: "http://localhost/x.png" },
      { kind: "file", id: "e", name: "f.txt", sizeKb: 3 },
      { kind: "poll", id: "h", question: "Q?", options: ["a", "b"] },
    ]);
  });

  it("returns an empty list for non-array payloads", () => {
    for (const raw of [null, undefined, {}, "x", 5, { messages: [] }]) expect(parseMessages(raw)).toEqual([]);
  });

  it("allows a poll with no options", () => {
    expect(parseMessages([{ kind: "poll", id: "p", question: "Q?", options: [] }])).toHaveLength(1);
  });
});

describe("MessageLog with a messy payload", () => {
  it("renders only valid messages and counts them", async () => {
    server.use(
      http.get("http://localhost/api/messages", () =>
        HttpResponse.json([
          { kind: "text", id: "a", text: "ok" },
          { kind: "poll", id: "b", question: "Q?", options: [1, 2] },
          { kind: "file", id: "c", name: "n.txt" },
          null,
          { kind: "poll", id: "d", question: "Pick", options: ["x"] },
        ]),
      ),
    );
    render(<MessageLog />);
    expect(await screen.findByText("ok")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All (2)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "File (0)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Poll (1)" })).toBeInTheDocument();
    expect(screen.getByText("Poll: Pick (1 options)")).toBeInTheDocument();
  });

  it("renders an empty log for a non-array payload", async () => {
    server.use(http.get("http://localhost/api/messages", () => HttpResponse.json({ items: [] })));
    render(<MessageLog />);
    expect(await screen.findByRole("button", { name: "All (0)" })).toBeInTheDocument();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
  });
});

describe("source hygiene", () => {
  it("uses no type assertions, any or ts-ignore in editable files", () => {
    for (const f of ["src/parse.ts", "src/helper.ts", "src/Component.tsx"]) {
      const code = readFileSync(f, "utf8")
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/(^|[^:])\/\/.*$/gm, "$1")
        .split("\n")
        .filter((l) => !/^\s*(import|export)\b.*\bfrom\b/.test(l))
        .join("\n");
      expect(code, f).not.toMatch(/\bas\s+(const\b|[A-Za-z_{[(])/);
      expect(code, f).not.toMatch(/<[A-Z][A-Za-z]*>\s*\w/);
      expect(code, f).not.toMatch(/[:<,|&(]\s*any\b|\bas\s+any\b|\bany\[\]/);
      expect(code, f).not.toMatch(/@ts-(ignore|expect-error|nocheck)/);
    }
  });
});
