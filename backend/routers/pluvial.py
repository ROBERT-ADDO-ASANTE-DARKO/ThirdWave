"""
routers/pluvial.py — Pluvial Flood (Inundation) Simulator. Citizen-
facing read, no officer key needed -- same tier as /scenario-simulator
(a transparent proxy computation over already-public terrain/land-cover
data, not an internal workflow).

NOT a hydraulic model (HEC-RAS/SWMM/LISFLOOD-FP) -- see
inundation_model.py's module docstring for why (no drain/culvert
capacity, channel cross-section, or calibrated roughness data for the
pilot district; the 30m DEM is too coarse for trustworthy street-scale
hydraulics). This is rainfall x land-cover runoff coefficient,
redistributed downhill with a cellular-automaton diffusion step over
the same Copernicus DEM used everywhere else in this project -- a
fast, transparent, honestly-caveated proxy, not an engineering-grade
simulation.

Computed live per request (~2s for 250 iterations over the 182x303
pilot grid, measured) rather than precomputed, since rainfall_mm is a
continuous slider input with no fixed set of scenarios to precompute
-- same reasoning scenario.py's what-if math has, just expensive enough
here to be worth stating.
"""

import base64
from io import BytesIO

from fastapi import APIRouter
from PIL import Image

import geo_data
from inundation_model import depth_to_rgba, simulate_ponding

router = APIRouter(prefix="/pluvial-simulator", tags=["pluvial-simulator"])

ITERATIONS = 250


def _latlon_to_pixel(lat: float, lon: float, bbox, shape: tuple[int, int]) -> tuple[int, int]:
    minlon, minlat, maxlon, maxlat = bbox
    rows, cols = shape
    row = int((maxlat - lat) / (maxlat - minlat) * rows)
    col = int((lon - minlon) / (maxlon - minlon) * cols)
    row = min(max(row, 0), rows - 1)
    col = min(max(col, 0), cols - 1)
    return row, col


@router.get("")
def simulate(rainfall_mm: float = 60.0, lat: float | None = None, lon: float | None = None):
    dem, wc_int, bbox = geo_data.inundation_inputs()
    depth = simulate_ponding(dem, wc_int, rainfall_mm=rainfall_mm, iterations=ITERATIONS)
    rgba = depth_to_rgba(depth)

    buf = BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")
    image_data_uri = f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}"

    point = None
    if lat is not None and lon is not None:
        row, col = _latlon_to_pixel(lat, lon, bbox, depth.shape)
        point = {"depth_m": round(float(depth[row, col]), 3), "elevation_m": round(float(dem[row, col]), 1)}

    minlon, minlat, maxlon, maxlat = (float(v) for v in bbox)
    return {
        "bounds": [[minlat, minlon], [maxlat, maxlon]],
        "image_data_uri": image_data_uri,
        "area_gt_2cm_pct": round(float((depth > 0.02).mean() * 100), 1),
        "max_depth_m": round(float(depth.max()), 2),
        "point": point,
    }
