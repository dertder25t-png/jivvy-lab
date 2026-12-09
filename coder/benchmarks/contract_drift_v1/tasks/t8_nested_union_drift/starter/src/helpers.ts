import type { OrderState, PaymentInfo } from "./types";

function describePayment(payment: PaymentInfo): string {
  switch (payment.method) {
    case "card":
      return `Paid by card ending ${payment.last4}`;
    case "bank":
      return `Paid by bank transfer from ${payment.iban}`;
    default: {
      const unreachable: never = payment;
      return unreachable;
    }
  }
}

export function describeOrder(state: OrderState): string {
  switch (state.status) {
    case "pending":
      return "Awaiting payment";
    case "paid":
      return describePayment(state.payment);
    case "shipped":
      return `Shipped via ${state.carrier} (tracking ${state.tracking})`;
    default: {
      const unreachable: never = state;
      return unreachable;
    }
  }
}

export function canCancel(state: OrderState): boolean {
  switch (state.status) {
    case "pending":
      return true;
    case "paid":
      return state.payment.method === "card" || state.payment.method === "bank";
    case "shipped":
      return false;
    default: {
      const unreachable: never = state;
      return unreachable;
    }
  }
}
