"""
opensr_modal_test_kokomlemle.py — same OpenSR (LDSR-S2) super-resolution
ground-truth test as opensr_modal_test.py, repeated for grid_r23_c49
(Kokomlemle / Ayawaso Central Municipal), which is now tied for the single
worst documented encroachment finding in the whole pilot index (0.0m --
see channel_encroachment_index.json), alongside grid_r15_c5, grid_r17_c55,
grid_r18_c55, grid_r23_c50.

Reuses opensr_modal_test.py's Modal app and run_opensr function (same
image, same model-loading code) rather than redefining them -- only the
bbox, LR fetch, and output paths differ. Same input contract: (1,4,128,128)
R,G,B,NIR, reflectance/10000, clipped to [0,1].

Centered on pilot_sites_s2_truecolor.py's grid_r23_c49 bbox centroid
((-0.210139,5.570082,-0.199139,5.581082) -> center -0.204639,5.575582),
padded to 1280m same as korlebu_basemap_tiles.py's convention, so the
same bbox can be reused for an Esri World Imagery ground-truth stitch.

Usage
─────
    modal run opensr_modal_test_kokomlemle.py
"""

from __future__ import annotations

import io
import logging
import math
from pathlib import Path

import numpy as np
import pystac_client
import planetary_computer

from opensr_modal_test import app, run_opensr, _to_rgb
from sentinel2_crossvalidation import _read_s2_band

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

HERE = Path(__file__).parent
LR_CACHE = HERE / "data" / "opensr_test_kokomlemle_lr.npz"
SR_CACHE = HERE / "data" / "opensr_test_kokomlemle_sr.npy"
OUT_PNG = HERE / "data" / "opensr_test_kokomlemle_comparison.png"

CX, CY = -0.204639, 5.575582  # grid_r23_c49 cell centroid
PAD_LON = (1280 / (111320 * math.cos(math.radians(CY)))) / 2
PAD_LAT = (1280 / 111320) / 2
BBOX = (CX - PAD_LON, CY - PAD_LAT, CX + PAD_LON, CY + PAD_LAT)
SHAPE = (128, 128)  # rows, cols -- same hardcoded shape opensr_test_korlebu_lr.npz used
MAX_CLOUD = 10.0


def _fetch_lr() -> None:
    catalog = pystac_client.Client.open(
        "https://planetarycomputer.microsoft.com/api/stac/v1",
        modifier=planetary_computer.sign_inplace,
    )
    items = list(catalog.search(
        collections=["sentinel-2-l2a"], bbox=list(BBOX), datetime="2023-01-01/2026-10-13",
        query={"eo:cloud_cover": {"lt": MAX_CLOUD}},
    ).item_collection())
    items.sort(key=lambda it: it.properties.get("eo:cloud_cover", 100))
    if not items:
        raise RuntimeError("no low-cloud S2 scene found over Kokomlemle bbox")

    item = None
    for candidate in items[:6]:
        red_check = _read_s2_band(candidate, "B04", BBOX, SHAPE)
        nodata_frac = float((red_check == 0).mean())
        date_c = candidate.properties["datetime"][:10]
        if nodata_frac < 0.01:
            item = candidate
            break
        log.info("  %s has %.0f%% no-data over this AOI, trying next scene", date_c, nodata_frac * 100)
    if item is None:
        item = items[0]
        log.warning("No fully-clean scene found in the top candidates, falling back to lowest-cloud")

    date = item.properties["datetime"][:10]
    cc = item.properties.get("eo:cloud_cover", -1)
    log.info("Using scene %s (cloud=%.1f%%)", date, cc)

    bands = {b: _read_s2_band(item, b, BBOX, SHAPE) for b in ("B04", "B03", "B02", "B08")}
    LR_CACHE.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(LR_CACHE, bbox=np.array(BBOX, dtype=np.float64), date=date, **bands)
    log.info("Saved -> %s", LR_CACHE)


@app.local_entrypoint()
def main_kokomlemle():
    if not LR_CACHE.exists():
        log.info("Fetching Sentinel-2 bands over Kokomlemle bbox %s...", BBOX)
        _fetch_lr()
    d = np.load(LR_CACHE)
    lr = np.stack([d["B04"], d["B03"], d["B02"], d["B08"]], axis=0)[None].astype(np.float32)
    lr = np.clip(lr / 10_000.0, 0, 1)
    log.info("LR input: shape=%s range=[%.3f, %.3f] date=%s", lr.shape, lr.min(), lr.max(), str(d["date"]))

    buf = io.BytesIO()
    np.save(buf, lr)
    log.info("Calling OpenSR on Modal (T4 GPU)...")
    sr_bytes = run_opensr.remote(buf.getvalue())
    sr = np.load(io.BytesIO(sr_bytes))
    log.info("SR output: shape=%s range=[%.3f, %.3f]", sr.shape, sr.min(), sr.max())

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(14, 7))
    axes[0].imshow(_to_rgb(lr), interpolation="nearest")
    axes[0].set_title(f"Native Sentinel-2, 10m/px (128x128)\n{str(d['date'])}")
    axes[1].imshow(_to_rgb(sr), interpolation="nearest")
    axes[1].set_title("OpenSR LDSR-S2 output, ~2.5m/px (512x512)")
    for ax in axes:
        ax.axis("off")
    fig.suptitle("Kokomlemle / Ayawaso Central -- grid_r23_c49, tied-worst channel-encroachment finding (0.0m min distance)",
                 fontsize=11, fontweight="bold")
    fig.tight_layout()
    fig.savefig(OUT_PNG, dpi=150, bbox_inches="tight")
    log.info("Saved -> %s", OUT_PNG)

    np.save(SR_CACHE, sr)
    log.info("Cached SR array -> %s", SR_CACHE)
