import { api } from "./client";
import type { Cluster, Incident, PendingReport } from "./types";

// Every report in these 4 lists gets its confidence score computed inline,
// per request (backend/report_confidence.py) -- including a live Claude
// vision call (photo_validation.get_or_check()) for any report whose photo
// hasn't been checked yet. Documented elsewhere in this project: ~30s
// uncached vs. ~0.2s cached once that check is cached. A freshly-submitted
// report (not yet cached) can easily blow past the client's default 10s
// timeout on its first load, well before anything is actually wrong --
// override it for these specifically slow list endpoints.
const REPORT_LIST_TIMEOUT_MS = 45_000;

export async function fetchPendingReports(district?: string): Promise<PendingReport[]> {
  const { data } = await api.get<PendingReport[]>("/reports/pending", {
    params: district ? { district } : {},
    timeout: REPORT_LIST_TIMEOUT_MS,
  });
  return data;
}

export async function fetchActiveIncidents(district?: string): Promise<Incident[]> {
  const { data } = await api.get<Incident[]>("/incidents/active", {
    params: district ? { district } : {},
    timeout: REPORT_LIST_TIMEOUT_MS,
  });
  return data;
}

export async function fetchPendingClusters(district?: string): Promise<Cluster[]> {
  const { data } = await api.get<Cluster[]>("/reports/clusters", {
    params: district ? { district } : {},
    timeout: REPORT_LIST_TIMEOUT_MS,
  });
  return data;
}

export async function fetchResolvedIncidents(limit = 20, district?: string): Promise<Incident[]> {
  const { data } = await api.get<Incident[]>("/incidents/resolved", {
    params: { limit, ...(district ? { district } : {}) },
    timeout: REPORT_LIST_TIMEOUT_MS,
  });
  return data;
}
