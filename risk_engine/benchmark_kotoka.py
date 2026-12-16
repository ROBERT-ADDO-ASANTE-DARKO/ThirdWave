"""
benchmark_kotoka.py -- ground-truth check using Kotoka International Airport's
published aerodrome elevation (62 m AMSL -- consistent across Wikipedia's
infobox, airport-data.com, and GeoNames; GeoNames also lists SRTM3=60m and
ASTER=61m at the same point, both already reading lower than the official
value) as an independent benchmark to determine which of Copernicus GLO-30 or
GEM-15 v1.1 is closer to true elevation, given diff_gem15_all_zones.py found
GEM-15 reads ~0.7-2.2m lower than Copernicus district-wide.

Airport reference point: 5.604667 N, 0.167389 W (Wikipedia infobox).
Not wired into the production pipeline -- a standalone one-off check.
"""

from __future__ import annotations

import numpy as np
import rasterio
import rasterio.warp
import pystac_client
import planetary_computer
import geopandas as gpd
from shapely.geometry import Point

from geospatial_vulnerability import PILOT_BOUNDARY, _read_dem_window, _grid_shape, _make_transform, PIXEL_DEG
from compare_gem15_dem import GEM15_DTM_URL, _read_gem15_window

AIRPORT_LAT, AIRPORT_LON = 5.604667, -0.167389
OFFICIAL_ELEV_M = 62.0


def main():
    bounds_gdf = gpd.read_file(PILOT_BOUNDARY)
    inside = bounds_gdf.contains(Point(AIRPORT_LON, AIRPORT_LAT)).any()
    print(f"Airport point inside pilot district boundary: {inside}")

    pad = 0.01
    bbox = (AIRPORT_LON - pad, AIRPORT_LAT - pad, AIRPORT_LON + pad, AIRPORT_LAT + pad)
    shape = _grid_shape(bbox, PIXEL_DEG)
    transform = _make_transform(bbox, shape)

    catalog = pystac_client.Client.open(
        "https://planetarycomputer.microsoft.com/api/stac/v1",
        modifier=planetary_computer.sign_inplace,
    )
    cop = _read_dem_window(catalog, bbox, shape)
    gem = _read_gem15_window(bbox, shape, transform)

    col = int((AIRPORT_LON - bbox[0]) / PIXEL_DEG)
    row = int((bbox[3] - AIRPORT_LAT) / PIXEL_DEG)
    cop_elev = float(cop[row, col])
    gem_elev = float(gem[row, col])

    # also sample GEM-15 directly from its native-resolution (15m) source
    # pixel, not the bilinear-resampled 100m grid, as a sharper cross-check
    with rasterio.open(GEM15_DTM_URL) as src:
        xs, ys = rasterio.warp.transform("EPSG:4326", src.crs, [AIRPORT_LON], [AIRPORT_LAT])
        native_row, native_col = src.index(xs[0], ys[0])
        window = rasterio.windows.Window(native_col - 2, native_row - 2, 5, 5)
        patch = src.read(1, window=window)
        gem_native = float(np.nanmean(patch[patch != src.nodata])) if src.nodata is not None else float(np.nanmean(patch))

    print(f"Official AIP/aeronautical elevation: {OFFICIAL_ELEV_M} m")
    print(f"GeoNames cross-checks at this point: SRTM3=60m, ASTER=61m")
    print(f"Copernicus GLO-30 (100m grid, bilinear): {cop_elev:.1f} m  (diff from official: {cop_elev - OFFICIAL_ELEV_M:+.1f} m)")
    print(f"GEM-15 v1.1 (100m grid, bilinear):        {gem_elev:.1f} m  (diff from official: {gem_elev - OFFICIAL_ELEV_M:+.1f} m)")
    print(f"GEM-15 v1.1 (native 15m pixel, 5x5 mean): {gem_native:.1f} m  (diff from official: {gem_native - OFFICIAL_ELEV_M:+.1f} m)")


if __name__ == "__main__":
    main()
