import { api } from "./client";
import type { ExposureResponse } from "./types";

export async function fetchExposure(): Promise<ExposureResponse> {
  const { data } = await api.get<ExposureResponse>("/exposure", { timeout: 20_000 });
  return data;
}
