"""
precompute_inundation_inputs.py — One-time fetch of the DEM + WorldCover
rasters needed by the pluvial inundation approximation (see
streamlit_app/inundation_model.py / backend/inundation_model.py), saved as
a compact .npz per region so neither the Streamlit app nor the FastAPI
backend ever needs live Planetary Computer/GEM-15 access per request.

Deliberately does NOT fetch Sentinel-1 (fetch_pilot_rasters() always does,
since it's shared with geospatial_vulnerability.py's scoring pipeline) --
the inundation approximation only needs terrain (DEM) and surface type
(WorldCover, for a runoff coefficient), so this calls the DEM/WorldCover
readers directly and skips the slow SAR fetch entirely.

Elevation source is GEM-15 v1.1's bare-earth DTM (same swap already made
to geospatial_vulnerability.py, and for the same reason: Copernicus
GLO-30 is a DSM -- building roofs and vegetation canopy are not removed,
only water bodies are hydro-flattened -- which is the wrong surface for
"will this ground be underwater." Confirmed via dsm_vs_dtm_check.py.

Also applies odaw_channel_burn.py's hydro-enforcement step (that module's
burn_channel() is bbox-parameterized, not Odaw/pilot-specific despite the
name): this grid's ~100m resolution is still too coarse/smooth to show
mapped drains/rivers as a channel on their own, so the CA proxy would
otherwise spread rain as uniform sheet flow instead of collecting it along
the real drainage network. Burning OSM waterway geometry into the DEM
(lower by BURN_DEPTH_M) fixes that -- a coarse correction to the existing
proxy, not a claim of survey-grade channel geometry. The saved "dem" key is
the BURNED version (every consumer gets the improved routing automatically);
"dem_unburned" and "channel_mask" are kept alongside for diagnostics/
comparison.

Covers the pilot district AND the three extended-coverage regions
(Ayawaso West, La-Nkwantanang-Madina, Lower Volta basin) that
backend/route_engine.py's pick_region()/GRAPH_PATHS already serve road
graphs for -- same boundary files, same bbox/pad/PIXEL_DEG convention
madina_vulnerability.py and lower_volta_coverage.py already use for their
own (SAR-inclusive) vulnerability scoring over these exact regions, which
already proved this raster size/fetch is feasible at Lower Volta's full
7-district scale. Pilot's own output path/content is unchanged from
before this generalization -- no regression to existing consumers.

Usage
─────
    python3 precompute_inundation_inputs.py                  # all 4 regions
    python3 precompute_inundation_inputs.py --region madina   # just one
"""

from __future__ import annotations

import argparse
import logging
import warnings
from pathlib import Path

import numpy as np
import geopandas as gpd

import pystac_client
import planetary_computer

from geospatial_vulnerability import (
    PILOT_BOUNDARY, PIXEL_DEG, _grid_shape, _make_transform, _read_gem15_window, _read_worldcover,
)
from odaw_channel_burn import burn_channel

warnings.filterwarnings("ignore")
logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

HERE = Path(__file__).parent
OUTPUT = HERE / "data" / "inundation_inputs.npz"

REGIONS = {
    "pilot": (PILOT_BOUNDARY, OUTPUT),
    "ayawaso_west": (HERE / "data" / "ayawaso_west_district_boundary.geojson",
                      HERE / "data" / "inundation_inputs_ayawaso_west.npz"),
    "madina": (HERE / "data" / "madina_district_boundary.geojson",
               HERE / "data" / "inundation_inputs_madina.npz"),
    "lower_volta": (HERE / "data" / "lower_volta_district_boundary.geojson",
                    HERE / "data" / "inundation_inputs_lower_volta.npz"),
}


def build(region: str, boundary_path: Path, output_path: Path, catalog):
    bounds_gdf = gpd.read_file(boundary_path)
    minlon, minlat, maxlon, maxlat = bounds_gdf.total_bounds
    pad = 0.01
    bbox = (minlon - pad, minlat - pad, maxlon + pad, maxlat + pad)
    shape = _grid_shape(bbox, PIXEL_DEG)
    log.info("[%s] Analysis grid: %d rows x %d cols, bbox=%s", region, shape[0], shape[1], bbox)

    transform = _make_transform(bbox, shape)
    log.info("[%s] Fetching GEM-15 v1.1 DTM ...", region)
    elev = _read_gem15_window(bbox, shape, transform)
    log.info("[%s] Elevation range: %.1f - %.1f m", region, float(np.nanmin(elev)), float(np.nanmax(elev)))

    log.info("[%s] Fetching ESA WorldCover 2021 ...", region)
    worldcover = _read_worldcover(catalog, bbox, shape)
    wc_int = worldcover.astype(np.uint8)

    log.info("[%s] Burning mapped waterway network into the DEM ...", region)
    dem_burned, mask = burn_channel(elev, bbox, transform)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        output_path,
        dem=dem_burned.astype(np.float32),
        dem_unburned=elev.astype(np.float32),
        channel_mask=mask,
        worldcover=wc_int,
        bbox=np.array(bbox, dtype=np.float64),
    )
    log.info("[%s] Saved -> %s", region, output_path)


def run(region: str | None = None):
    catalog = pystac_client.Client.open(
        "https://planetarycomputer.microsoft.com/api/stac/v1",
        modifier=planetary_computer.sign_inplace,
    )
    targets = [region] if region else list(REGIONS)
    for r in targets:
        boundary_path, output_path = REGIONS[r]
        build(r, boundary_path, output_path, catalog)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Precompute DEM+WorldCover inundation inputs")
    parser.add_argument("--region", choices=list(REGIONS), default=None, help="Build just one region (default: all)")
    args = parser.parse_args()
    run(region=args.region)
