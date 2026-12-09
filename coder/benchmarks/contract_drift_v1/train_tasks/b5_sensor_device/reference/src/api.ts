import { parseDeviceId } from "./types";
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

function parsePaired(raw: unknown): PairedDevice | null {
  if (typeof raw !== "object" || raw === null) return null;
  if (!("deviceId" in raw) || typeof raw.deviceId !== "string") return null;
  if (!("label" in raw) || typeof raw.label !== "string") return null;
  const deviceId = parseDeviceId(raw.deviceId);
  return deviceId === null ? null : { deviceId, label: raw.label };
}

export async function listPaired(gatewayId: GatewayId): Promise<PairedDevice[]> {
  const res = await fetch(`http://localhost/api/gateways/${gatewayId}/devices`);
  if (!res.ok) throw new Error(`Listing failed (${res.status})`);
  const body: unknown = await res.json();
  if (!Array.isArray(body)) throw new Error("Malformed device list");
  const devices: PairedDevice[] = [];
  for (const entry of body) {
    const device = parsePaired(entry);
    if (device === null) throw new Error("Malformed device list");
    devices.push(device);
  }
  return devices;
}
