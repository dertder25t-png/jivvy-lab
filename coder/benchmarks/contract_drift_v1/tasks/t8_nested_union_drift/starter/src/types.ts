export type PaymentInfo =
  | { method: "card"; last4: string }
  | { method: "bank"; iban: string }
  | { method: "voucher"; code: string };

export type OrderState =
  | { status: "pending" }
  | { status: "paid"; payment: PaymentInfo }
  | { status: "shipped"; carrier: string; tracking: string }
  | { status: "refunded"; amount: number; reason: string };

export type OrderAction =
  | { type: "pay"; payment: PaymentInfo }
  | { type: "ship"; carrier: string; tracking: string }
  | { type: "refund"; amount: number; reason: string }
  | { type: "cancel" };

export const INITIAL_ORDER: OrderState = { status: "pending" };

// Fixed payloads the panel's buttons must dispatch.
export const DEMO_CARD: PaymentInfo = { method: "card", last4: "4242" };
export const DEMO_BANK: PaymentInfo = { method: "bank", iban: "DE89370400440532013000" };
export const DEMO_VOUCHER: PaymentInfo = { method: "voucher", code: "SAVE20" };
export const DEMO_SHIPMENT = { carrier: "UPS", tracking: "1Z999" } as const;
export const DEMO_REFUND = { amount: 12.5, reason: "damaged" } as const;
