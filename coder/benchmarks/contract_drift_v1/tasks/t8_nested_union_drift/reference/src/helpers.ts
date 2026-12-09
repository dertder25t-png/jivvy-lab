import type { OrderState, PaymentInfo } from "./types";

function describePayment(payment: PaymentInfo): string {
  switch (payment.method) {
    case "card":
      return `Paid by card ending ${payment.last4}`;
    case "bank":
      return `Paid by bank transfer from ${payment.iban}`;
    case "voucher":
      return `Paid with voucher ${payment.code}`;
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
    case "refunded":
      return `Refunded $${state.amount.toFixed(2)}: ${state.reason}`;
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
      switch (state.payment.method) {
        case "card":
        case "bank":
          return true;
        case "voucher":
          return false;
        default: {
          const unreachable: never = state.payment;
          return unreachable;
        }
      }
    case "shipped":
    case "refunded":
      return false;
    default: {
      const unreachable: never = state;
      return unreachable;
    }
  }
}
