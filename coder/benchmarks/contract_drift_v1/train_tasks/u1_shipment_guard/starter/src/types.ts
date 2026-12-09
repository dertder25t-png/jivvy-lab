export type ShipmentStatus = "pending" | "in_transit" | "delivered";

export interface Shipment {
  id: number;
  carrier: string;
  status: ShipmentStatus;
}
