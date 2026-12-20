"""
routers/flood3d.py — 3D Flood View. Citizen-facing read, no officer key
needed -- same tier as /pluvial-simulator (a visualization aid over
already-public simulation output, not an internal workflow).

A visualization aid, not a new simulation: water depth here is the
EXACT SAME simulate_ponding() output as /pluvial-simulator, just cropped
to a small local window around a point and classified into 3 depth bins
for a 3D deck.gl scene. Honesty notes carried over from
streamlit_app/features/govt_3d_flood_view.py (also surfaced in the
frontend's warning banner, not just here):
  - Ground now shows GEM-15 v1.1's bare-earth DTM (the same source
    geospatial_vulnerability.py and inundation_model.py's own DEM input
    use) as real relative relief -- a grid of small flat-topped cells at
    the DEM's native ~100m resolution, not a smooth survey mesh. Buildings
    and water polygons are draped onto it (their footprint vertices carry
    this same local terrain height as their z, with `elevation` still
    meaning height/depth ABOVE that, unchanged) so nothing floats or sinks
    relative to the new ground. Ground relief is vertically exaggerated so
    it reads at this view's close-up ~500-800m radius -- building height
    and water depth are NOT exaggerated, see below. The factor is now
    ADAPTIVE (see _terrain_exaggeration), not a fixed constant: a
    genuinely near-flat crop (e.g. the Volta floodplain near Mepe, ~5m of
    true relief over an 800m radius) is boosted much more than an already-
    hilly one (e.g. Ayawaso West, Weija reservoir), so flat real terrain
    doesn't just look like a flat tabletop. The actual factor used is
    returned as `terrain_exaggeration` so the frontend can disclose the
    real number instead of a hardcoded one.
  - Building heights are NOT real data (OSM rarely tags building height
    in Accra) -- each is a rough footprint-size estimate, not survey data.
  - Water depth uses TRUE scale, no vertical exaggeration.
  - Water is hidden under building footprints as a RENDERING fix only --
    the CA simulation has no building obstacles, so this does not
    reroute that water; treat footprint edges as a rendering cutoff, not
    a true flood boundary.
  - `water_source` is "simulated" (the above) by default, or
    "historical_event" when `event`/`phase` are given -- real OBSERVED
    Sentinel-2 MNDWI flood extent for a specific past event (currently
    just the 2023 Akosombo/Kpong dam spillage), not a rainfall scenario.
    That water has NO depth bins (MNDWI gives binary wet/dry extent, not
    depth) -- every polygon gets one fixed color/height, see
    HISTORICAL_WATER_COLOR/_ELEVATION. It's also a LOWER BOUND at peak
    (cloud-masked pixels aren't counted -- see risk_engine/
    dam_spillage_s2_mndwi.py's own summary.json note for this event).

Covers 4 regions, each with its own precomputed DEM/WorldCover grid built
by risk_engine/precompute_inundation_inputs.py: the pilot district plus
the three extended-coverage regions (Ayawaso West, La-Nkwantanang-Madina,
Lower Volta basin -- Akosombo/Asuogyaman, Sogakope, etc.) that
backend/route_engine.py's pick_region()/GRAPH_PATHS already serve road
graphs for. geo_data.inundation_inputs(region) picks the right grid;
route_engine.pick_region(lon, lat) resolves any point to one of these 4
(falling back to "pilot" for the remaining gap outside all 4 real
boundaries -- an honest limitation, not a bug, same fallback
pick_region() itself already documents). `coverage` in the response is
that resolved region name, so the frontend can show which district's grid
is behind the current view.

Building-fetch (a pre-extracted local GeoParquet index when built, else
live Overpass -- see BUILDINGS_INDEX_PATH) and the CA simulation are
independent (one I/O-bound, one CPU-bound) and run concurrently rather
than sequentially -- same "don't let independent slow calls sum" fix as
road_closure_score.py's rainfall-prefetch concurrency.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np
import rasterio.features
import rasterio.windows
import requests
from fastapi import APIRouter
from PIL import Image
from rasterio.features import shapes as rio_shapes
from rasterio.transform import from_bounds as rio_from_bounds

import geo_data
import route_engine
from inundation_model import simulate_ponding, simulate_ponding_frames

router = APIRouter(prefix="/flood-3d", tags=["flood-3d"])

RISK_ENGINE_DATA_DIR = Path(__file__).parent.parent.parent / "risk_engine" / "data"

# Real past events with a persisted Sentinel-2 MNDWI water-extent mask
# (risk_engine/dam_spillage_s2_mndwi.py) available to drape in 3D instead
# of a rainfall simulation -- see module docstring's water_source note.
# lon/lat here is this mode's default camera location in the frontend, NOT
# a claim about a specific named place -- picked for where the river's own
# curvature actually reads as a meander at this view's close-up radius, not
# just the historical event's own documented "most affected" anchor (Mepe,
# 0.427456/6.0785368, from risk_engine/data/historical_flood_events.json).
# That original point sits almost exactly at the apex of the basin's big
# bend, where the channel's tangent is locally flat -- confirmed by
# comparing the live crop against the raw MNDWI mask that this anchor was
# producing what looked like a straight edge, not a bug, just the wrong
# point for a tight radius. This one sits on a visibly sharp S-bend a few
# km upstream instead, still on the exact same documented flood corridor.
HISTORICAL_EVENTS = {
    "AKOSOMBO-DAM-SPILLAGE-2023-09-15": {
        "name": "2023 Akosombo/Kpong Dam spillage",
        "masks_path": RISK_ENGINE_DATA_DIR / "dam_spillage_s2" / "AKOSOMBO-DAM-SPILLAGE-2023-09-15_masks.npz",
        "lon": 0.393, "lat": 6.055,
        "phases": ["baseline", "peak", "recession"],
        "dates": {"baseline": "2022-12-29", "peak": "2023-10-15", "recession": "2023-11-29"},
    },
}

# GARID (Greater Accra Resilient and Integrated Development project) sites,
# for jumping the 3D Flood View straight to one instead of typing an address
# -- same selectable-point pattern as HISTORICAL_EVENTS above, but read live
# from risk_engine/garid_sites_risk_crossref.py's own output rather than a
# hardcoded dict, since there are 25 of them (score/level included so the
# frontend can show that context without a second round trip). That
# script's docstring has the full provenance: a KML the user exported from
# GARID's own published Google Earth project, cross-referenced against this
# project's risk grid -- not GARID's own site-selection methodology.
GARID_SITES_PATH = RISK_ENGINE_DATA_DIR / "garid_sites_risk_crossref.json"

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
ITERATIONS = 250
UPSCALE = 8
M_PER_DEG_LAT = 111_320.0

# Pre-extracted buildings for every area this router can ever serve
# (risk_engine/build_local_buildings_index.py, run once offline -- see
# that script's docstring for why a per-request pyrosm/Overpass query
# isn't good enough: an earlier attempt at a live per-request local-PBF
# query was reverted for taking over two minutes on a cold bbox, well
# past the frontend's 30s timeout). Not committed (regenerable from the
# same gitignored risk_engine/cache/ghana-latest.osm.pbf extract
# gem15_3d_terrain_plot.py uses). None of this is required for the app to
# run -- _fetch_local_buildings() falls back to live Overpass when this
# file hasn't been built.
BUILDINGS_INDEX_PATH = Path(__file__).parent.parent.parent / "risk_engine" / "cache" / "ghana_buildings_coverage.parquet"
_buildings_gdf = None  # lazy-loaded once, not at import time (keeps a
# backend that never touches /flood-3d from paying this file's load cost)


def _load_buildings_index():
    global _buildings_gdf
    if _buildings_gdf is None and BUILDINGS_INDEX_PATH.exists():
        import geopandas as gpd

        gdf = gpd.read_parquet(BUILDINGS_INDEX_PATH)
        _ = gdf.sindex  # build the spatial index now, not on the first request
        _buildings_gdf = gdf
    return _buildings_gdf


def _fetch_buildings_from_index(lat: float, lon: float, radius_m: int) -> list[list[list[float]]] | None:
    """In-memory spatial-index alternative to the live Overpass query
    below. Returns None (not []) when the index hasn't been built, so the
    caller falls back to Overpass instead of silently reporting zero
    buildings for an area that may well have some. Unlike a per-request
    PBF scan, a bbox query against an already-loaded, already-indexed
    GeoDataFrame is reliably fast (milliseconds) regardless of OS page
    cache state."""
    gdf = _load_buildings_index()
    if gdf is None:
        return None
    dlat = radius_m / M_PER_DEG_LAT
    dlon = radius_m / (M_PER_DEG_LAT * np.cos(np.radians(lat)))
    sub = gdf.cx[lon - dlon : lon + dlon, lat - dlat : lat + dlat]
    buildings = []
    for geom in sub.geometry:
        polys = geom.geoms if geom.geom_type == "MultiPolygon" else [geom]
        for poly in polys:
            coords = list(poly.exterior.coords)
            if len(coords) >= 3:
                buildings.append([[c[0], c[1]] for c in coords])
    return buildings


# (lower_m, upper_m, representative_elevation_m, color_rgba)
DEPTH_BINS = [
    (0.02, 0.15, 0.10, [130, 190, 230, 160]),
    (0.15, 0.40, 0.28, [50, 110, 200, 190]),
    (0.40, 999.0, 0.55, [90, 30, 160, 220]),
]


@lru_cache(maxsize=64)
def _fetch_local_buildings(lat: float, lon: float, radius_m: int) -> list[list[list[float]]]:
    local = _fetch_buildings_from_index(lat, lon, radius_m)
    if local is not None:
        return local

    # Client timeout (20s) is deliberately SHORTER than the frontend's own
    # /flood-3d timeout (30s, see frontend/src/api/flood3d.ts) -- Overpass
    # being slow/down (a recurring, documented issue with this public
    # instance) used to block this call up to its old 45s timeout, which by
    # itself guaranteed a frontend timeout error regardless of how fast
    # everything else in the response was. Failing fast here instead (empty
    # buildings, not an error -- see except below) keeps the rest of the
    # response (terrain/water/roads) usable within the frontend's budget.
    # The Overpass query's own [timeout:15] asks the SERVER to give up
    # first, so a slow response is a clean early abort, not our own client
    # cutting off mid-stream.
    query = f'[out:json][timeout:15];way["building"](around:{radius_m},{lat},{lon});out geom;'
    headers = {"User-Agent": "ThirdWave-backend/1.0"}
    try:
        resp = requests.post(OVERPASS_URL, data=query, headers=headers, timeout=20)
        resp.raise_for_status()
        elements = resp.json().get("elements", [])
    except Exception:
        return []
    buildings = []
    for e in elements:
        geom = e.get("geometry")
        if not geom or len(geom) < 3:
            continue
        buildings.append([[pt["lon"], pt["lat"]] for pt in geom])
    return buildings


def _footprint_area_m2(coords: list[list[float]], lat0: float) -> float:
    """Rough planar area in m^2 -- good enough for a height heuristic, not
    a survey-grade measurement."""
    m_per_deg_lon = M_PER_DEG_LAT * np.cos(np.radians(lat0))
    xs = [c[0] * m_per_deg_lon for c in coords]
    ys = [c[1] * M_PER_DEG_LAT for c in coords]
    area = 0.0
    n = len(coords)
    for i in range(n):
        x1, y1 = xs[i], ys[i]
        x2, y2 = xs[(i + 1) % n], ys[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


def _building_records(buildings: list[list[list[float]]], lat0: float, height_at) -> list[dict]:
    records = []
    for coords in buildings:
        area = _footprint_area_m2(coords, lat0)
        height = float(np.clip(np.sqrt(max(area, 1.0)) * 0.5, 4.0, 16.0))
        coords3d = [[lon, lat, height_at(lon, lat)] for lon, lat in coords]
        records.append({"polygon": coords3d, "elevation": height})
    return records


def _road_records(G, minlon: float, minlat: float, maxlon: float, maxlat: float, height_at) -> list[dict]:
    paths = []
    for u, v in G.edges():
        x1, y1 = G.nodes[u]["x"], G.nodes[u]["y"]
        x2, y2 = G.nodes[v]["x"], G.nodes[v]["y"]
        if minlon <= (x1 + x2) / 2 <= maxlon and minlat <= (y1 + y2) / 2 <= maxlat:
            paths.append({"path": [[x1, y1, height_at(x1, y1)], [x2, y2, height_at(x2, y2)]]})
    return paths


TERRAIN_EXAGGERATION_FALLBACK = 2.5  # used only if local_dem is empty/all-NaN
# (see _terrain_exaggeration's early-out) -- this view's original fixed value,
# before this was made adaptive.
TERRAIN_TARGET_EXAGGERATED_RANGE_M = 200.0  # what every view's exaggerated
# relief aims for, regardless of its true scale -- chosen so a "typical"
# already-hilly view (e.g. the pilot district, ~28-87m true relief depending
# on point/radius, verified earlier this session) lands close to the
# original fixed 2.5x it used before this was made adaptive.
TERRAIN_EXAGGERATION_MIN = 1.0   # never shrink real relief
TERRAIN_EXAGGERATION_MAX = 15.0  # cap so a near-flat crop (e.g. the Volta
# floodplain near Mepe, ~5m of true relief here) doesn't turn into an
# implausible spike field
TERRAIN_MIN_RELIEF_FLOOR_M = 1.0  # avoid dividing by ~0 for a perfectly flat crop


def _terrain_exaggeration(local_dem: np.ndarray) -> float:
    """Solves for whatever factor makes THIS view's own true relief reach
    TERRAIN_TARGET_EXAGGERATED_RANGE_M, so a genuinely near-flat crop still
    reads as dimensional in 3D instead of looking like a flat tabletop,
    while an already-hilly view doesn't get exaggerated far past that same
    target either -- every view aims for roughly the same amount of visual
    drama, clamped to [TERRAIN_EXAGGERATION_MIN, TERRAIN_EXAGGERATION_MAX]
    so neither a perfectly flat crop nor an extremely hilly one produces an
    absurd factor."""
    if local_dem.size == 0 or not np.isfinite(local_dem).any():
        return TERRAIN_EXAGGERATION_FALLBACK
    true_relief = max(float(np.nanmax(local_dem) - np.nanmin(local_dem)), TERRAIN_MIN_RELIEF_FLOOR_M)
    exaggeration = TERRAIN_TARGET_EXAGGERATED_RANGE_M / true_relief
    return float(np.clip(exaggeration, TERRAIN_EXAGGERATION_MIN, TERRAIN_EXAGGERATION_MAX))


def _local_terrain(local_dem: np.ndarray, crop_bounds):
    """Small flat-topped quads at the (bare-earth GEM-15) DEM's native
    ~100m grid, giving the 3D scene's ground real relief instead of a flat
    plane. Elevation is baselined to this crop window's own minimum (so it
    reads the same way building/water elevation already does -- height
    above local ground, not an absolute datum) and scaled by this view's
    own adaptive exaggeration factor (see _terrain_exaggeration).

    Also returns height_at(lon, lat): a nearest-cell lookup in that same
    baselined-and-exaggerated frame, used to drape buildings/roads/water
    onto this ground (their own `elevation`/depth is added ON TOP of this
    and stays true scale, unchanged); and the exaggeration factor itself,
    so callers can disclose the real number used."""
    if local_dem.size == 0 or not np.isfinite(local_dem).any():
        return [], (lambda lon, lat: 0.0), TERRAIN_EXAGGERATION_BASE

    exaggeration = _terrain_exaggeration(local_dem)
    crop_minlon, crop_minlat, crop_maxlon, crop_maxlat = crop_bounds
    rows, cols = local_dem.shape
    base = float(np.nanmin(local_dem))

    def height_at(lon: float, lat: float) -> float:
        col = int((lon - crop_minlon) / (crop_maxlon - crop_minlon) * cols)
        row = int((crop_maxlat - lat) / (crop_maxlat - crop_minlat) * rows)
        col = min(max(col, 0), cols - 1)
        row = min(max(row, 0), rows - 1)
        z = local_dem[row, col]
        return float(z - base) * exaggeration if np.isfinite(z) else 0.0

    lons = np.linspace(crop_minlon, crop_maxlon, cols + 1)
    lats = np.linspace(crop_maxlat, crop_minlat, rows + 1)  # row 0 = north
    records = []
    for r in range(rows):
        for c in range(cols):
            z = local_dem[r, c]
            if not np.isfinite(z):
                continue
            records.append({
                "polygon": [
                    [lons[c], lats[r]], [lons[c + 1], lats[r]],
                    [lons[c + 1], lats[r + 1]], [lons[c], lats[r + 1]],
                ],
                "elevation": float(z - base) * exaggeration,
            })
    return records, height_at, exaggeration


def _local_window(dem_shape: tuple[int, int], bbox, lat0: float, lon0: float, radius_m: int):
    """Pixel + lon/lat bounds of the crop window around (lat0, lon0)."""
    minlon, minlat, maxlon, maxlat = bbox
    rows, cols = dem_shape
    m_per_px_lat = (maxlat - minlat) / rows * M_PER_DEG_LAT
    m_per_px_lon = (maxlon - minlon) / cols * M_PER_DEG_LAT * np.cos(np.radians(lat0))
    pad_px_r = int(np.ceil(radius_m / max(m_per_px_lat, 1))) + 2
    pad_px_c = int(np.ceil(radius_m / max(m_per_px_lon, 1))) + 2

    center_row = int((maxlat - lat0) / (maxlat - minlat) * rows)
    center_col = int((lon0 - minlon) / (maxlon - minlon) * cols)
    r0, r1 = max(center_row - pad_px_r, 0), min(center_row + pad_px_r + 1, rows)
    c0, c1 = max(center_col - pad_px_c, 0), min(center_col + pad_px_c + 1, cols)

    crop_minlon = minlon + c0 / cols * (maxlon - minlon)
    crop_maxlon = minlon + c1 / cols * (maxlon - minlon)
    crop_maxlat = maxlat - r0 / rows * (maxlat - minlat)
    crop_minlat = maxlat - r1 / rows * (maxlat - minlat)
    return (r0, r1, c0, c1), (crop_minlon, crop_minlat, crop_maxlon, crop_maxlat)


SIM_PAD_M = 5_000  # generous buffer beyond the view radius (<=800m today) for
# realistic upstream/downstream CA redistribution context, while keeping
# the simulated grid small regardless of how large the region's full
# precomputed grid is -- see _sim_crop.


def _sim_crop(dem: np.ndarray, wc_int: np.ndarray, bbox, lat: float, lon: float, region: str):
    """simulate_ponding()'s cost scales with grid size, and every request
    re-simulates from scratch -- fine for the pilot grid (182x303, ~3s),
    but the extended-coverage regions' full precomputed grids are far
    bigger (e.g. Lower Volta's 921x997 basin-wide grid takes ~60s, well
    past the frontend's 30s timeout) even though only a tiny local radius
    around (lat, lon) is ever rendered. Crops dem/wc_int to a generous
    SIM_PAD_M window first -- simulate_ponding's own domain boundary is
    already an open drain representing "a padded crop of a much larger
    real terrain" (see its docstring), so a tighter crop is consistent
    with its existing design, not a new assumption.

    Left a no-op for "pilot" so that region's already-verified flood_3d()
    behavior/numbers from this session are untouched (its full grid is
    already smaller than one SIM_PAD_M window, so cropping it would do
    nothing anyway -- skipping is just cheaper and more obviously
    behavior-preserving than relying on that)."""
    if region == "pilot":
        return dem, wc_int, bbox
    (r0, r1, c0, c1), crop_bounds = _local_window(dem.shape, bbox, lat, lon, SIM_PAD_M)
    return dem[r0:r1, c0:c1], wc_int[r0:r1, c0:c1], crop_bounds


def _drape(rings: list, height_at) -> list:
    """Adds each ring vertex's local terrain height as a 3rd (z)
    coordinate -- deck.gl's PolygonLayer extrudes getElevation upward from
    a 3D position's own z when one is given, so this seats a water/
    building polygon flush with the new terrain ground layer."""
    return [[[lon, lat, height_at(lon, lat)] for lon, lat in ring] for ring in rings]


def _water_records(local_depth: np.ndarray, crop_bounds, buildings_raw: list, height_at) -> list[dict]:
    if local_depth.size == 0:
        return []
    crop_minlon, crop_minlat, crop_maxlon, crop_maxlat = crop_bounds
    up_img = Image.fromarray(local_depth.astype(np.float32)).resize(
        (local_depth.shape[1] * UPSCALE, local_depth.shape[0] * UPSCALE), Image.Resampling.BILINEAR,
    )
    up_depth = np.array(up_img)
    transform = rio_from_bounds(crop_minlon, crop_minlat, crop_maxlon, crop_maxlat, up_depth.shape[1], up_depth.shape[0])

    if buildings_raw:
        # Zero depth under building footprints so water never renders as
        # pooling "through" an extruded wall -- a RENDERING fix only, see
        # module docstring; water is not conserved/rerouted by this step.
        footprint_mask = rasterio.features.rasterize(
            [({"type": "Polygon", "coordinates": [poly]}, 1) for poly in buildings_raw],
            out_shape=up_depth.shape, transform=transform,
            all_touched=True, fill=0, dtype=np.uint8,
        ).astype(bool)
        up_depth = np.where(footprint_mask, 0.0, up_depth)

    cat = np.zeros(up_depth.shape, dtype=np.int32)
    for i, (lo, hi, _, _) in enumerate(DEPTH_BINS, start=1):
        cat[(up_depth >= lo) & (up_depth < hi)] = i

    records = []
    for geom, val in rio_shapes(cat, mask=cat > 0, transform=transform):
        val = int(val)
        if val < 1 or val > len(DEPTH_BINS):
            continue
        _, _, elev, color = DEPTH_BINS[val - 1]
        # ALL rings, not just the outer boundary -- a water polygon that
        # wraps around a masked-out building footprint has an interior
        # ring (hole) there. deck.gl's PolygonLayer accepts
        # [outer_ring, hole_ring, ...] directly.
        records.append({"polygon": _drape(geom["coordinates"], height_at), "elevation": elev, "color": color})
    return records


HISTORICAL_WATER_COLOR = [70, 130, 200, 190]
HISTORICAL_WATER_ELEVATION = 0.3  # a small NOMINAL height purely so the extent
# reads as a filled surface in 3D -- NOT a depth estimate. MNDWI (see
# risk_engine/dam_spillage_s2_mndwi.py) only classifies wet/dry per pixel;
# there's no real depth value to show, unlike the rainfall simulation's
# DEPTH_BINS.


@lru_cache(maxsize=8)
def _load_historical_mask(event_id: str, phase: str):
    d = np.load(HISTORICAL_EVENTS[event_id]["masks_path"])
    return d[f"water_{phase}"], tuple(float(v) for v in d["bbox"])


def _historical_water_records(event_id: str, phase: str, crop_bounds, buildings_raw: list, height_at) -> list[dict]:
    """Real OBSERVED Sentinel-2 MNDWI water extent for one phase of a past
    event, cropped to this view's window and drawn as a flat, single-color
    extent -- see HISTORICAL_WATER_COLOR/_ELEVATION. Building-footprint
    masking mirrors _water_records' treatment (same rendering-only
    rationale, see module docstring)."""
    mask, mask_bbox = _load_historical_mask(event_id, phase)
    minlon, minlat, maxlon, maxlat = mask_bbox
    rows, cols = mask.shape
    mask_transform = rio_from_bounds(minlon, minlat, maxlon, maxlat, cols, rows)

    crop_minlon, crop_minlat, crop_maxlon, crop_maxlat = crop_bounds
    win = rasterio.windows.from_bounds(crop_minlon, crop_minlat, crop_maxlon, crop_maxlat, mask_transform)
    r0, r1 = max(int(np.floor(win.row_off)), 0), min(int(np.ceil(win.row_off + win.height)), rows)
    c0, c1 = max(int(np.floor(win.col_off)), 0), min(int(np.ceil(win.col_off + win.width)), cols)
    if r1 <= r0 or c1 <= c0:
        return []
    local_mask = mask[r0:r1, c0:c1]
    if local_mask.size == 0 or not local_mask.any():
        return []

    # local_mask's own true lon/lat window -- rounding r0/r1/c0/c1 to whole
    # pixels can extend slightly past the requested crop_bounds.
    local_minlon = minlon + c0 / cols * (maxlon - minlon)
    local_maxlon = minlon + c1 / cols * (maxlon - minlon)
    local_maxlat = maxlat - r0 / rows * (maxlat - minlat)
    local_minlat = maxlat - r1 / rows * (maxlat - minlat)

    # Nearest-neighbor upscale, not bilinear -- this is a hard boolean mask,
    # blending it would invent fractional "half-wet" edge pixels.
    up_img = Image.fromarray(local_mask.astype(np.uint8) * 255).resize(
        (local_mask.shape[1] * UPSCALE, local_mask.shape[0] * UPSCALE), Image.Resampling.NEAREST,
    )
    up_mask = np.array(up_img) > 0
    transform = rio_from_bounds(local_minlon, local_minlat, local_maxlon, local_maxlat, up_mask.shape[1], up_mask.shape[0])

    if buildings_raw:
        footprint_mask = rasterio.features.rasterize(
            [({"type": "Polygon", "coordinates": [poly]}, 1) for poly in buildings_raw],
            out_shape=up_mask.shape, transform=transform,
            all_touched=True, fill=0, dtype=np.uint8,
        ).astype(bool)
        up_mask = up_mask & ~footprint_mask

    records = []
    for geom, val in rio_shapes(up_mask.astype(np.uint8), mask=up_mask, transform=transform):
        if int(val) != 1:
            continue
        records.append({
            "polygon": _drape(geom["coordinates"], height_at),
            "elevation": HISTORICAL_WATER_ELEVATION,
            "color": HISTORICAL_WATER_COLOR,
        })
    return records


@router.get("/historical-events")
def flood_3d_historical_events():
    return {
        "events": [
            {"id": eid, "name": info["name"], "lon": info["lon"], "lat": info["lat"],
             "phases": info["phases"], "dates": info["dates"]}
            for eid, info in HISTORICAL_EVENTS.items()
        ],
    }


@router.get("/garid-sites")
def flood_3d_garid_sites():
    """Empty list (not a 404) if garid_sites_risk_crossref.py hasn't been
    run yet -- same non-fatal-if-missing contract as BUILDINGS_INDEX_PATH
    above, so a backend that's never seen that script still serves this
    route cleanly and the frontend's site picker just stays empty."""
    if not GARID_SITES_PATH.exists():
        return {"sites": []}
    data = json.loads(GARID_SITES_PATH.read_text())
    return {
        "sites": [
            {
                "name": s["name"], "category": s["category"],
                "lon": s["lon"], "lat": s["lat"],
                "score": s["score"], "level": s["level"],
            }
            for s in data["sites"]
        ],
    }


