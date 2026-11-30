import { api } from "./client";
import type { GeocodeError, GeocodeResult } from "./types";

export async function geocodeAddress(address: string): Promise<GeocodeResult | GeocodeError> {
  const { data } = await api.get<GeocodeResult | GeocodeError>("/geocode", { params: { address }, timeout: 15_000 });
  return data;
}
