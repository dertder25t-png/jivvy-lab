import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { NoteEditor } from "./NoteEditor";
import { resetSaved, saved } from "./mocks/server";

/** Let real time pass (inside act) so debounce timers and responses can fire. */
const settle = (ms: number) =>
  act(async () => {
    await new Promise<void>((r) => setTimeout(r, ms));
  });

beforeEach(() => resetSaved());

describe("NoteEditor autosave", () => {
  it("saves once with the latest text after typing stops", async () => {
    const user = userEvent.setup();
    render(<NoteEditor noteId="n1" delayMs={40} />);
    await user.type(screen.getByLabelText("Note"), "abc");
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    await settle(100);
    expect(saved).toEqual([{ id: "n1", text: "Draft: abc" }]);
  });

  it("does not save the initial text", async () => {
    render(<NoteEditor noteId="n1" delayMs={40} />);
    await settle(120);
    expect(saved).toEqual([]);
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });

  it("does not save after the editor is unmounted", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<NoteEditor noteId="n1" delayMs={60} />);
    await user.type(screen.getByLabelText("Note"), "x");
    unmount();
    await settle(150);
    expect(saved).toEqual([]);
  });

  it("Save now saves the latest text immediately and cancels the pending timer", async () => {
    const user = userEvent.setup();
    render(<NoteEditor noteId="n1" delayMs={80} />);
    await user.type(screen.getByLabelText("Note"), "hello");
    await user.click(screen.getByRole("button", { name: "Save now" }));
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    expect(saved).toEqual([{ id: "n1", text: "Draft: hello" }]);
    await settle(200);
    expect(saved).toHaveLength(1);
  });

  it("Save now does nothing when there is nothing new to save", async () => {
    const user = userEvent.setup();
    render(<NoteEditor noteId="n1" delayMs={40} />);
    await user.click(screen.getByRole("button", { name: "Save now" }));
    await settle(100);
    expect(saved).toEqual([]);
  });

  it("saves again for later edits", async () => {
    const user = userEvent.setup();
    render(<NoteEditor noteId="n1" delayMs={40} />);
    await user.type(screen.getByLabelText("Note"), "a");
    await waitFor(() => expect(saved).toHaveLength(1));
    await screen.findByText("Saved");
    await user.type(screen.getByLabelText("Note"), "b");
    await waitFor(() => expect(saved).toHaveLength(2));
    expect(saved[1]).toEqual({ id: "n1", text: "Draft: ab" });
    await screen.findByText("Saved");
  });

  it("drops a pending save when the note id changes", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<NoteEditor noteId="n1" delayMs={60} />);
    await user.type(screen.getByLabelText("Note"), "x");
    rerender(<NoteEditor noteId="n2" delayMs={60} />);
    await settle(150);
    expect(saved).toEqual([]);
  });

  it("explains a 409 conflict", async () => {
    const user = userEvent.setup();
    render(<NoteEditor noteId="locked" delayMs={40} />);
    await user.type(screen.getByLabelText("Note"), "x");
    expect(await screen.findByRole("alert")).toHaveTextContent("Conflict: reload the note");
  });

  it("reports other failures with the status", async () => {
    const user = userEvent.setup();
    render(<NoteEditor noteId="broken" delayMs={40} />);
    await user.type(screen.getByLabelText("Note"), "x");
    expect(await screen.findByRole("alert")).toHaveTextContent("Save failed (500)");
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });
});
