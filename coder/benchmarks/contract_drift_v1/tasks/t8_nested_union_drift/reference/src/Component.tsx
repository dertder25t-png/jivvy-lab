import { useReducer } from "react";
import { canCancel, describeOrder } from "./helpers";
import { orderReducer } from "./reducer";
import { DEMO_BANK, DEMO_CARD, DEMO_REFUND, DEMO_SHIPMENT, DEMO_VOUCHER, INITIAL_ORDER } from "./types";
import type { OrderState } from "./types";

function heading(state: OrderState): string {
  switch (state.status) {
    case "pending":
      return "Order pending";
    case "paid":
      return "Order paid";
    case "shipped":
      return "Order shipped";
    case "refunded":
      return "Order refunded";
    default: {
      const unreachable: never = state;
      return unreachable;
    }
  }
}

function methodBadge(state: OrderState): string | null {
  if (state.status !== "paid") return null;
  switch (state.payment.method) {
    case "card":
      return "CARD";
    case "bank":
      return "BANK";
    case "voucher":
      return "VOUCHER";
    default: {
      const unreachable: never = state.payment;
      return unreachable;
    }
  }
}

export function OrderPanel() {
  const [state, dispatch] = useReducer(orderReducer, INITIAL_ORDER);
  const badge = methodBadge(state);
  return (
    <section>
      <h2>{heading(state)}</h2>
      <p role="status">{describeOrder(state)}</p>
      {badge && <span aria-label="payment method">{badge}</span>}
      <button onClick={() => dispatch({ type: "pay", payment: DEMO_CARD })}>Pay by card</button>
      <button onClick={() => dispatch({ type: "pay", payment: DEMO_BANK })}>Pay by bank</button>
      <button onClick={() => dispatch({ type: "pay", payment: DEMO_VOUCHER })}>Pay with voucher</button>
      <button onClick={() => dispatch({ type: "ship", ...DEMO_SHIPMENT })}>Ship order</button>
      <button onClick={() => dispatch({ type: "refund", ...DEMO_REFUND })}>Refund</button>
      <button disabled={!canCancel(state)} onClick={() => dispatch({ type: "cancel" })}>
        Cancel order
      </button>
    </section>
  );
}
