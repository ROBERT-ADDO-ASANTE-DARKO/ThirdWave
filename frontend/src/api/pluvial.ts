import { api } from "./client";
import type { PluvialSimulation } from "./types";

export async function fetchPluvialSimulation(rainfallMm: number, point?: { lat: number; lon: number }): Promise<PluvialSimulation> {
  const { data } = await api.get<PluvialSimulation>("/pluvial-simulator", {
    params: { rainfall_mm: rainfallMm, ...(point ? { lat: point.lat, lon: point.lon } : {}) },
    timeout: 30_000,
  });
  return data;
}
