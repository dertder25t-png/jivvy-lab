import type { DeviceId, GatewayId, PairRequest, PairedDevice } from "./types";

export async function pairSensor(gatewayId: GatewayId, deviceId: DeviceId): Promise<void> {
  const body: PairRequest = { gatewayId, deviceId };
  const res = await fetch(`http://localhost/api/gateways/${gatewayId}/devices`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`Pairing failed (${res.status})`);
}

export async function listPaired(gatewayId: GatewayId): Promise<PairedDevice[]> {
  const res = await fetch(`http://localhost/api/gateways/${gatewayId}/devices`);
  if (!res.ok) throw new Error(`Listing failed (${res.status})`);
  const devices: PairedDevice[] = await res.json();
  return devices;
}
