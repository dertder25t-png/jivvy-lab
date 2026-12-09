export const SHIPMENT_STATUSES = ["pending", "in_transit", "delivered"] as const;

export type ShipmentStatus = (typeof SHIPMENT_STATUSES)[number];

export interface Shipment {
  id: number;
  carrier: string;
  status: ShipmentStatus;
  stops: string[];
  eta: number | null;
}
