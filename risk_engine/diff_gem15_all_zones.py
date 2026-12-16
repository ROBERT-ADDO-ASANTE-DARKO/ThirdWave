"""
diff_gem15_all_zones.py — generalizes diff_gem15_ablekuma_central.py's
spatial-disagreement analysis to all 7 pilot assemblies, to check whether
Ablekuma Central's finding (a small, geographically concentrated,
one-directional elevation offset right at the <=5m threshold, pinned to
its known Korle Bu/Zoti lagoon-adjacent hotspot) is a one-off or a
pattern across the pilot district.

For each zone, at the same ~15-17m grid diff_gem15_ablekuma_central.py
used: mean/median/std of (gem - cop) over pixels valid in both sources,
the <=5m threshold-disagreement count split by direction (GEM-15-only-low
vs Copernicus-only-low -- a skewed ratio means a directional bias, not
noise), and a connected-components check on the disagreement mask (one or
two components covering most disagreement pixels means it's pinned to a
specific place, like Ablekuma Central; many small scattered components
would mean it's closer to noise).

Usage
─────
    python3 diff_gem15_all_zones.py
"""

from __future__ import annotations

import json
import logging
import warnings
from pathlib import Path

import numpy as np
import geopandas as gpd
import rasterio
import rasterio.features
import rasterio.transform
import scipy.ndimage
import pystac_client
import planetary_computer

from geospatial_vulnerability import _read_dem_window, PILOT_ZONES
from compare_gem15_dem import _read_gem15_window

warnings.filterwarnings("ignore")
logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

HERE = Path(__file__).parent
OUTPUT = HERE / "data" / "gem15_vs_copernicus_all_zones_diff.json"
PIXEL_DEG_FINE = 0.00015  # ~16.6m, same as the Ablekuma Central follow-up


def analyze_zone(name: str, geom, catalog) -> dict:
    minlon, minlat, maxlon, maxlat = geom.bounds
    pad = 0.003
    bbox = (minlon - pad, minlat - pad, maxlon + pad, maxlat + pad)
    cols = int((bbox[2] - bbox[0]) / PIXEL_DEG_FINE) + 1
    rows = int((bbox[3] - bbox[1]) / PIXEL_DEG_FINE) + 1
    shape = (rows, cols)
    transform = rasterio.transform.from_bounds(*bbox, cols, rows)

    cop = _read_dem_window(catalog, bbox, shape)
    gem = _read_gem15_window(bbox, shape, transform)

    zmask = ~rasterio.features.geometry_mask([geom.__geo_interface__], out_shape=shape, transform=transform, invert=False)
    common = zmask & np.isfinite(cop) & np.isfinite(gem)
    n_zone, n_common = int(zmask.sum()), int(common.sum())
    if n_common == 0:
        return {"name": name, "error": "no common-valid pixels"}

    diff = (gem - cop)[common]

    cop_low = common & (cop <= 5.0)
    gem_low = common & (gem <= 5.0)
    disagree = common & (cop_low != gem_low)
    only_gem_low = (common & gem_low & ~cop_low)
    only_cop_low = (common & cop_low & ~gem_low)

    n_disagree = int(disagree.sum())
    n_gem_only, n_cop_only = int(only_gem_low.sum()), int(only_cop_low.sum())
    # Directionality: +1 = all disagreement is GEM-15-only-low, -1 = all is
    # Copernicus-only-low, 0 = evenly split (looks like noise, not bias).
    directionality = round((n_gem_only - n_cop_only) / n_disagree, 2) if n_disagree else None

    # Connected components of the disagreement mask -- a concentrated,
    # real feature (like Ablekuma Central's lagoon edge) shows up as one
    # or two large components; scattered noise shows up as many tiny ones.
    labeled, n_components = scipy.ndimage.label(disagree)
    largest_component_frac = None
    if n_components > 0:
        sizes = scipy.ndimage.sum(disagree, labeled, index=range(1, n_components + 1))
        largest_component_frac = round(float(np.max(sizes)) / n_disagree, 2) if n_disagree else None

    result = {
        "name": name,
        "zone_pixels": n_zone, "common_valid_pixels": n_common,
        "common_valid_pct": round(100 * n_common / n_zone, 1),
        "mean_diff_gem_minus_cop_m": round(float(np.mean(diff)), 2),
        "median_diff_m": round(float(np.median(diff)), 2),
        "std_diff_m": round(float(np.std(diff)), 2),
        "threshold_disagreement_pct": round(100 * n_disagree / n_common, 2),
        "n_gem_only_low": n_gem_only, "n_cop_only_low": n_cop_only,
        "directionality": directionality,  # near +-1 = one-directional bias, near 0 = noise-like
        "n_connected_components": int(n_components),
        "largest_component_frac_of_disagreement": largest_component_frac,  # near 1 = concentrated, low = scattered
    }
    log.info(
        "  %-30s  commonValid=%5.1f%%  meanDiff=%+5.2fm  disagree=%5.2f%%  dir=%+.2f  "
        "gemOnly=%4d copOnly=%4d  comps=%3d  largestCompFrac=%s",
        name, result["common_valid_pct"], result["mean_diff_gem_minus_cop_m"],
        result["threshold_disagreement_pct"], directionality or 0, n_gem_only, n_cop_only,
        n_components, largest_component_frac,
    )
    return result


def main():
    gdf = gpd.read_file(PILOT_ZONES)
    catalog = pystac_client.Client.open(
        "https://planetarycomputer.microsoft.com/api/stac/v1",
        modifier=planetary_computer.sign_inplace,
    )

    results = {}
    for _, row in gdf.iterrows():
        name = str(row["name"])
        log.info("Analyzing %s ...", name)
        try:
            results[name] = analyze_zone(name, row["geometry"], catalog)
        except Exception as exc:
            log.warning("  %s failed: %s", name, exc)
            results[name] = {"name": name, "error": str(exc)}

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(results, indent=2))
    log.info("Saved -> %s", OUTPUT)

    log.info("")
    log.info("Summary, sorted by |threshold_disagreement_pct| descending:")
    ranked = sorted((r for r in results.values() if "error" not in r),
                     key=lambda r: -r["threshold_disagreement_pct"])
    for r in ranked:
        bias_note = ("one-directional" if r["directionality"] is not None and abs(r["directionality"]) > 0.6
                      else "mixed/noise-like" if r["directionality"] is not None else "n/a")
        concentrated_note = ("concentrated" if (r["largest_component_frac_of_disagreement"] or 0) > 0.5
                              else "scattered")
        log.info("  %-30s disagree=%5.2f%%  mean_diff=%+5.2fm  %s, %s",
                  r["name"], r["threshold_disagreement_pct"], r["mean_diff_gem_minus_cop_m"],
                  bias_note, concentrated_note)


if __name__ == "__main__":
    main()
