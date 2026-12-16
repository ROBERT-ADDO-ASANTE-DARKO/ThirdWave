"""
diff_gem15_ablekuma_central.py — spatial follow-up to
compare_gem15_dem.py's finding that Ablekuma Central Municipal's
low_elev_frac_pct disagrees sharply between Copernicus GLO-30 (6.24%) and
GEM-15 v1.1 (15.22%) even after fixing the nodata-population bias, i.e.
the gap there is real, not a masking artifact. This crops both DEMs
tightly to just this zone at ~15m (matching GEM-15's native resolution,
oversampling Copernicus's native 30m) and maps where exactly the two
disagree, instead of only comparing one aggregate percentage.

Known encroachment hotspots in this zone (channel_encroachment_index.py /
ablekuma_central_s2_imagery.py) for spatial reference: Korle Bu/Zoti
(0.4m min building-to-waterway) and Kaneshie (0.7m, ~0.4km from the
documented ACCRA-FLOOD-2026-05-22 Kaneshie flood).

Usage
─────
    python3 diff_gem15_ablekuma_central.py
"""

from __future__ import annotations

import logging
import warnings
from pathlib import Path

import numpy as np
import geopandas as gpd
import rasterio
import rasterio.features
import rasterio.transform
import rasterio.warp
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pystac_client
import planetary_computer

from geospatial_vulnerability import _read_dem_window, PILOT_ZONES
from compare_gem15_dem import GEM15_DTM_URL, _read_gem15_window

warnings.filterwarnings("ignore")
logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

HERE = Path(__file__).parent
OUT_PNG = HERE / "data" / "gem15_vs_copernicus_ablekuma_central_diff.png"
ZONE_NAME = "Ablekuma Central Municipal"
PIXEL_DEG_FINE = 0.00015  # ~16.6m -- close to GEM-15's native 15m, oversamples Copernicus's native 30m


def main():
    gdf = gpd.read_file(PILOT_ZONES)
    zone = gdf[gdf["name"] == ZONE_NAME]
    if zone.empty:
        raise SystemExit(f"Zone {ZONE_NAME!r} not found in {PILOT_ZONES}")
    geom = zone.iloc[0]["geometry"]
    minlon, minlat, maxlon, maxlat = geom.bounds
    pad = 0.003
    bbox = (minlon - pad, minlat - pad, maxlon + pad, maxlat + pad)
    cols = int((bbox[2] - bbox[0]) / PIXEL_DEG_FINE) + 1
    rows = int((bbox[3] - bbox[1]) / PIXEL_DEG_FINE) + 1
    shape = (rows, cols)
    transform = rasterio.transform.from_bounds(*bbox, cols, rows)
    log.info("%s bbox %s, grid %d x %d (~%.0fm pixels)", ZONE_NAME, bbox, rows, cols, PIXEL_DEG_FINE * 111_000)

    catalog = pystac_client.Client.open(
        "https://planetarycomputer.microsoft.com/api/stac/v1",
        modifier=planetary_computer.sign_inplace,
    )
    log.info("Fetching Copernicus DEM GLO-30 ...")
    cop = _read_dem_window(catalog, bbox, shape)
    log.info("Fetching GEM-15 DTM (15m) ...")
    gem = _read_gem15_window(bbox, shape, transform)

    zmask = ~rasterio.features.geometry_mask([geom.__geo_interface__], out_shape=shape, transform=transform, invert=False)
    common = zmask & np.isfinite(cop) & np.isfinite(gem)
    log.info("Zone pixels: %d, valid-in-both: %d (%.1f%%)", zmask.sum(), common.sum(), 100 * common.sum() / zmask.sum())

    cop_m = np.where(zmask, cop, np.nan)
    gem_m = np.where(zmask, gem, np.nan)
    diff = np.where(common, gem - cop, np.nan)

    cop_low = np.where(common, cop <= 5.0, False)
    gem_low = np.where(common, gem <= 5.0, False)
    disagree = common & (cop_low != gem_low)
    only_gem_low = common & gem_low & ~cop_low
    only_cop_low = common & cop_low & ~gem_low

    n_common = int(common.sum())
    log.info("Threshold disagreement: %d / %d common pixels (%.1f%%) -- GEM-15-only-low=%d, Copernicus-only-low=%d",
              int(disagree.sum()), n_common, 100 * disagree.sum() / n_common if n_common else 0,
              int(only_gem_low.sum()), int(only_cop_low.sum()))

    diff_valid = diff[common]
    log.info("Within-zone diff (gem-cop): mean=%.2fm  median=%.2fm  std=%.2fm  min=%.2fm  max=%.2fm",
              float(np.mean(diff_valid)), float(np.median(diff_valid)), float(np.std(diff_valid)),
              float(np.min(diff_valid)), float(np.max(diff_valid)))

    # Where are the GEM-15-only-low pixels concentrated? Row/col centroid
    # relative to the zone's own bounding box, as a cheap "which side of
    # the zone" signal without pulling in a basemap.
    if only_gem_low.sum() > 0:
        rr, cc = np.nonzero(only_gem_low)
        log.info("GEM-15-only-low centroid: row %.0f/%d (%.0f%% from north), col %.0f/%d (%.0f%% from west)",
                  rr.mean(), rows, 100 * rr.mean() / rows, cc.mean(), cols, 100 * cc.mean() / cols)

    fig, axes = plt.subplots(2, 2, figsize=(13, 11))
    extent = (bbox[0], bbox[2], bbox[1], bbox[3])

    im0 = axes[0, 0].imshow(cop_m, extent=extent, cmap="terrain", vmin=np.nanmin(cop_m), vmax=np.nanmax(cop_m))
    axes[0, 0].set_title("Copernicus GLO-30 elevation (m)")
    fig.colorbar(im0, ax=axes[0, 0], fraction=0.046)

    im1 = axes[0, 1].imshow(gem_m, extent=extent, cmap="terrain", vmin=np.nanmin(cop_m), vmax=np.nanmax(cop_m))
    axes[0, 1].set_title("GEM-15 v1.1 DTM elevation (m)\n(same color scale as Copernicus)")
    fig.colorbar(im1, ax=axes[0, 1], fraction=0.046)

    lim = float(np.nanmax(np.abs(diff)))
    im2 = axes[1, 0].imshow(diff, extent=extent, cmap="RdBu_r", vmin=-lim, vmax=lim)
    axes[1, 0].set_title("Diff: GEM-15 minus Copernicus (m)\nblue=GEM-15 lower, red=GEM-15 higher")
    fig.colorbar(im2, ax=axes[1, 0], fraction=0.046)

    disagree_viz = np.full(shape, np.nan)
    disagree_viz[only_gem_low] = 1   # GEM-15 says flood-relevant low ground, Copernicus doesn't
    disagree_viz[only_cop_low] = -1  # Copernicus says low, GEM-15 doesn't
    im3 = axes[1, 1].imshow(disagree_viz, extent=extent, cmap="coolwarm", vmin=-1, vmax=1)
    axes[1, 1].set_title("<=5m threshold disagreement\nred=GEM-15-only \"low\", blue=Copernicus-only \"low\"")

    for ax in axes.flat:
        ax.set_xlabel("Longitude")
        ax.set_ylabel("Latitude")

    fig.suptitle(f"{ZONE_NAME}: GEM-15 v1.1 vs Copernicus GLO-30 (within pilot zone boundary)")
    fig.tight_layout()
    OUT_PNG.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_PNG, dpi=130)
    log.info("Saved -> %s", OUT_PNG)


if __name__ == "__main__":
    main()
