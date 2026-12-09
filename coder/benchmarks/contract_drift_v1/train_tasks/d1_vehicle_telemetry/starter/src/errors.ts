export class TelemetryAuthError extends Error {
  readonly vehicleId: string;

  constructor(vehicleId: string) {
    super(`Telemetry auth required for ${vehicleId}`);
    this.name = "TelemetryAuthError";
    this.vehicleId = vehicleId;
  }
}
