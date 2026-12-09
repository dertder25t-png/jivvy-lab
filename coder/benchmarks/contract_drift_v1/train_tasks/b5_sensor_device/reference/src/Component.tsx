import { useState } from "react";
import type { FormEvent } from "react";
import { pairAndList } from "./pairing";
import { parseDeviceId, parseGatewayId } from "./types";

export function PairingForm() {
  const [device, setDevice] = useState("");
  const [gateway, setGateway] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setDone(null);
    const deviceId = parseDeviceId(device.trim());
    if (deviceId === null) {
      setError("Invalid device id");
      return;
    }
    const gatewayId = parseGatewayId(gateway.trim());
    if (gatewayId === null) {
      setError("Invalid gateway id");
      return;
    }
    try {
      const devices = await pairAndList(gatewayId, deviceId);
      setDone(`Paired on ${gatewayId}: ${devices.map((d) => d.label).join(", ")}`);
    } catch (err: unknown) {
      if (err instanceof Error) {
        setError(err.message);
      } else if (typeof err === "string" && err !== "") {
        setError(err);
      } else {
        setError("Something went wrong");
      }
    }
  }

  return (
    <form onSubmit={submit}>
      <label>
        Device ID
        <input value={device} onChange={(e) => setDevice(e.target.value)} />
      </label>
      <label>
        Gateway ID
        <input value={gateway} onChange={(e) => setGateway(e.target.value)} />
      </label>
      <button type="submit">Pair sensor</button>
      {done !== null && <p role="status">{done}</p>}
      {error !== null && <p role="alert">{error}</p>}
    </form>
  );
}
