export type DeviceId = string & { readonly __brand: "DeviceId" };
export type GatewayId = string & { readonly __brand: "GatewayId" };

export function parseDeviceId(raw: string): DeviceId | null {
  return /^dev-[0-9a-f]{6}$/.test(raw) ? (raw as DeviceId) : null;
}

export function parseGatewayId(raw: string): GatewayId | null {
  return /^gw-\d{3}$/.test(raw) ? (raw as GatewayId) : null;
}

export interface PairRequest {
  gatewayId: GatewayId;
  deviceId: DeviceId;
}

export interface PairedDevice {
  deviceId: DeviceId;
  label: string;
}
