import { api } from "./client";
import type { ScenarioZone } from "./types";

export async function fetchScenarioZones(): Promise<ScenarioZone[]> {
  const { data } = await api.get<ScenarioZone[]>("/scenario-simulator/zones", { timeout: 20_000 });
  return data;
}
