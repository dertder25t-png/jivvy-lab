import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { MessageLog } from "./Component";
import { countByKind, kindLabels, kindOrder, previewOf } from "./helper";
import { sample } from "./mocks/server";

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