@router.get("")
def flood_3d(
    lat: float, lon: float, radius_m: int = 500, rainfall_mm: float = 60.0,
    event: str | None = None, phase: str | None = None,
):
    historical = event is not None and phase is not None and event in HISTORICAL_EVENTS

    region = route_engine.pick_region(lon, lat)
    dem, wc_int, bbox = geo_data.inundation_inputs(region)
    bbox = tuple(float(v) for v in bbox)
    if not historical:
        # _sim_crop's 5km window exists only to bound simulate_ponding()'s
        # cost -- historical mode never calls it, so skipping this keeps
        # the FULL regional dem/bbox available and lets radius_m go well
        # past 5km without being clipped to an unrelated, smaller window.
        dem, wc_int, bbox = _sim_crop(dem, wc_int, bbox, lat, lon, region)
    G = route_engine.load_graph(region)

    m_per_deg_lon = M_PER_DEG_LAT * np.cos(np.radians(lat))
    dlat = radius_m / M_PER_DEG_LAT
    dlon = radius_m / m_per_deg_lon
    minlon, minlat, maxlon, maxlat = lon - dlon, lat - dlat, lon + dlon, lat + dlat

    if historical:
        # No simulate_ponding() needed -- real cost savings, not just a
        # different water source -- the historical mask is already computed.
        buildings_raw = _fetch_local_buildings(lat, lon, radius_m)
    else:
        with ThreadPoolExecutor(max_workers=2) as pool:
            buildings_future = pool.submit(_fetch_local_buildings, lat, lon, radius_m)
            depth_future = pool.submit(simulate_ponding, dem, wc_int, rainfall_mm=rainfall_mm, iterations=ITERATIONS)
            buildings_raw = buildings_future.result()
            depth_full = depth_future.result()

    (r0, r1, c0, c1), crop_bounds = _local_window(dem.shape, bbox, lat, lon, radius_m)
    terrain, height_at, exaggeration = _local_terrain(dem[r0:r1, c0:c1], crop_bounds)

    if historical:
        water = _historical_water_records(event, phase, crop_bounds, buildings_raw, height_at)
    else:
        water = _water_records(depth_full[r0:r1, c0:c1], crop_bounds, buildings_raw, height_at)

    response = {
        "bounds": {"minlon": minlon, "minlat": minlat, "maxlon": maxlon, "maxlat": maxlat},
        "coverage": region,
        "water_source": "historical_event" if historical else "simulated",
        "terrain": terrain,
        "terrain_exaggeration": round(exaggeration, 2),
        "buildings": _building_records(buildings_raw, lat, height_at),
        "roads": _road_records(G, minlon, minlat, maxlon, maxlat, height_at),
        "water": water,
        "n_buildings": len(buildings_raw),
    }
    if historical:
        response["event_phase_date"] = HISTORICAL_EVENTS[event]["dates"][phase]
    return response


