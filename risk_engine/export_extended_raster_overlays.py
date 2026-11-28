"""
export_extended_raster_overlays.py — Raster evidence-layer overlays
(SAR water occurrence, DEM elevation, ESA WorldCover) for District
Vulnerability's Extended coverage scope.

Extended coverage splits into 3 geographically disjoint clusters (see
extended_coverage.py's find_clusters(): the 8-district western block
including the original pilot + Ga South, Ashaiman/Tema ~10-15km east,
and Ayawaso West standing alone) -- each needs its own live Planetary
Computer fetch and its own bbox, unlike the pilot/Lower Volta overlays
(export_raster_overlays.py), which are each a single contiguous area.

Each cluster's 3 PNGs go in their own subdirectory (cluster_0/,
cluster_1/, cluster_2/) since export_raster_overlays.py's export_*
functions always write fixed filenames -- without subdirectories,
clusters would overwrite each other's PNGs. One manifest.json ties them
together with a tiles[] list (same shape export_raster_overlays.py
produces, just with >1 entry) so the frontend renders all 3 with one
code path.

Usage
─────
    python3 export_extended_raster_overlays.py
    python3 export_extended_raster_overlays.py --scenes 20
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import geopandas as gpd
from shapely.ops import unary_union

import pystac_client
import planetary_computer

from export_raster_overlays import export_dem_overlay, export_sar_overlay, export_worldcover_overlay
from extended_coverage import ASSEMBLIES_PATH, find_clusters
from geospatial_vulnerability import PIXEL_DEG, _grid_shape, fetch_pilot_rasters

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

HERE = Path(__file__).parent
OUT_DIR = HERE / "data" / "overlays_extended"


def run(max_scenes: int = 40, out_dir: Path = OUT_DIR) -> dict:
    gdf = gpd.read_file(ASSEMBLIES_PATH)
    clusters = find_clusters(gdf)
    log.info("Districts: %d, split into %d cluster(s)", len(gdf), len(clusters))

    catalog = pystac_client.Client.open(
        "https://planetarycomputer.microsoft.com/api/stac/v1",
        modifier=planetary_computer.sign_inplace,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    tiles = []
    scenes_used_overall = 0
    for ci, comp in enumerate(clusters):
        cluster_gdf = gdf.iloc[comp].reset_index(drop=True)
        names = list(cluster_gdf["name"])
        log.info("=== Cluster %d: %s ===", ci, ", ".join(names))

        boundary_geom = unary_union(cluster_gdf.geometry)
        minlon, minlat, maxlon, maxlat = boundary_geom.bounds
        pad = 0.01
        bbox = (minlon - pad, minlat - pad, maxlon + pad, maxlat + pad)
        shape_ = _grid_shape(bbox, PIXEL_DEG)
        log.info("Cluster %d bbox: %s, raster %dx%d", ci, bbox, shape_[0], shape_[1])

        water_occ, elev, wc_int, scenes_used = fetch_pilot_rasters(bbox, shape_, catalog, max_scenes)
        scenes_used_overall = max(scenes_used_overall, scenes_used)

        cluster_dir = out_dir / f"cluster_{ci}"
        cluster_dir.mkdir(parents=True, exist_ok=True)
        sar_meta = export_sar_overlay(water_occ, cluster_dir)
        dem_meta = export_dem_overlay(elev, cluster_dir)
        wc_meta = export_worldcover_overlay(wc_int, cluster_dir)

        tiles.append({
            "bounds": [[bbox[1], bbox[0]], [bbox[3], bbox[2]]],
            "districts": names,
            "layers": {
                "sar_water_occurrence": {"file": f"cluster_{ci}/sar_water_occurrence.png", **sar_meta},
                "dem_elevation": {"file": f"cluster_{ci}/dem_elevation.png", **dem_meta},
                "worldcover": {"file": f"cluster_{ci}/worldcover.png", **wc_meta},
            },
        })

    manifest = {"scenes_used": scenes_used_overall, "tiles": tiles}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    log.info("Saved -> %s (%d tiles)", out_dir / "manifest.json", len(tiles))
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export raw geospatial layers as map overlay PNGs for Extended coverage")
    parser.add_argument("--scenes", type=int, default=40, help="Max S1 scenes to process per cluster (default 40)")
    args = parser.parse_args()
    run(max_scenes=args.scenes)
