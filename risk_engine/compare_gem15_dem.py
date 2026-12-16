"""
compare_gem15_dem.py — one-off comparison of Google's GEM-15 v1.1 DTM
(15m, https://developers.google.com/earth-engine/datasets/catalog/
projects_climate-and-sustainability_assets_gem-15_v1_1) against the
Copernicus DEM GLO-30 (30m) this project's actual scoring pipeline uses
(geospatial_vulnerability.py's _read_dem_window). Not wired into the
production pipeline -- this only answers "would swapping the DEM source
change anything", using the exact same two metrics score_geometry()
derives from elevation (low_elev_frac_pct, weighted into the composite
score, and median_elev_m, reported only).

GEM-15 is distributed as per-1x1-degree-cell COGs in local UTM, no Earth
Engine auth needed -- the pilot district (Accra) sits entirely inside one
tile, gem-15_v1.1.0/p0_m10/wm1s5/dtm/zall/mosaic.tif (bbox lon -1..0,
lat 5..6, EPSG:32630), found via the dataset's public STAC catalog at
https://storage.googleapis.com/climate-and-sustainability/gem-15_v1.1.0/stac/catalog.json.
GDAL/rasterio read it directly over HTTPS; no download needed.

Usage
─────
    python3 compare_gem15_dem.py
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
import geopandas as gpd
import rasterio
import rasterio.warp
import pystac_client
import planetary_computer

from geospatial_vulnerability import (
    _grid_shape, _make_transform, _zone_mask, _read_dem_window,
    PIXEL_DEG, PILOT_BOUNDARY, PILOT_ZONES,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

HERE = Path(__file__).parent
OUTPUT = HERE / "data" / "gem15_vs_copernicus_comparison.json"

GEM15_DTM_URL = (
    "https://storage.googleapis.com/climate-and-sustainability/"
    "gem-15_v1.1.0/p0_m10/wm1s5/dtm/zall/mosaic.tif"
)

# June 3 2015 Circle disaster -- risk_grid.py's own validation point
# ("3x lower elevation" than its containing assembly). Geocoded via this
# project's own geo_data.geocode_address('Kwame Nkrumah Circle').
CIRCLE_LAT, CIRCLE_LON = 5.5694954, -0.2157619


def _read_gem15_window(bbox, out_shape, transform):
    """Reprojects the GEM-15 DTM COG (native UTM30N) onto the same
    EPSG:4326 grid _read_dem_window() builds for Copernicus, so the two
    are directly, pixel-for-pixel comparable."""
    minlon, minlat, maxlon, maxlat = bbox
    dst = np.full(out_shape, np.nan, dtype=np.float32)
    with rasterio.open(GEM15_DTM_URL) as src:
        rasterio.warp.reproject(
            source=rasterio.band(src, 1),
            destination=dst,
            src_transform=src.transform, src_crs=src.crs, src_nodata=src.nodata,
            dst_transform=transform, dst_crs="EPSG:4326", dst_nodata=np.nan,
            resampling=rasterio.warp.Resampling.bilinear,
        )
    return dst


def _stats(elev_vals: np.ndarray) -> dict:
    """Independent per-source stats -- each source's own nodata dropped on
    its own, so the two stats below can be computed over DIFFERENT pixel
    populations within the same zone. Kept only as the "naive" baseline to
    show what the consistent-mask fix below corrects."""
    valid = elev_vals[np.isfinite(elev_vals)]
    nodata_frac = 1 - len(valid) / len(elev_vals) if len(elev_vals) else 1.0
    if len(valid) == 0:
        return {"low_elev_frac_pct": None, "median_elev_m": None, "nodata_pct": round(nodata_frac * 100, 1)}
    return {
        "low_elev_frac_pct": round(float(np.mean(valid <= 5.0)) * 100, 2),
        "median_elev_m": round(float(np.median(valid)), 1),
        "nodata_pct": round(nodata_frac * 100, 1),
    }


def _consistent_stats(cop_zone: np.ndarray, gem_zone: np.ndarray) -> tuple[dict, dict, float]:
    """Both sources' stats computed over the SAME pixel subset (valid in
    both) -- fixes the Weija Gbawe bias where dropping only GEM-15's
    water-masked nodata left Copernicus averaging over strictly more
    (lower-lying, water-adjacent) pixels than GEM-15, skewing the two
    medians apart for a reason that had nothing to do with the DEMs
    actually disagreeing. Returns (cop_stats, gem_stats, common_nodata_pct)."""
    common = np.isfinite(cop_zone) & np.isfinite(gem_zone)
    common_nodata_pct = round(100 * (1 - common.sum() / len(cop_zone)), 1) if len(cop_zone) else 100.0
    if common.sum() == 0:
        empty = {"low_elev_frac_pct": None, "median_elev_m": None, "nodata_pct": common_nodata_pct}
        return empty, dict(empty), common_nodata_pct
    cop_vals, gem_vals = cop_zone[common], gem_zone[common]
    cop_stats = {"low_elev_frac_pct": round(float(np.mean(cop_vals <= 5.0)) * 100, 2),
                 "median_elev_m": round(float(np.median(cop_vals)), 1), "nodata_pct": common_nodata_pct}
    gem_stats = {"low_elev_frac_pct": round(float(np.mean(gem_vals <= 5.0)) * 100, 2),
                 "median_elev_m": round(float(np.median(gem_vals)), 1), "nodata_pct": common_nodata_pct}
    return cop_stats, gem_stats, common_nodata_pct


def main():
    gdf = gpd.read_file(PILOT_ZONES)
    bounds_gdf = gpd.read_file(PILOT_BOUNDARY)
    minlon, minlat, maxlon, maxlat = bounds_gdf.total_bounds
    pad = 0.01
    bbox = (minlon - pad, minlat - pad, maxlon + pad, maxlat + pad)
    shape = _grid_shape(bbox, PIXEL_DEG)
    transform = _make_transform(bbox, shape)
    log.info("Pilot bbox %s, grid %d x %d (~%.0fm pixels)", bbox, *shape, PIXEL_DEG * 111_000)

    catalog = pystac_client.Client.open(
        "https://planetarycomputer.microsoft.com/api/stac/v1",
        modifier=planetary_computer.sign_inplace,
    )
    log.info("Fetching Copernicus DEM GLO-30 ...")
    cop = _read_dem_window(catalog, bbox, shape)

    log.info("Fetching GEM-15 DTM (15m) ...")
    gem = _read_gem15_window(bbox, shape, transform)

    both_valid = np.isfinite(cop) & np.isfinite(gem)
    diff = gem[both_valid] - cop[both_valid]

    results = {}
    for _, row in gdf.iterrows():
        name = str(row["name"])
        zmask = _zone_mask(row["geometry"], transform, shape)
        if zmask.sum() == 0:
            continue
        cop_zone, gem_zone = cop[zmask], gem[zmask]
        naive_cop, naive_gem = _stats(cop_zone), _stats(gem_zone)
        fixed_cop, fixed_gem, common_nodata_pct = _consistent_stats(cop_zone, gem_zone)
        results[name] = {
            "naive_independent_nodata": {"copernicus_glo30": naive_cop, "gem15_v1_1": naive_gem},
            "consistent_nodata_mask": {"copernicus_glo30": fixed_cop, "gem15_v1_1": fixed_gem,
                                        "common_nodata_pct": common_nodata_pct},
        }
        log.info(
            "  %-30s  [naive]  Cop: elev<=5m=%s%% median=%sm  |  GEM-15: elev<=5m=%s%% median=%sm (nodata %s%%)",
            name, naive_cop["low_elev_frac_pct"], naive_cop["median_elev_m"],
            naive_gem["low_elev_frac_pct"], naive_gem["median_elev_m"], naive_gem["nodata_pct"],
        )
        log.info(
            "  %-30s  [fixed]  Cop: elev<=5m=%s%% median=%sm  |  GEM-15: elev<=5m=%s%% median=%sm (common nodata %s%%)",
            name, fixed_cop["low_elev_frac_pct"], fixed_cop["median_elev_m"],
            fixed_gem["low_elev_frac_pct"], fixed_gem["median_elev_m"], common_nodata_pct,
        )

    # Point check at the known Circle hotspot (risk_grid.py's own validation
    # case) -- sample the single nearest pixel from each source.
    col = int((CIRCLE_LON - bbox[0]) / PIXEL_DEG)
    row_ = int((bbox[3] - CIRCLE_LAT) / PIXEL_DEG)
    circle_cop = float(cop[row_, col]) if 0 <= row_ < shape[0] and 0 <= col < shape[1] else None
    circle_gem = float(gem[row_, col]) if 0 <= row_ < shape[0] and 0 <= col < shape[1] else None

    summary = {
        "per_zone": results,
        "circle_point_check": {"lat": CIRCLE_LAT, "lon": CIRCLE_LON,
                                "copernicus_elev_m": circle_cop, "gem15_elev_m": circle_gem},
        "pixelwise_diff_where_both_valid": {
            "n_pixels": int(both_valid.sum()), "total_pixels": int(cop.size),
            "both_valid_pct": round(100 * both_valid.sum() / cop.size, 1),
            "mean_diff_gem_minus_cop_m": round(float(np.mean(diff)), 2) if len(diff) else None,
            "mean_abs_diff_m": round(float(np.mean(np.abs(diff))), 2) if len(diff) else None,
            "rmse_m": round(float(np.sqrt(np.mean(diff ** 2))), 2) if len(diff) else None,
            "correlation": round(float(np.corrcoef(gem[both_valid], cop[both_valid])[0, 1]), 3) if len(diff) > 1 else None,
        },
    }
    log.info("Circle point: Copernicus=%.1fm  GEM-15=%.1fm", circle_cop or -1, circle_gem or -1)
    log.info("Pixelwise (both valid, %s of %s = %.1f%%): mean diff=%.2fm  mean|diff|=%.2fm  RMSE=%.2fm  corr=%.3f",
              summary["pixelwise_diff_where_both_valid"]["n_pixels"], cop.size,
              summary["pixelwise_diff_where_both_valid"]["both_valid_pct"],
              summary["pixelwise_diff_where_both_valid"]["mean_diff_gem_minus_cop_m"],
              summary["pixelwise_diff_where_both_valid"]["mean_abs_diff_m"],
              summary["pixelwise_diff_where_both_valid"]["rmse_m"],
              summary["pixelwise_diff_where_both_valid"]["correlation"])

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(summary, indent=2))
    log.info("Saved -> %s", OUTPUT)
    return summary


if __name__ == "__main__":
    main()
