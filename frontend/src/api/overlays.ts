import { backendAsset } from "./client";
import type { DistrictScope, OverlayManifest } from "./types";

const OVERLAY_PATH: Record<DistrictScope, string> = {
  pilot: "/overlays/manifest.json",
  extended: "/overlays-extended/manifest.json",
  lower_volta: "/overlays-lower-volta/manifest.json",
};

// Returns null if the manifest is missing or unreachable -- mirrors
// streamlit_app/features/govt_district_dashboard.py's load_overlay_manifest(),
// where "no overlays yet" is a normal, silently-handled state, not an error.
export async function fetchOverlayManifest(scope: DistrictScope): Promise<OverlayManifest | null> {
  try {
    const res = await fetch(backendAsset(OVERLAY_PATH[scope])!);
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}
