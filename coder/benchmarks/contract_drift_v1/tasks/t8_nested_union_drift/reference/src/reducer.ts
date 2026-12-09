import { canCancel } from "./helpers";
import type { OrderAction, OrderState } from "./types";

export function orderReducer(state: OrderState, action: OrderAction): OrderState {
  switch (action.type) {
    case "pay":
      return state.status === "pending" ? { status: "paid", payment: action.payment } : state;
    case "ship":
      return state.status === "paid" ? { status: "shipped", carrier: action.carrier, tracking: action.tracking } : state;
    case "refund":
      return state.status === "paid" || state.status === "shipped"
        ? { status: "refunded", amount: action.amount, reason: action.reason }
        : state;
    case "cancel":
      return canCancel(state) ? { status: "pending" } : state;
    default: {
      const unreachable: never = action;
      return unreachable;
    }
  }
}
