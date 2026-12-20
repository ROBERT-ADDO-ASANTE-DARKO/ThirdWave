// Mirrors backend/serializers.py's serialize_report() and
// backend/clustering.py's cluster_reports() output shapes 1:1.

export type HazardType = "urban_flood" | "flash_flood" | "river_flood";
export type Level = "Low" | "Moderate" | "High" | "Very High";
export type ResponseStatus = "reported" | "responding" | "resolved" | null;

export interface Zone {
  id: string;
  score: number;
  level: Level;
  extended: boolean;
}

// backend/report_confidence.py's compute() output -- deliberately not a
// single "truth score": score (0-100) + a band label with its own
// vocabulary, plus the per-signal breakdown that produced it.
export interface Confidence {
  score: number;
  band: "Strongly corroborated" | "Well-corroborated" | "Some corroboration" | "Weak";
  signals: {
    photo_check?: { status: "no_photo" | "checked" | "check_failed"; shows_flooding?: boolean; note?: string | null; detail?: string };
    cluster_size?: number;
    news_hits?: number;
    nearby_historical_events?: number;
    sar?: {
      status: "not_applicable" | "checked" | "not_yet_checked" | "check_failed";
      new_flood_at_peak_km2?: number;
      verdict?: string;
      detail?: string;
    };
  };
}

interface ReportBase {
  id: string;
  reporter_ref: string | null;
  hazard_type: HazardType;
  description: string | null;
  has_photo: boolean;
  photo_url: string | null;
  annotated_photo_url: string | null;
  ai_assisted: boolean;
  synthetic: boolean;
  lon: number;
  lat: number;
  location_label: string | null;
  district: string | null;
  depth_lo_m: number | null;
  depth_hi_m: number | null;
  submitted_at: string;
  verified_at: string | null;
  verified_by: string | null;
  assigned_responder: string | null;
  eta_minutes: number | null;
  response_status: ResponseStatus;
  resolved_at: string | null;
  zone: Zone | null;
  confidence: Confidence;
}

export interface Incident extends ReportBase {
  status: "verified" | "resolved";
}

export interface PendingReport extends ReportBase {
  status: "pending";
}

// backend/geo_data.py's nearest_facility() -- real OSM fire stations /
// hospitals, see routers/resource_allocation.py.
export interface Facility {
  name: string;
  lat: number;
  lon: number;
  distance_km: number;
}

export interface NearestFacilities {
  fire_station: Facility | null;
  hospital: Facility | null;
}

// backend/road_closure_score.py's compute() and
// route_engine.road_closure_recommendations() output shapes.
export type Highway = string | string[] | null;

export interface RoadClosureSignals {
  water_depth: number;
  report_count: number;
  road_classification: number;
  historical_frequency: number;
  rainfall_forecast: number;
}

export interface RoadClosureScore {
  name: string;
  highway: Highway;
  n_edges: number;
  coords: [number, number][][];
  closure_score: number;
  level: Level;
  emoji: string;
  action: string;
  action_basis: "depth" | "score";
  n_verified_reports: number;
  incident_ids: string[];
  max_depth_hi_m: number | null;
  n_nearby_historical_events: number;
  near_term_rainfall_mm: number | null;
  signals: RoadClosureSignals;
}

export interface AffectedSegment {
  name: string;
  highway: Highway;
  n_edges: number;
  coords: [number, number][][];
}

export interface RoadClosureByIncident {
  id: string;
  lon: number;
  lat: number;
  hazard_type: HazardType;
  location_label: string | null;
  district: string | null;
  synthetic: boolean;
  depth_lo_m: number | null;
  depth_hi_m: number | null;
  affected_segments: AffectedSegment[];
  n_segments: number;
}

// backend/report_events.py's timeline_for_report() output.
export type EventType = "submitted" | "verified" | "rejected" | "responder_assigned" | "resolved";

export interface TimelineEvent {
  event_type: EventType;
  occurred_at: string;
  detail: string | null;
  reconstructed: boolean;
  note?: string;
}

export interface ReportTimeline {
  report_id: string;
  events: TimelineEvent[];
  untimed_notes: string[];
}

// backend/analytics.py's three views over the live Report table.
export interface LatencyStats {
  n: number;
  mean_min: number | null;
  median_min: number | null;
  min_min: number | null;
  max_min: number | null;
}

export interface ResponseTimeStats {
  verification_latency: LatencyStats;
  resolution_latency: LatencyStats;
  total_reports: number;
}

export interface DistrictCount {
  district: string;
  total: number;
  pending: number;
  verified: number;
  rejected: number;
  resolved: number;
}

