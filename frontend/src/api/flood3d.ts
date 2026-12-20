import { api } from "./client";
import type { Flood3DFramesResponse, Flood3DGaridSitesResponse, Flood3DHistoricalEventsResponse, Flood3DResponse } from "./types";

export async function fetchFlood3D(
  lat: number, lon: number, radiusM: number, rainfallMm: number,
  historical?: { event: string; phase: string },
): Promise<Flood3DResponse> {
  const { data } = await api.get<Flood3DResponse>("/flood-3d", {
    params: {
      lat, lon, radius_m: radiusM,
      ...(historical ? { event: historical.event, phase: historical.phase } : { rainfall_mm: rainfallMm }),
    },
    timeout: 30_000,
  });
  return data;
}

export async function fetchFlood3DHistoricalEvents(): Promise<Flood3DHistoricalEventsResponse> {
  const { data } = await api.get<Flood3DHistoricalEventsResponse>("/flood-3d/historical-events", { timeout: 15_000 });
  return data;
}

export async function fetchFlood3DGaridSites(): Promise<Flood3DGaridSitesResponse> {
  const { data } = await api.get<Flood3DGaridSitesResponse>("/flood-3d/garid-sites", { timeout: 15_000 });
  return data;
}

export async function fetchFlood3DFrames(lat: number, lon: number, radiusM: number, rainfallMm: number): Promise<Flood3DFramesResponse> {
  const { data } = await api.get<Flood3DFramesResponse>("/flood-3d/frames", {
    params: { lat, lon, radius_m: radiusM, rainfall_mm: rainfallMm },
    timeout: 45_000,
  });
  return data;
}
