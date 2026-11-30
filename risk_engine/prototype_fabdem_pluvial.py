"""
prototype_fabdem_pluvial.py — Prototype: does swapping the Pluvial Flood
Simulator's terrain from raw Copernicus DEM (a surface model, includes
building/canopy bias) to FABDEM (bare-earth) + the already-validated
CopDEM-minus-FABDEM obstruction-height layer (building_obstruction_
height.py, r=0.83 over this exact pilot grid) change the simulation in
a way worth shipping?

Why try this at all: inundation_model.py's own UI caption already warns
"isolated low points can show unrealistically deep pooling" -- some of
that noise could be CopDEM's own surface-model artifacts (vegetation
canopy bumps, sensor noise) that have nothing to do with real
structures, not genuine terrain or real obstructions. Using FABDEM as a
smoother base terrain, then adding back ONLY the validated,
positive-only building/canopy signal (clipped/capped exactly as
building_obstruction_height.py does) as the routing obstacle, is a more
principled way to keep "buildings block flow" behavior without trusting
CopDEM's raw per-pixel noise wholesale -- same philosophy as that
module, applied here to a second consumer.

Still subject to the SAME channel-burning fix either way --
precompute_inundation_inputs.py's odaw_channel_burn.py step fixes
DRAINAGE routing (the 30m DEM not resolving real channels), a separate,
unrelated problem from building obstruction. Reapplying it to whichever
base terrain is used is required or the CA model loses its only fix for
that. Reuses the cached channel_mask from inundation_inputs.npz (same
pixels, same BURN_DEPTH_M) rather than re-fetching waterways from
Overpass a second time.

NOT wired into the live app -- this is a one-off comparison/prototype,
run once, printing a verdict and saving side-by-side PNGs for visual
inspection. See its output for the actual finding.

Usage
─────
    python3 prototype_fabdem_pluvial.py
    python3 prototype_fabdem_pluvial.py --rainfall-mm 100
"""

from __future__ import annotations

import argparse
import logging
import sys
import warnings
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")
logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

HERE = Path(__file__).parent
INPUTS_PATH = HERE / "data" / "inundation_inputs.npz"
OUT_DIR = HERE / "data" / "fabdem_pluvial_prototype"

sys.path.insert(0, str(HERE.parent / "backend"))
from inundation_model import simulate_ponding, depth_to_rgba  # noqa: E402

from fabdem_fetch import read_fabdem_window  # noqa: E402
from odaw_channel_burn import BURN_DEPTH_M  # noqa: E402

# Same clip/cap discipline as building_obstruction_height.py -- a small
# negative "obstruction" (FABDEM slightly above CopDEM at a pixel) is
# measurement noise, not a below-ground building; an implausible spike
# is a data artifact, not real.
MIN_OBSTRUCTION_M = 0.0
MAX_PLAUSIBLE_M = 60.0

ITERATIONS = 250