export interface Hotspot {
  centroid: { lat: number; lon: number };
  district: string | null;
  n_reports: number;
  hazard_types: HazardType[];
  any_synthetic: boolean;
  static_zone: { id: string; score: number; level: Level } | null;
}

export interface HotspotsResponse {
  hotspots: Hotspot[];
  n_verified_or_resolved_reports_considered: number;
  note: string;
}

// backend/routers/briefings.py -- district assembly briefing lifecycle
// (draft stored -> human review -> approved/rejected). Mirrors
// streamlit_app/geo_tools.py's BRIEFING_SECTION_KEYS exactly.
export const BRIEFING_SECTION_KEYS = ["purpose", "context", "finding", "implications", "sources"] as const;
export type BriefingSectionKey = (typeof BRIEFING_SECTION_KEYS)[number];

export interface Briefing {
  id: string;
  district: string;
  trigger_reason: string;
  source_finding: string | null;
  status: "drafted" | "approved" | "rejected";
  sections: Partial<Record<BriefingSectionKey, string>>;
  doc_url: string | null;
  created_at: string;
  reviewed_at: string | null;
  reviewed_by: string | null;
}

// backend/routers/districts.py -- per-assembly composite vulnerability
// score (SAR + DEM + LULC) + geometry. Three coverage scopes share this
// shape, but "extended" only ever populates a minimal subset (score,
// level, water_occ_pct, low_elev_frac_pct, in_original_pilot) -- the
// optional fields reflect that real difference, not laziness.
export type DistrictScope = "pilot" | "extended" | "lower_volta";

export interface AssemblyScore {
  assembly: string;
  score: number;
  level: Level;
  water_occ_pct: number;
  low_elev_frac_pct: number;
  median_elev_m?: number;
  impervious_pct?: number;
  wetland_water_pct?: number;
  in_original_pilot?: boolean;
  region?: string;
}

// Minimal local GeoJSON typing -- avoids pulling in @types/geojson for
// the one shape this app needs.
export interface DistrictFeature {
  type: "Feature";
  geometry:
    | { type: "Polygon"; coordinates: number[][][] }
    | { type: "MultiPolygon"; coordinates: number[][][][] };
  properties: AssemblyScore;
}

export interface PilotDistrictsResponse {
  scores: AssemblyScore[];
  geojson: { type: "FeatureCollection"; features: DistrictFeature[] };
}

// risk_engine/briefing_queue.py's semi-automatic flagging queue.
export interface BriefingQueueEntry {
  district: string;
  reason: string;
  source_finding: string;
  flagged_at: string;
}

// backend/routers/encroachment_trend.py + geo_data.py's
// encroachment_trend_cells()/encroachment_trend_by_assembly() --
// risk_engine/channel_encroachment_timeseries.py's 2019-2026 NDBI-near-
// channel trend. See that module's docstring for the full honesty
// caveats (2019 dataset-wide anomaly, flood-contamination risk on
// "Improving" cells).
export type EncroachmentDirection = "Worsening" | "Stable" | "Improving";

export interface EncroachmentAssemblyRow {
  assembly: string;
  n_cells_near_channel: number;
  n_worsening: number;
  n_stable: number;
  n_improving: number;
  n_possibly_flood_contaminated: number;
  n_sensitive_to_2019: number;
  mean_slope_per_year: number;
}

export interface EncroachmentYearValue {
  status: string;
  mean_ndbi_near_channel: number | null;
  n_buffer_pixels_valid?: number;
  scenes_used?: number;
}

export interface EncroachmentCell {
  zone_id: string;
  assembly: string | null;
  lon: number;
  lat: number;
  years: Record<string, EncroachmentYearValue>;
  slope_per_year: number;
  n_years_used: number;
  trend_note: string;
  direction: EncroachmentDirection;
  slope_per_year_excl_2019: number | null;
  direction_excl_2019: EncroachmentDirection | null;
  sensitive_to_2019: boolean;
  documented_flood_years: number[];
  possible_flood_contamination: boolean;
}

// backend/routers/drain_priority.py -- Feature 3 (govt dashboard):
// composite vulnerability score + OSM channel-encroachment proximity,
// ranked for drain/channel maintenance budget allocation. Mirrors
// streamlit_app/features/govt_drain_priority.py's priority formula.
export interface DrainPriorityZone {
  zone_id: string;
  assembly: string;
  score: number;
  level: Level;
  confidence: number;
  min_dist_m: number;
  encroachment_text: string;
  obstruction_m: number | null;
  priority: number;
  geometry:
    | { type: "Polygon"; coordinates: number[][][] }
    | { type: "MultiPolygon"; coordinates: number[][][][] };
}

export interface DrainPriorityGap {
  zone_id: string;
  assembly: string;
  score: number;
  level: Level;
}

