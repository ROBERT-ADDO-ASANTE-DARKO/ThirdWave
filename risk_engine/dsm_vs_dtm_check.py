"""
dsm_vs_dtm_check.py -- tests whether the GEM-15-reads-lower bias found by
diff_gem15_all_zones.py is actually a DSM-vs-DTM product mismatch, not either
source being "biased": Copernicus GLO-30 is a Digital SURFACE Model (includes
building roofs and vegetation canopy, only water bodies are edited flat --
confirmed via Copernicus's own dataspace docs: derived from WorldDEM, hydro-
edited only, EGM2008 datum), whereas we've been reading GEM-15's dtm/zall/
path -- its bare-earth Digital TERRAIN Model. GEM-15 also publishes a dsm/
path at the same tile. If GEM-15's DSM (not its DTM) matches Copernicus
closely in the same hotspot where DTM disagreed, the "bias" is just comparing
a DSM against a DTM, not a true elevation error in either product.

Standalone one-off check, not wired into the production pipeline.
"""

from __future__ import annotations

import numpy as np
import pystac_client
import planetary_computer

from geospatial_vulnerability import PILOT_ZONES, _read_dem_window, _grid_shape, _make_transform, _zone_mask, PIXEL_DEG
from compare_gem15_dem import _read_gem15_window
import geopandas as gpd

GEM15_DSM_URL = (
    "https://storage.googleapis.com/climate-and-sustainability/"
    "gem-15_v1.1.0/p0_m10/wm1s5/dsm/zall/mosaic.tif"
)
GEM15_DTM_URL = (
    "https://storage.googleapis.com/climate-and-sustainability/"
    "gem-15_v1.1.0/p0_m10/wm1s5/dtm/zall/mosaic.tif"
)


def main():
    gdf = gpd.read_file(PILOT_ZONES)
    row = gdf[gdf["name"].str.contains("Ablekuma Central", case=False, na=False)].iloc[0]
    minlon, minlat, maxlon, maxlat = row["geometry"].bounds
    pad = 0.003
    bbox = (minlon - pad, minlat - pad, maxlon + pad, maxlat + pad)
    shape = _grid_shape(bbox, PIXEL_DEG)
    transform = _make_transform(bbox, shape)

    catalog = pystac_client.Client.open(
        "https://planetarycomputer.microsoft.com/api/stac/v1",
        modifier=planetary_computer.sign_inplace,
    )
    cop = _read_dem_window(catalog, bbox, shape)
    gem_dtm = _read_gem15_window(bbox, shape, transform)
    gem_dsm = _read_gem15_window.__wrapped__(bbox, shape, transform) if hasattr(_read_gem15_window, "__wrapped__") else None

    # _read_gem15_window is hardcoded to GEM15_DTM_URL in compare_gem15_dem.py;
    # re-implement inline here for the DSM path instead of importing it.
    import rasterio
    import rasterio.warp
    dst = np.full(shape, np.nan, dtype=np.float32)
    with rasterio.open(GEM15_DSM_URL) as src:
        rasterio.warp.reproject(
            source=rasterio.band(src, 1),
            destination=dst,
            src_transform=src.transform, src_crs=src.crs, src_nodata=src.nodata,
            dst_transform=transform, dst_crs="EPSG:4326", dst_nodata=np.nan,
            resampling=rasterio.warp.Resampling.bilinear,
        )
    gem_dsm = dst

    zmask = _zone_mask(row["geometry"], transform, shape)
    valid = zmask & np.isfinite(cop) & np.isfinite(gem_dtm) & np.isfinite(gem_dsm)
    print(f"Valid common pixels in zone: {valid.sum()}")

    diff_dtm = gem_dtm[valid] - cop[valid]
    diff_dsm = gem_dsm[valid] - cop[valid]
    print(f"GEM-15 DTM - Copernicus:  mean={diff_dtm.mean():+.2f}m  median={np.median(diff_dtm):+.2f}m  std={diff_dtm.std():.2f}m")
    print(f"GEM-15 DSM - Copernicus:  mean={diff_dsm.mean():+.2f}m  median={np.median(diff_dsm):+.2f}m  std={diff_dsm.std():.2f}m")

    # focus on the earlier-identified hotspot (east side of zone, row~131/329, col~277/362
    # from diff_gem15_ablekuma_central.py's finer grid -- approximate with the coarser grid
    # here by taking the pixels where DTM disagreement with Copernicus was largest)
    worst = np.argsort(-np.abs(diff_dtm))[: max(1, int(0.1 * len(diff_dtm)))]
    print(f"\nTop 10% largest |GEM-15 DTM - Copernicus| disagreement pixels ({len(worst)} px):")
    print(f"  DTM diff there: mean={diff_dtm[worst].mean():+.2f}m")
    print(f"  DSM diff there: mean={diff_dsm[worst].mean():+.2f}m")


if __name__ == "__main__":
    main()
