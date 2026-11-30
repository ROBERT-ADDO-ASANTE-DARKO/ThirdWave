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
  - Ground is a FLAT reference plane -- no terrain mesh/TerrainLayer
    source exists for this, so only building height and water depth are
    real relative extrusions.
  - Building heights are NOT real data (OSM rarely tags building height
    in Accra) -- each is a rough footprint-size estimate, not survey data.
  - Water depth uses TRUE scale, no vertical exaggeration.
  - Water is hidden under building footprints as a RENDERING fix only --
    the CA simulation has no building obstacles, so this does not
    reroute that water; treat footprint edges as a rendering cutoff, not
    a true flood boundary.

Pilot scope only, same as inundation_inputs()/the Pluvial Simulator --
no DEM/WorldCover grid exists outside the pilot bbox for this.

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


def _building_records(buildings: list[list[list[float]]], lat0: float) -> list[dict]:
    records = []
    for coords in buildings:
        area = _footprint_area_m2(coords, lat0)
        height = float(np.clip(np.sqrt(max(area, 1.0)) * 0.5, 4.0, 16.0))
        records.append({"polygon": coords, "elevation": height})
    return records


def _road_records(G, minlon: float, minlat: float, maxlon: float, maxlat: float) -> list[dict]:
    paths = []
    for u, v in G.edges():
        x1, y1 = G.nodes[u]["x"], G.nodes[u]["y"]
        x2, y2 = G.nodes[v]["x"], G.nodes[v]["y"]
        if minlon <= (x1 + x2) / 2 <= maxlon and minlat <= (y1 + y2) / 2 <= maxlat:
            paths.append({"path": [[x1, y1], [x2, y2]]})
    return paths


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


def _water_records(local_depth: np.ndarray, crop_bounds, buildings_raw: list) -> list[dict]:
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
        records.append({"polygon": geom["coordinates"], "elevation": elev, "color": color})
    return records


@router.get("")
def flood_3d(lat: float, lon: float, radius_m: int = 500, rainfall_mm: float = 60.0):
    dem, wc_int, bbox = geo_data.inundation_inputs()
    bbox = tuple(float(v) for v in bbox)
    G = route_engine.load_graph("pilot")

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

    return {
        "bounds": {"minlon": minlon, "minlat": minlat, "maxlon": maxlon, "maxlat": maxlat},
        "buildings": _building_records(buildings_raw, lat),
        "roads": _road_records(G, minlon, minlat, maxlon, maxlat),
        "water": _water_records(local_depth, crop_bounds, buildings_raw),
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
    dem, wc_int, bbox = geo_data.inundation_inputs()
    bbox = tuple(float(v) for v in bbox)

    buildings_raw = _fetch_local_buildings(lat, lon, radius_m)
    depth_frames = simulate_ponding_frames(dem, wc_int, rainfall_mm=rainfall_mm, iterations=ITERATIONS, n_frames=n_frames)

    (r0, r1, c0, c1), crop_bounds = _local_window(dem.shape, bbox, lat, lon, radius_m)
    frames = [_water_records(f[r0:r1, c0:c1], crop_bounds, buildings_raw) for f in depth_frames]
    return {"frames": frames}