export interface DrainPriorityResponse {
  with_data: DrainPriorityZone[];
  without_data: DrainPriorityGap[];
}

// risk_engine/export_raster_overlays.py's output, served statically from
// backend/main.py's /overlays mount -- pilot-scope-only raw SAR/DEM/
// WorldCover evidence behind District Vulnerability Dashboard's overlay
// toggle. bounds is [[south, west], [north, east]], same shape Leaflet's
// ImageOverlay expects directly.
export interface OverlayWorldCoverClass {
  code: number;
  name: string;
  color_rgb: [number, number, number];
}

// A scope's overlay can span several geographically disjoint areas --
// Extended coverage splits into 3 clusters (export_extended_raster_
// overlays.py), pilot/Lower Volta are always exactly one -- so every
// scope's manifest is a list of tiles, each independently bounded and
// positioned, rendered with the same code path regardless of count.
export interface OverlayTileLayers {
  sar_water_occurrence?: { file: string; min: number; max: number; legend: string };
  dem_elevation?: { file: string; min_m: number; max_m: number; legend: string };
  worldcover?: { file: string; legend: string; classes_present: OverlayWorldCoverClass[] };
}

export interface OverlayTile {
  bounds: [[number, number], [number, number]];
  districts?: string[];
  layers: OverlayTileLayers;
}

export interface OverlayManifest {
  scenes_used: number;
  tiles: OverlayTile[];
}

// backend/routers/exposure.py -- Feature 4 (govt dashboard): WorldPop
// Ghana 2020 gridded population + a clean, non-double-counted OSM
// building count per pilot grid cell. See the API's source_note (and
// geo_data.population_exposure()'s docstring) for the real
// building-double-counting bug this fixed before shipping.
export interface ExposureZone {
  zone_id: string;
  estimated_population: number;
  n_buildings: number;
  score: number;
  level: Level;
  assembly: string;
}

export interface ExposureResponse {
  source_note: string;
  zones: ExposureZone[];
}

// backend/routers/scenario.py -- Feature 9 (govt dashboard): each pilot
// grid cell's CURRENT real component values. The what-if math itself
// (same 0.45/0.35/0.20 weighted formula as geospatial_vulnerability.py)
// runs client-side -- see scoreAndLevel() in ScenarioSimulator.tsx.
export interface ScenarioZone {
  zone_id: string;
  assembly: string;
  score: number;
  level: Level;
  water_occ_pct: number;
  low_elev_frac_pct: number;
  impervious_pct: number;
}

// backend/routers/geocode.py -- plain address -> (lat, lon), no
// zone/score attached.
export interface GeocodeResult {
  lat: number;
  lon: number;
  resolved_address: string;
}
export interface GeocodeError {
  error: string;
}

// backend/routers/pluvial.py -- Pluvial Flood (Inundation) Simulator. A
// transparent rainfall x runoff-coefficient proxy, NOT a hydraulic
// model -- see that module's docstring. Computed live per request
// (~2-4s), not precomputed, since rainfall_mm has no fixed scenario set.
export interface PluvialPoint {
  depth_m: number;
  elevation_m: number;
}

export interface PluvialSimulation {
  bounds: [[number, number], [number, number]];
  image_data_uri: string;
  area_gt_2cm_pct: number;
  max_depth_m: number;
  point: PluvialPoint | null;
}

// backend/routers/flood3d.py -- 3D Flood View. Water here is the EXACT
// SAME simulate_ponding() output as PluvialSimulation, just cropped to a
// small local window and classified into 3 depth bins for a deck.gl
// scene. Keep DEPTH_BINS colors/labels in sync with that module.
export interface Flood3DBounds {
  minlon: number;
  minlat: number;
  maxlon: number;
  maxlat: number;
}

// Building/road/water footprint vertices now carry a 3rd (z) element: the
// local GEM-15 terrain height they're draped onto (see Flood3DTerrainCell),
// in the same baselined frame -- `elevation` (building height, water depth)
// still means height/depth ABOVE that, unchanged.
export interface Flood3DBuilding {
  polygon: [number, number, number][];
  elevation: number;
}

export interface Flood3DRoad {
  path: [[number, number, number], [number, number, number]];
}

export interface Flood3DWaterPolygon {
  polygon: number[][][];
  elevation: number;
  color: [number, number, number, number];
}

// A small flat-topped ground cell at GEM-15's native ~100m grid -- `elevation`
// is real relief, baselined to this scene's own local minimum (so the lowest
// point in view reads ~0, same convention as building/water elevation).
export interface Flood3DTerrainCell {
  polygon: [number, number][];
  elevation: number;
}

