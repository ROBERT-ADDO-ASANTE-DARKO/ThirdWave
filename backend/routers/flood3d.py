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
    relative to the new ground. Ground relief is vertically exaggerated
    (TERRAIN_VERTICAL_EXAGGERATION, currently 2.5x) so it reads at this
    view's close-up ~500-800m radius -- building height and water depth
    are NOT exaggerated, see below.
  - Building heights are NOT real data (OSM rarely tags building height
    in Accra) -- each is a rough footprint-size estimate, not survey data.
  - Water depth uses TRUE scale, no vertical exaggeration.
  - Water is hidden under building footprints as a RENDERING fix only --
    the CA simulation has no building obstacles, so this does not
    reroute that water; treat footprint edges as a rendering cutoff, not
    a true flood boundary.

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

Building-fetch (Overpass) and the CA simulation are independent (one
network-bound, one CPU-bound) and run concurrently rather than
sequentially -- same "don't let independent slow calls sum" fix as
road_closure_score.py's rainfall-prefetch concurrency.
"""

from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import numpy as np
import rasterio.features
import requests
from fastapi import APIRouter
from PIL import Image
from rasterio.features import shapes as rio_shapes
from rasterio.transform import from_bounds as rio_from_bounds

import geo_data
import route_engine
from inundation_model import simulate_ponding, simulate_ponding_frames

router = APIRouter(prefix="/flood-3d", tags=["flood-3d"])

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
ITERATIONS = 250
UPSCALE = 8
M_PER_DEG_LAT = 111_320.0

# (lower_m, upper_m, representative_elevation_m, color_rgba)
DEPTH_BINS = [
    (0.02, 0.15, 0.10, [130, 190, 230, 160]),
    (0.15, 0.40, 0.28, [50, 110, 200, 190]),
    (0.40, 999.0, 0.55, [90, 30, 160, 220]),
]


@lru_cache(maxsize=64)
def _fetch_local_buildings(lat: float, lon: float, radius_m: int) -> list[list[list[float]]]:
    query = f'[out:json][timeout:30];way["building"](around:{radius_m},{lat},{lon});out geom;'
    headers = {"User-Agent": "ThirdWave-backend/1.0"}
    try:
        resp = requests.post(OVERPASS_URL, data=query, headers=headers, timeout=45)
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


TERRAIN_VERTICAL_EXAGGERATION = 2.5  # applied to GROUND relief only -- building
# height and water depth stay true scale (see module docstring); real relief
# at this view's ~500-800m radius is tens of meters at most, which reads as
# nearly flat against a fixed camera pitch without some exaggeration.


def _local_terrain(local_dem: np.ndarray, crop_bounds):
    """Small flat-topped quads at the (bare-earth GEM-15) DEM's native
    ~100m grid, giving the 3D scene's ground real relief instead of a flat
    plane. Elevation is baselined to this crop window's own minimum (so it
    reads the same way building/water elevation already does -- height
    above local ground, not an absolute datum) and scaled by
    TERRAIN_VERTICAL_EXAGGERATION.

    Also returns height_at(lon, lat): a nearest-cell lookup in that same
    baselined-and-exaggerated frame, used to drape buildings/roads/water
    onto this ground (their own `elevation`/depth is added ON TOP of this
    and stays true scale, unchanged)."""
    if local_dem.size == 0 or not np.isfinite(local_dem).any():
        return [], (lambda lon, lat: 0.0)

    crop_minlon, crop_minlat, crop_maxlon, crop_maxlat = crop_bounds
    rows, cols = local_dem.shape
    base = float(np.nanmin(local_dem))

    def height_at(lon: float, lat: float) -> float:
        col = int((lon - crop_minlon) / (crop_maxlon - crop_minlon) * cols)
        row = int((crop_maxlat - lat) / (crop_maxlat - crop_minlat) * rows)
        col = min(max(col, 0), cols - 1)
        row = min(max(row, 0), rows - 1)
        z = local_dem[row, col]
        return float(z - base) * TERRAIN_VERTICAL_EXAGGERATION if np.isfinite(z) else 0.0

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
                "elevation": float(z - base) * TERRAIN_VERTICAL_EXAGGERATION,
            })
    return records, height_at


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


@router.get("")
def flood_3d(lat: float, lon: float, radius_m: int = 500, rainfall_mm: float = 60.0):
    region = route_engine.pick_region(lon, lat)
    dem, wc_int, bbox = geo_data.inundation_inputs(region)
    bbox = tuple(float(v) for v in bbox)
    dem, wc_int, bbox = _sim_crop(dem, wc_int, bbox, lat, lon, region)
    G = route_engine.load_graph(region)

    m_per_deg_lon = M_PER_DEG_LAT * np.cos(np.radians(lat))
    dlat = radius_m / M_PER_DEG_LAT
    dlon = radius_m / m_per_deg_lon
    minlon, minlat, maxlon, maxlat = lon - dlon, lat - dlat, lon + dlon, lat + dlat

    with ThreadPoolExecutor(max_workers=2) as pool:
        buildings_future = pool.submit(_fetch_local_buildings, lat, lon, radius_m)
        depth_future = pool.submit(simulate_ponding, dem, wc_int, rainfall_mm=rainfall_mm, iterations=ITERATIONS)
        buildings_raw = buildings_future.result()
        depth_full = depth_future.result()

    (r0, r1, c0, c1), crop_bounds = _local_window(dem.shape, bbox, lat, lon, radius_m)
    local_depth = depth_full[r0:r1, c0:c1]
    terrain, height_at = _local_terrain(dem[r0:r1, c0:c1], crop_bounds)

    return {
        "bounds": {"minlon": minlon, "minlat": minlat, "maxlon": maxlon, "maxlat": maxlat},
        "coverage": region,
        "terrain": terrain,
        "buildings": _building_records(buildings_raw, lat, height_at),
        "roads": _road_records(G, minlon, minlat, maxlon, maxlat, height_at),
        "water": _water_records(local_depth, crop_bounds, buildings_raw, height_at),
        "n_buildings": len(buildings_raw),
    }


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
    _, height_at = _local_terrain(dem[r0:r1, c0:c1], crop_bounds)
    frames = [_water_records(f[r0:r1, c0:c1], crop_bounds, buildings_raw, height_at) for f in depth_frames]
    return {"frames": frames}
