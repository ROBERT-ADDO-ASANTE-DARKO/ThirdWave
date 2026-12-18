"""
build_local_buildings_index.py -- one-time preprocessing: extract OSM
building footprints for every area the live 3D Flood View can ever serve
(backend/routers/flood3d.py, via route_engine.py's pick_region(): pilot,
lower_volta, ayawaso_west, madina) from the local Geofabrik Ghana extract
(risk_engine/cache/ghana-latest.osm.pbf -- see gem15_3d_terrain_plot.py's
GHANA_EXTRACT_PATH comment for the download command), and save as a single
GeoParquet the backend loads once at startup and queries in memory.

Why this exists: pyrosm's OSM(bounding_box=...) does a scanning read of
the PBF for every new bbox -- fine for gem15_3d_terrain_plot.py's one-off
static renders, but far too slow/unpredictable for a live request (a bbox
not already warm in the OS page cache took over two minutes in testing,
well past the frontend's 30s timeout -- confirmed live, see git history
around the "too slow live" revert commit). Pre-extracting once and
querying an in-memory spatial index per request instead keeps every live
request fast regardless of cache state.

Usage
-----
    python3 build_local_buildings_index.py
"""

from __future__ import annotations

import logging
from pathlib import Path

import geopandas as gpd
from pyrosm import OSM

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

HERE = Path(__file__).parent
EXTRACT_PATH = HERE / "cache" / "ghana-latest.osm.pbf"
OUT_PATH = HERE / "cache" / "ghana_buildings_coverage.parquet"
DATA_DIR = HERE / "data"

# Union of the 4 live-served regions' own bboxes (pilot's own extent is
# gem15_3d_terrain_plot.py's PILOT_BBOX; the other 3 are
# backend/route_engine.py's BOUNDARY_PATHS geojsons' own total_bounds) --
# a single rectangle is a looser fit than the real polygons (pulls in some
# area between/around them too) but that's fine for a one-time extraction,
# and much simpler than extracting+unioning 4 separate pyrosm queries.
PILOT_BBOX = (-0.437612, 5.459727, -0.165360, 5.623871)
REGION_BOUNDARIES = {
    "lower_volta": DATA_DIR / "lower_volta_district_boundary.geojson",
    "ayawaso_west": DATA_DIR / "ayawaso_west_district_boundary.geojson",
    "madina": DATA_DIR / "madina_district_boundary.geojson",
}


def _coverage_bbox():
    minlon, minlat, maxlon, maxlat = PILOT_BBOX
    for name, path in REGION_BOUNDARIES.items():
        b = gpd.read_file(path).total_bounds
        minlon, minlat = min(minlon, b[0]), min(minlat, b[1])
        maxlon, maxlat = max(maxlon, b[2]), max(maxlat, b[3])
        log.info("%s bounds: %s", name, b)
    return minlon, minlat, maxlon, maxlat


def main():
    bbox = _coverage_bbox()
    log.info("coverage bbox (union of all 4 regions): %s", bbox)
    osm = OSM(str(EXTRACT_PATH), bounding_box=list(bbox))
    gdf = osm.get_buildings()
    log.info("extracted %d buildings", len(gdf))
    # Keep only geometry -- the live fetch path only needs footprint
    # coordinates, and dropping tags/metadata keeps the file/memory
    # footprint smaller.
    gdf = gdf[["geometry"]].reset_index(drop=True)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    gdf.to_parquet(OUT_PATH)
    log.info("saved -> %s (%d buildings)", OUT_PATH, len(gdf))


if __name__ == "__main__":
    main()