@router.get("/frames")
def flood_3d_frames(lat: float, lon: float, radius_m: int = 500, rainfall_mm: float = 60.0, n_frames: int = 18):
    """The "Play rise" animation -- same CA model, same cropping/upscaling/
    building-mask treatment as the main endpoint, but ~n_frames snapshots
    along the way instead of only the converged end state. Still just the
    CA's own iteration order, not a physically timed animation (see
    inundation_model.simulate_ponding_frames's docstring). Buildings are
    cached (_fetch_local_buildings) so replaying the same location doesn't
    re-hit Overpass."""
    region = route_engine.pick_region(lon, lat)
    dem, wc_int, bbox = geo_data.inundation_inputs(region)
    bbox = tuple(float(v) for v in bbox)
    dem, wc_int, bbox = _sim_crop(dem, wc_int, bbox, lat, lon, region)

    buildings_raw = _fetch_local_buildings(lat, lon, radius_m)
    depth_frames = simulate_ponding_frames(dem, wc_int, rainfall_mm=rainfall_mm, iterations=ITERATIONS, n_frames=n_frames)

    (r0, r1, c0, c1), crop_bounds = _local_window(dem.shape, bbox, lat, lon, radius_m)
    _, height_at, _ = _local_terrain(dem[r0:r1, c0:c1], crop_bounds)
    frames = [_water_records(f[r0:r1, c0:c1], crop_bounds, buildings_raw, height_at) for f in depth_frames]
    return {"frames": frames}
