import { listPaired, pairSensor } from "./api";
import type { DeviceId, GatewayId, PairedDevice } from "./types";

export async function pairAndList(gatewayId: GatewayId, deviceId: DeviceId): Promise<PairedDevice[]> {
  const existing = await listPaired(gatewayId);
  if (existing.some((d) => d.deviceId === deviceId)) {
    throw new Error(`Device ${deviceId} is already paired`);
  }
  await pairSensor(gatewayId, deviceId);
  return listPaired(gatewayId);
}