def run(rainfall_mm: float = 60.0):
    if not INPUTS_PATH.exists():
        raise FileNotFoundError(f"{INPUTS_PATH} not found -- run precompute_inundation_inputs.py first")

    d = np.load(INPUTS_PATH)
    dem_burned_current = d["dem"]          # today's default: raw CopDEM, channel-burned
    dem_unburned = d["dem_unburned"]       # raw CopDEM, no channel burn
    channel_mask = d["channel_mask"]
    worldcover = d["worldcover"]
    bbox = tuple(d["bbox"])
    shape = dem_unburned.shape

    log.info("Fetching FABDEM for the same pilot bbox/shape (%dx%d)...", *shape)
    fabdem = read_fabdem_window(bbox, shape)
    if fabdem is None:
        raise RuntimeError("No FABDEM data for this bbox -- can't run the comparison")

    obstruction = np.clip(dem_unburned - fabdem, MIN_OBSTRUCTION_M, MAX_PLAUSIBLE_M)
    log.info("Obstruction layer: mean=%.2fm, p90=%.2fm, max=%.1fm",
              float(obstruction.mean()), float(np.percentile(obstruction, 90)), float(obstruction.max()))

    # FABDEM (smooth bare earth) + ONLY the validated, clipped obstruction
    # signal -- not CopDEM's raw surface value, which can carry noise the
    # obstruction computation deliberately clips/caps away.
    dem_cleaned = fabdem + obstruction
    dem_cleaned_burned = dem_cleaned.copy()
    dem_cleaned_burned[channel_mask] -= BURN_DEPTH_M
    log.info("Reapplied channel burn to the FABDEM-based terrain: %d/%d pixels lowered %.1fm (same mask as today's default)",
              int(channel_mask.sum()), channel_mask.size, BURN_DEPTH_M)

    log.info("Simulating ponding at %.0fmm rainfall on BOTH terrains (%d iterations each)...", rainfall_mm, ITERATIONS)
    depth_current = simulate_ponding(dem_burned_current, worldcover, rainfall_mm=rainfall_mm, iterations=ITERATIONS)
    depth_fabdem = simulate_ponding(dem_cleaned_burned, worldcover, rainfall_mm=rainfall_mm, iterations=ITERATIONS)

    area_current = (depth_current > 0.02).mean() * 100
    area_fabdem = (depth_fabdem > 0.02).mean() * 100
    max_current = depth_current.max()
    max_fabdem = depth_fabdem.max()

    diff = depth_fabdem - depth_current
    corr = float(np.corrcoef(depth_current.ravel(), depth_fabdem.ravel())[0, 1])
    rmse = float(np.sqrt(np.mean(diff ** 2)))
    frac_pixels_changed_gt_5cm = float((np.abs(diff) > 0.05).mean() * 100)

    # Did FABDEM actually reduce the isolated-extreme-depth problem the
    # UI caption warns about? Compare how many pixels sit above 1m (the
    # kind of "needs a real survey" spike that caption is about).
    n_extreme_current = int((depth_current > 1.0).sum())
    n_extreme_fabdem = int((depth_fabdem > 1.0).sum())

    print("\n=== RESULTS (rainfall = %.0fmm) ===" % rainfall_mm)
    print(f"{'':24s} {'Today (CopDEM, burned)':>26s} {'FABDEM+obstruction, burned':>28s}")
    print(f"{'Area >2cm (%)':24s} {area_current:26.1f} {area_fabdem:28.1f}")
    print(f"{'Max depth (m)':24s} {max_current:26.2f} {max_fabdem:28.2f}")
    print(f"{'Pixels >1m depth':24s} {n_extreme_current:26d} {n_extreme_fabdem:28d}")
    print(f"\nCorrelation between the two depth maps: {corr:.3f}")
    print(f"RMSE between the two depth maps: {rmse:.3f} m")
    print(f"Pixels that moved by >5cm: {frac_pixels_changed_gt_5cm:.1f}%")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    Image.fromarray(depth_to_rgba(depth_current), mode="RGBA").save(OUT_DIR / f"depth_current_{rainfall_mm:.0f}mm.png")
    Image.fromarray(depth_to_rgba(depth_fabdem), mode="RGBA").save(OUT_DIR / f"depth_fabdem_{rainfall_mm:.0f}mm.png")

    # Signed diff visualization: blue = FABDEM version is DEEPER here,
    # red = FABDEM version is SHALLOWER here, white = ~no change.
    diff_clip = np.clip(diff, -0.3, 0.3)
    diff_norm = (diff_clip + 0.3) / 0.6
    diff_rgb = np.zeros((*diff.shape, 3), dtype=np.uint8)
    diff_rgb[..., 0] = ((1 - diff_norm) * 255).astype(np.uint8)  # red where shallower
    diff_rgb[..., 1] = (np.minimum(diff_norm, 1 - diff_norm) * 2 * 255).astype(np.uint8)
    diff_rgb[..., 2] = (diff_norm * 255).astype(np.uint8)  # blue where deeper
    Image.fromarray(diff_rgb, mode="RGB").save(OUT_DIR / f"depth_diff_{rainfall_mm:.0f}mm.png")

    terrain_diff = dem_cleaned_burned - dem_burned_current
    print(f"\nTerrain itself changed by: mean={terrain_diff.mean():+.2f}m, "
          f"p10={np.percentile(terrain_diff, 10):+.2f}m, p90={np.percentile(terrain_diff, 90):+.2f}m, "
          f"max abs change={np.max(np.abs(terrain_diff)):.2f}m")

    print(f"\nSaved comparison PNGs -> {OUT_DIR}")
    print("(depth_current / depth_fabdem / depth_diff -- open and look before deciding anything)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Prototype: FABDEM-based terrain for the Pluvial Flood Simulator")
    parser.add_argument("--rainfall-mm", type=float, default=60.0)
    args = parser.parse_args()
    run(rainfall_mm=args.rainfall_mm)
