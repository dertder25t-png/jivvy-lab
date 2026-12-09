import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { DynamicForm } from "./Component";
import { validateAll, validateField } from "./validate";
import type { FieldSpec } from "./types";
import { sample, server } from "./mocks/server";

describe("validateField", () => {
  it("validates each kind with the documented messages", () => {
    expect(validateField(sample[0], "abcdef")).toBe("Nickname must be at most 5 characters");
    expect(validateField(sample[0], "abcde")).toBeNull();
    expect(validateField(sample[1], "green")).toBe("Team must be one of: red, blue");
    expect(validateField(sample[1], "blue")).toBeNull();
    expect(validateField(sample[2], "false")).toBe("Terms must be checked");
    expect(validateField(sample[2], "true")).toBeNull();
    expect(validateField(sample[3], "101")).toBe("Volume must be between 0 and 100");
    expect(validateField(sample[3], "")).toBe("Volume must be between 0 and 100");
    expect(validateField(sample[3], "abc")).toBe("Volume must be between 0 and 100");
    expect(validateField(sample[3], "100")).toBeNull();
  });

  it("an optional checkbox never errors; validateAll keys errors by name", () => {
    expect(validateField({ kind: "checkbox", name: "n", label: "News", required: false }, "false")).toBeNull();
    expect(validateAll(sample, { nick: "abcdef", team: "red", terms: "true", volume: "-1" })).toEqual({
      nick: "Nickname must be at most 5 characters",
      volume: "Volume must be between 0 and 100",
    });
  });
});

describe("DynamicForm", () => {
  it("renders an input per field kind with range attributes", async () => {
    render(<DynamicForm />);
    expect(await screen.findByLabelText("Nickname")).toHaveAttribute("type", "text");
    expect(screen.getByRole("combobox", { name: "Team" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Terms" })).not.toBeChecked();
    const volume = screen.getByRole("spinbutton", { name: "Volume" });
    expect(volume).toHaveAttribute("min", "0");
    expect(volume).toHaveAttribute("max", "100");
    expect(volume).toHaveAttribute("step", "5");
    expect(volume).toHaveValue(0);
  });

  it("shows an error per invalid field and no success message", async () => {
    const user = userEvent.setup();
    render(<DynamicForm />);
    await user.type(await screen.findByLabelText("Nickname"), "abcdefg");
    const volume = screen.getByRole("spinbutton", { name: "Volume" });
    await user.clear(volume);
    await user.type(volume, "150");
    await user.click(screen.getByRole("button", { name: "Save" }));
    const alerts = (await screen.findAllByRole("alert")).map((a) => a.textContent);
    expect(alerts).toEqual([
      "Nickname must be at most 5 characters",
      "Terms must be checked",
      "Volume must be between 0 and 100",
    ]);
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });

  it("saves when everything is valid", async () => {
    const user = userEvent.setup();
    render(<DynamicForm />);
    await user.type(await screen.findByLabelText("Nickname"), "ana");
    await user.selectOptions(screen.getByRole("combobox", { name: "Team" }), "blue");
    await user.click(screen.getByRole("checkbox", { name: "Terms" }));
    const volume = screen.getByRole("spinbutton", { name: "Volume" });
    await user.clear(volume);
    await user.type(volume, "55");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    expect(screen.queryAllByRole("alert")).toHaveLength(0);
  });

  it("a form of only ranges defaults each to its min", async () => {
    const only: FieldSpec[] = [{ kind: "range", name: "r", label: "Level", min: 3, max: 9, step: 2 }];
    server.use(http.get("http://localhost/api/form", () => HttpResponse.json(only)));
    const user = userEvent.setup();
    render(<DynamicForm />);
    expect(await screen.findByRole("spinbutton", { name: "Level" })).toHaveValue(3);
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Saved")).toBeInTheDocument();
  });
});
