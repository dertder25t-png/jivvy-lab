import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { OrderPanel } from "./Component";
import { canCancel, describeOrder } from "./helpers";
import { orderReducer } from "./reducer";
import { INITIAL_ORDER } from "./types";
import type { OrderState } from "./types";

const status = () => screen.getByRole("status");

describe("pure logic", () => {
  it("describes every nested payment variant", () => {
    expect(describeOrder({ status: "paid", payment: { method: "voucher", code: "X1" } })).toBe("Paid with voucher X1");
    expect(describeOrder({ status: "paid", payment: { method: "card", last4: "1111" } })).toBe("Paid by card ending 1111");
    expect(describeOrder({ status: "refunded", amount: 3, reason: "late" })).toBe("Refunded $3.00: late");
  });

  it("reduces refund only from paid or shipped", () => {
    const paid: OrderState = { status: "paid", payment: { method: "voucher", code: "V" } };
    const shipped: OrderState = { status: "shipped", carrier: "DHL", tracking: "T" };
    const refund = { type: "refund", amount: 2, reason: "r" } as const;
    expect(orderReducer(paid, refund)).toEqual({ status: "refunded", amount: 2, reason: "r" });
    expect(orderReducer(shipped, refund)).toEqual({ status: "refunded", amount: 2, reason: "r" });
    expect(orderReducer(INITIAL_ORDER, refund)).toBe(INITIAL_ORDER);
    const refunded: OrderState = { status: "refunded", amount: 1, reason: "x" };
    expect(orderReducer(refunded, refund)).toBe(refunded);
  });

  it("canCancel is false for voucher payments and terminal states", () => {
    expect(canCancel({ status: "paid", payment: { method: "voucher", code: "V" } })).toBe(false);
    expect(canCancel({ status: "paid", payment: { method: "bank", iban: "I" } })).toBe(true);
    expect(canCancel({ status: "refunded", amount: 1, reason: "x" })).toBe(false);
  });
});

describe("OrderPanel", () => {
  it("starts pending and cancellable", () => {
    render(<OrderPanel />);
    expect(screen.getByRole("heading")).toHaveTextContent("Order pending");
    expect(status()).toHaveTextContent("Awaiting payment");
    expect(screen.getByRole("button", { name: "Cancel order" })).toBeEnabled();
  });

  it("shows card and bank payments", async () => {
    const user = userEvent.setup();
    render(<OrderPanel />);
    await user.click(screen.getByRole("button", { name: "Pay by card" }));
    expect(await screen.findByText("Paid by card ending 4242")).toBeInTheDocument();
    expect(screen.getByLabelText("payment method")).toHaveTextContent("CARD");
    await user.click(screen.getByRole("button", { name: "Cancel order" }));
    await user.click(screen.getByRole("button", { name: "Pay by bank" }));
    expect(await screen.findByText("Paid by bank transfer from DE89370400440532013000")).toBeInTheDocument();
    expect(screen.getByLabelText("payment method")).toHaveTextContent("BANK");
  });

  it("handles the new voucher variant and blocks cancelling it", async () => {
    const user = userEvent.setup();
    render(<OrderPanel />);
    await user.click(screen.getByRole("button", { name: "Pay with voucher" }));
    expect(await screen.findByText("Paid with voucher SAVE20")).toBeInTheDocument();
    expect(screen.getByLabelText("payment method")).toHaveTextContent("VOUCHER");
    expect(screen.getByRole("heading")).toHaveTextContent("Order paid");
    expect(screen.getByRole("button", { name: "Cancel order" })).toBeDisabled();
  });

  it("ships a paid order and ignores shipping while pending", async () => {
    const user = userEvent.setup();
    render(<OrderPanel />);
    await user.click(screen.getByRole("button", { name: "Ship order" }));
    expect(status()).toHaveTextContent("Awaiting payment");
    await user.click(screen.getByRole("button", { name: "Pay by card" }));
    await user.click(screen.getByRole("button", { name: "Ship order" }));
    expect(await screen.findByText("Shipped via UPS (tracking 1Z999)")).toBeInTheDocument();
    expect(screen.getByRole("heading")).toHaveTextContent("Order shipped");
    expect(screen.getByRole("button", { name: "Cancel order" })).toBeDisabled();
  });

  it("refunds a paid voucher order (new outer variant)", async () => {
    const user = userEvent.setup();
    render(<OrderPanel />);
    await user.click(screen.getByRole("button", { name: "Refund" }));
    expect(status()).toHaveTextContent("Awaiting payment");
    await user.click(screen.getByRole("button", { name: "Pay with voucher" }));
    await user.click(screen.getByRole("button", { name: "Refund" }));
    expect(await screen.findByText("Refunded $12.50: damaged")).toBeInTheDocument();
    expect(screen.getByRole("heading")).toHaveTextContent("Order refunded");
    expect(screen.queryByLabelText("payment method")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel order" })).toBeDisabled();
  });

  it("refunds a shipped order", async () => {
    const user = userEvent.setup();
    render(<OrderPanel />);
    await user.click(screen.getByRole("button", { name: "Pay by bank" }));
    await user.click(screen.getByRole("button", { name: "Ship order" }));
    await user.click(screen.getByRole("button", { name: "Refund" }));
    expect(await screen.findByText("Refunded $12.50: damaged")).toBeInTheDocument();
  });
});
