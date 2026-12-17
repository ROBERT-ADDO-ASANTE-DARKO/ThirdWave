"""
korlebu_basemap_tiles.py — fetches and stitches real high-resolution Esri
World Imagery tiles (zoom 18, ~0.6m/px) over the Korle Bu/Zoti cluster, the
same bbox opensr_modal_test.py used for the OpenSR super-resolution test.
Ground truth to check whether OpenSR's sharpened channel edge is actually
in the right place, or just plausible-looking -- same source/method/terms
already used for circle_z18_stitched.jpg and ablekuma_z18_stitched.jpg
(see data/basemap_imagery_note.json): Esri World Imagery, research/internal
use only per the 2026-08-30 team decision, not for redistribution.

Usage
─────
    python3 korlebu_basemap_tiles.py
"""

from __future__ import annotations

import logging
import math
from pathlib import Path

import numpy as np
import requests
from PIL import Image

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

HERE = Path(__file__).parent
OUT_JPG = HERE / "data" / "korlebu_z18_stitched.jpg"

ZOOM = 18
TILE_URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"

# Same bbox as opensr_modal_test.py's Korle Bu/Zoti chip.
CX, CY = -0.22715, 5.5463
PAD_LON = (1280 / (111320 * math.cos(math.radians(CY)))) / 2
PAD_LAT = (1280 / 111320) / 2
BBOX = (CX - PAD_LON, CY - PAD_LAT, CX + PAD_LON, CY + PAD_LAT)


def _deg2tile(lon, lat, zoom):
    lat_rad = math.radians(lat)
    n = 2 ** zoom
    xtile = (lon + 180.0) / 360.0 * n
    ytile = (1.0 - math.log(math.tan(lat_rad) + 1 / math.cos(lat_rad)) / math.pi) / 2.0 * n
    return xtile, ytile


def main():
    minlon, minlat, maxlon, maxlat = BBOX
    x0f, y0f = _deg2tile(minlon, maxlat, ZOOM)  # top-left
    x1f, y1f = _deg2tile(maxlon, minlat, ZOOM)  # bottom-right
    x0, x1 = int(math.floor(x0f)), int(math.ceil(x1f))
    y0, y1 = int(math.floor(y0f)), int(math.ceil(y1f))
    ncols, nrows = x1 - x0, y1 - y0
    log.info("Bbox %s -> %dx%d tiles at zoom %d (~%.0fm/px)",
              BBOX, ncols, nrows, ZOOM, 156543.03392 * math.cos(math.radians(CY)) / 2 ** ZOOM)

    mosaic = Image.new("RGB", (ncols * 256, nrows * 256))
    headers = {"User-Agent": "ThirdWave-risk-engine/1.0 (research prototype)"}
    for row, y in enumerate(range(y0, y1)):
        for col, x in enumerate(range(x0, x1)):
            url = TILE_URL.format(z=ZOOM, y=y, x=x)
            resp = requests.get(url, headers=headers, timeout=30)
            resp.raise_for_status()
            tile = Image.open(__import__("io").BytesIO(resp.content)).convert("RGB")
            mosaic.paste(tile, (col * 256, row * 256))
    log.info("Stitched %d tiles", ncols * nrows)

    # Crop to the exact bbox (tile grid over-covers it at the edges).
    px_per_deg_lon = (ncols * 256) / (maxlon - minlon) if False else None  # unused, kept explicit below
    def lonlat_to_px(lon, lat):
        xf, yf = _deg2tile(lon, lat, ZOOM)
        return int((xf - x0) * 256), int((yf - y0) * 256)
    left, top = lonlat_to_px(minlon, maxlat)
    right, bottom = lonlat_to_px(maxlon, minlat)
    mosaic = mosaic.crop((left, top, right, bottom))

    mosaic.save(OUT_JPG, quality=92)
    log.info("Saved -> %s (%dx%d px)", OUT_JPG, mosaic.width, mosaic.height)


if __name__ == "__main__":
    main()