// The region whose precomputed DEM/WorldCover grid backed this scene's
// simulation (backend/route_engine.py's pick_region() resolution) --
// "pilot" or one of the extended-coverage regions ("ayawaso_west",
// "madina", "lower_volta"). Typed as a plain string, not a fixed union, so
// the frontend doesn't need a matching edit every time a region is added
// on the backend (see backend/routers/flood3d.py).
export type Flood3DCoverage = string;

// "simulated" = rainfall-driven CA model (simulate_ponding, depth-binned
// colors). "historical_event" = real OBSERVED Sentinel-2 MNDWI flood
// extent for a past event (see Flood3DHistoricalEvent) -- binary wet/dry
// extent only, no depth, drawn as a single flat color; `event_phase_date`
// is only present for this source.
export type Flood3DWaterSource = "simulated" | "historical_event";

export interface Flood3DResponse {
  bounds: Flood3DBounds;
  coverage: Flood3DCoverage;
  water_source: Flood3DWaterSource;
  event_phase_date?: string;
  terrain: Flood3DTerrainCell[];
  // The vertical exaggeration actually applied to `terrain`'s elevations
  // (and the height buildings/roads/water are draped onto) in THIS scene --
  // adaptive per backend/routers/flood3d.py's _terrain_exaggeration, so a
  // near-flat area (e.g. the Volta floodplain) gets boosted more than an
  // already-hilly one. Building height and water depth are never scaled by
  // this, see the warning banner.
  terrain_exaggeration: number;
  buildings: Flood3DBuilding[];
  roads: Flood3DRoad[];
  water: Flood3DWaterPolygon[];
  n_buildings: number;
}

// backend/routers/flood3d.py's GET /flood-3d/historical-events -- real past
// events with a persisted Sentinel-2 MNDWI water-extent mask available to
// view in 3D instead of a rainfall scenario.
export interface Flood3DHistoricalEvent {
  id: string;
  name: string;
  lon: number;
  lat: number;
  phases: string[];
  dates: Record<string, string>;
}

export interface Flood3DHistoricalEventsResponse {
  events: Flood3DHistoricalEvent[];
}

// backend/routers/flood3d.py's GET /flood-3d/garid-sites -- GARID (Greater
// Accra Resilient and Integrated Development project) sites, for jumping
// the 3D Flood View straight to one instead of typing an address. score/
// level come from this project's own risk grid (risk_engine/
// garid_sites_risk_crossref.py), not from GARID's own site-selection
// methodology -- score is null for the rare site outside the risk grid's
// modeled extent.
export interface Flood3DGaridSite {
  name: string;
  category: string;
  lon: number;
  lat: number;
  score: number | null;
  level: Level | null;
}

export interface Flood3DGaridSitesResponse {
  sites: Flood3DGaridSite[];
}

// backend/routers/flood3d.py's GET /flood-3d/frames -- the "Play rise"
// animation. One water-layer record set per CA snapshot; ground/buildings/
// roads don't change between frames so they aren't repeated here.
export interface Flood3DFramesResponse {
  frames: Flood3DWaterPolygon[][];
}

// backend/routers/assistant.py's POST /assistant/chat -- Tide, the Claude
// tool-calling assistant. Stateless: the client owns the full message
// history and resends it every turn (ai_tools.py/claude_chat.py do the
// actual tool loop server-side). Mirrors citizen_app's assistant_screen.dart
// and streamlit_app/features/ai_assistant.py's shapes exactly.
export interface AssistantMessage {
  role: "user" | "assistant";
  content: string;
}

export interface AssistantToolCall {
  tool: string;
  input: Record<string, unknown>;
  result: unknown;
}

// Mirrors backend/ai_tools.py's DASHBOARD_ACTION_TOOLS -- only ever
// present when the dashboard sends client: "dashboard" (see
// api/assistant.ts). The citizen app never gets these, so this union
// stays dashboard-only, not part of the shared AssistantMessage shape.
export type TideAction =
  | { type: "navigate_to_screen"; path: string }
  | { type: "filter_by_district"; district: string }
  | { type: "focus_map_on_assembly"; assembly: string }
  | { type: "set_overlay_layer"; layer: "sar_water_occurrence" | "dem_elevation" | "worldcover" | null };

export interface AssistantChatResponse {
  reply?: string;
  tool_log?: AssistantToolCall[];
  actions?: TideAction[];
  error?: string;
}

export interface Cluster {
  reports: PendingReport[];
  n_reports: number;
  centroid: { lon: number; lat: number };
  district: string | null;
  max_severity: number;
  hazard_types: HazardType[];
  any_synthetic: boolean;
  corroborating_news: unknown[];
}
