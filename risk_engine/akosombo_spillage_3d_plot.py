"""
akosombo_spillage_3d_plot.py — static 3D plot of the 2023 Akosombo/Kpong
dam-spillage flood, draping the REAL observed Sentinel-2 MNDWI water extent
(dam_spillage_s2_mndwi.py, see that module's docstring for the method and
caveats) over GEM-15 v1.1 bare-earth terrain -- same hillshaded 3D-surface
style as gem15_3d_terrain_plot.py's render(), one PNG per phase
(baseline/peak/recession), all three reusing a single terrain fetch.

Standalone investigation script, not wired into the production pipeline.
Needs AKOSOMBO-DAM-SPILLAGE-2023-09-15_masks.npz to already exist (run
dam_spillage_s2_mndwi.py first if it doesn't).

Honesty notes carried over from the live 3D Flood View's historical-event
mode (backend/routers/flood3d.py):
  - MNDWI gives binary wet/dry extent per pixel, not depth -- the water
    surface here is draped at a fixed nominal height above terrain (not a
    measured water level), same as that view's HISTORICAL_WATER_ELEVATION.
  - Every scene has some cloud cover; cloud/cloud-shadow pixels are masked
    out and excluded, so the flooded area shown -- especially at peak -- is
    a LOWER BOUND, not the full extent (see the npz's own summary.json).

Usage
-----
    python3 akosombo_spillage_3d_plot.py
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LightSource

from geospatial_vulnerability import _make_transform, _read_gem15_window

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

HERE = Path(__file__).parent
GRID_N = 180  # same resolution convention as gem15_3d_terrain_plot.py

# Same AOI dam_spillage_s2_mndwi.py used for this event, so the water masks
# line up exactly with the terrain grid fetched here.
BBOX = (0.35, 6.00, 0.50, 6.15)
MASKS_PATH = HERE / "data" / "dam_spillage_s2" / "AKOSOMBO-DAM-SPILLAGE-2023-09-15_masks.npz"
PHASE_DATES = {"baseline": "2022-12-29", "peak": "2023-10-15", "recession": "2023-11-29"}
PHASE_LABELS = {
    "baseline": "baseline (dry-season reference)",
    "peak": "peak (6 days into the flood)",
    "recession": "recession",
}

WATER_COLOR = (0.95, 0.15, 0.05, 0.95)  # RGBA painted onto wet terrain cells --
# deliberately a hot red/orange, NOT blue: plt.cm.terrain already renders low
# elevation (this AOI's river valley, where the flood actually is) as blue,
# so a blue water overlay was indistinguishable from the terrain's own
# low-elevation coloring -- confirmed by eye on the first render. Red has no
# overlap with the terrain colormap at any elevation, so it stays visible
# regardless of what's underneath.
VERT_EXAG = 0.0003  # LightSource shading parameter only (hillshade realism) --
# does NOT scale the actual plotted elevation, see gem15_3d_terrain_plot.py's
# own docstring on this; tuned empirically for this AOI's relief.


def _resample_mask_to_grid(mask: np.ndarray, mask_bbox, rows: int, cols: int, target_bbox) -> np.ndarray:
    """Nearest-neighbor resample a boolean mask from its own (finer, ~50m)
    lon/lat grid onto this plot's (rows, cols) terrain grid -- same
    windowing approach backend/routers/flood3d.py's historical-event water
    uses, just simplified since both grids share this script's own BBOX."""
    minlon, minlat, maxlon, maxlat = mask_bbox
    m_rows, m_cols = mask.shape
    t_minlon, t_minlat, t_maxlon, t_maxlat = target_bbox
    lons = np.linspace(t_minlon, t_maxlon, cols)
    lats = np.linspace(t_maxlat, t_minlat, rows)  # row 0 = north, matches render()'s convention
    col_idx = np.clip(((lons - minlon) / (maxlon - minlon) * m_cols).astype(int), 0, m_cols - 1)
    row_idx = np.clip(((maxlat - lats) / (maxlat - minlat) * m_rows).astype(int), 0, m_rows - 1)
    return mask[np.ix_(row_idx, col_idx)]


def render_phase(elev, X, Y, rgb, aspect, water_mask, phase, cloud_pct, out_png):
    # Recolors wet cells directly on the SAME terrain surface, rather than
    # drawing a second floating surface at a bumped-up height -- tried the
    # latter first and mplot3d's painter's-algorithm depth sorting (it has
    # no real z-buffer) rendered the water surface almost entirely BEHIND
    # the terrain for this AOI's long, winding river valley, since the two
    # surfaces overlap across most of the grid. Recoloring in place has no
    # z-order to get wrong (there's only one surface), at the honest cost
    # of not showing water as "raised" above ground -- true for the data
    # anyway, since MNDWI gives no real depth to raise it by.
    rgb_with_water = rgb.copy()
    rgb_with_water[water_mask] = WATER_COLOR

    fig = plt.figure(figsize=(12, 9))
    ax = fig.add_subplot(111, projection="3d")
    ax.plot_surface(X, Y, elev, facecolors=rgb_with_water, rstride=1, cstride=1, linewidth=0, antialiased=True, shade=False)
    ax.set_zlabel("Elevation (m)")
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    ax.view_init(elev=55, azim=-60)
    ax.set_box_aspect((aspect, 1, 0.35))

    wet_pct = 100 * float(water_mask.mean())
    lower_bound_note = f" (LOWER BOUND -- {cloud_pct:.0f}% of this scene was cloud-masked)" if cloud_pct > 0 else ""
    fig.suptitle(
        f"2023 Akosombo/Kpong Dam spillage -- {PHASE_LABELS[phase]}, {PHASE_DATES[phase]}\n"
        f"GEM-15 terrain + Sentinel-2 MNDWI observed flood extent (binary, not depth)\n"
        f"{wet_pct:.1f}% of this view flooded{lower_bound_note}",
        fontsize=12,
    )
    fig.tight_layout()
    fig.savefig(out_png, dpi=130)
    plt.close(fig)
    log.info("saved -> %s", out_png)


def main():
    minlon, minlat, maxlon, maxlat = BBOX
    aspect = (maxlon - minlon) / (maxlat - minlat)
    cols = GRID_N
    rows = int(GRID_N / aspect)
    shape = (rows, cols)
    transform = _make_transform(BBOX, shape)

    log.info("Fetching GEM-15 DTM for Akosombo dam-spillage AOI, %dx%d grid ...", rows, cols)
    elev = _read_gem15_window(BBOX, shape, transform)
    log.info("elevation: min=%.1f max=%.1f median=%.1f", np.nanmin(elev), np.nanmax(elev), np.nanmedian(elev))

    lons = np.linspace(minlon, maxlon, cols)
    lats = np.linspace(maxlat, minlat, rows)  # row 0 = north
    X, Y = np.meshgrid(lons, lats)

    ls = LightSource(azdeg=315, altdeg=45)
    rgb = ls.shade(elev, cmap=plt.cm.terrain, vert_exag=VERT_EXAG, blend_mode="soft")

    d = np.load(MASKS_PATH)
    mask_bbox = tuple(float(v) for v in d["bbox"])
    import json
    summary = json.loads((HERE / "data" / "dam_spillage_s2" / "AKOSOMBO-DAM-SPILLAGE-2023-09-15_summary.json").read_text())

    for phase in ("baseline", "peak", "recession"):
        mask = d[f"water_{phase}"]
        water_grid = _resample_mask_to_grid(mask, mask_bbox, rows, cols, BBOX)
        cloud_pct = summary["aoi_cloud_masked_pct"].get(phase, 0.0)
        out_png = HERE / "data" / f"akosombo_spillage_{phase}_3d_terrain.png"
        render_phase(elev, X, Y, rgb, aspect, water_grid, phase, cloud_pct, out_png)


if __name__ == "__main__":
    main()
