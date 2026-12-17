"""
dam_spillage_3d_plot.py — static 3D plots of dam-spillage floods, draping
the REAL observed Sentinel-2 MNDWI water extent (dam_spillage_s2_mndwi.py,
see that module's docstring for the method and caveats) over GEM-15 v1.1
bare-earth terrain -- same hillshaded 3D-surface style as
gem15_3d_terrain_plot.py's render(). One PNG per phase (baseline/peak/
recession) per event, each event's three phases reusing a single terrain
fetch. Generalizes what was originally a single-event script
(akosombo_spillage_3d_plot.py) to also cover both Weija events, the same
way dam_spillage_s2_mndwi.py itself handles multiple events through one
shared function.

Standalone investigation script, not wired into the production pipeline.
Needs each event's own {event_id}_masks.npz + {event_id}_summary.json to
already exist (run dam_spillage_s2_mndwi.py first if they don't).

Honesty notes carried over from the live 3D Flood View's historical-event
mode (backend/routers/flood3d.py):
  - MNDWI gives binary wet/dry extent per pixel, not depth -- there's no
    real water-surface height to raise above terrain, so wet cells are
    recolored directly on the terrain surface itself rather than drawn as
    a separate raised layer (also sidesteps a real mplot3d depth-sorting
    bug hit on the first attempt at this -- see render_phase's docstring).
  - Every scene has some cloud cover; cloud/cloud-shadow pixels are masked
    out and excluded, so the flooded area shown -- especially at peak -- is
    a LOWER BOUND, not the full extent (see each event's own summary.json).

Usage
-----
    python3 dam_spillage_3d_plot.py
"""

from __future__ import annotations

import json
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
DATA_DIR = HERE / "data" / "dam_spillage_s2"
GRID_N = 180  # same resolution convention as gem15_3d_terrain_plot.py

WATER_COLOR = (0.95, 0.15, 0.05, 0.95)  # RGBA painted onto wet terrain cells --
# deliberately a hot red/orange, NOT blue: plt.cm.terrain renders low
# elevation (where a flood actually sits, e.g. a river valley) as blue, so a
# blue water overlay was indistinguishable from the terrain's own
# low-elevation coloring -- confirmed by eye on the first Akosombo render.
# Red has no overlap with the terrain colormap at any elevation.

# Each event's own AOI bbox (same one dam_spillage_s2_mndwi.py used, so the
# water masks line up exactly with the terrain grid fetched here) and a
# vert_exag tuned for that AOI's relief (LightSource shading only -- does
# NOT scale the actual plotted elevation, see gem15_3d_terrain_plot.py's own
# docstring on this).
EVENTS = {
    "AKOSOMBO-DAM-SPILLAGE-2023-09-15": {
        "title": "2023 Akosombo/Kpong Dam spillage",
        "bbox": (0.35, 6.00, 0.50, 6.15),
        "out_prefix": "akosombo_spillage",
        "vert_exag": 0.0003,
    },
    "WEIJA-DAM-FLOOD-2020-10-11": {
        "title": "Weija Dam spillage (Tetegu / Weija Gbawe, Oct 2020)",
        "bbox": (-0.325, 5.518, -0.283, 5.560),
        "out_prefix": "weija_spillage_2020",
        "vert_exag": 0.0003,
    },
    "WEIJA-DAM-FLOOD-2017-03": {
        "title": "Weija Dam spillage (Tetegu / Oblogo, March 2017)",
        "bbox": (-0.325, 5.518, -0.283, 5.560),
        "out_prefix": "weija_spillage_2017",
        "vert_exag": 0.0003,
    },
}


def _resample_mask_to_grid(mask: np.ndarray, mask_bbox, rows: int, cols: int, target_bbox) -> np.ndarray:
    """Nearest-neighbor resample a boolean mask from its own (finer, ~50m)
    lon/lat grid onto this plot's (rows, cols) terrain grid -- same
    windowing approach backend/routers/flood3d.py's historical-event water
    uses, just simplified since both grids share one event's own bbox."""
    minlon, minlat, maxlon, maxlat = mask_bbox
    m_rows, m_cols = mask.shape
    t_minlon, t_minlat, t_maxlon, t_maxlat = target_bbox
    lons = np.linspace(t_minlon, t_maxlon, cols)
    lats = np.linspace(t_maxlat, t_minlat, rows)  # row 0 = north, matches render()'s convention
    col_idx = np.clip(((lons - minlon) / (maxlon - minlon) * m_cols).astype(int), 0, m_cols - 1)
    row_idx = np.clip(((maxlat - lats) / (maxlat - minlat) * m_rows).astype(int), 0, m_rows - 1)
    return mask[np.ix_(row_idx, col_idx)]


def render_phase(elev, X, Y, rgb, aspect, water_mask, title, phase, phase_date, cloud_pct, out_png):
    # Recolors wet cells directly on the SAME terrain surface, rather than
    # drawing a second floating surface at a bumped-up height -- tried the
    # latter first (for Akosombo) and mplot3d's painter's-algorithm depth
    # sorting (it has no real z-buffer) rendered the water surface almost
    # entirely BEHIND the terrain wherever the two surfaces overlap across
    # most of the grid, as they do for a long winding river valley.
    # Recoloring in place has no z-order to get wrong (there's only one
    # surface), at the honest cost of not showing water as "raised" above
    # ground -- true for the data anyway, since MNDWI gives no real depth
    # to raise it by.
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
        f"{title} -- {phase}, {phase_date}\n"
        f"GEM-15 terrain + Sentinel-2 MNDWI observed flood extent (binary, not depth)\n"
        f"{wet_pct:.1f}% of this view flooded{lower_bound_note}",
        fontsize=12,
    )
    fig.tight_layout()
    fig.savefig(out_png, dpi=130)
    plt.close(fig)
    log.info("saved -> %s", out_png)


def render_event(event_id: str, cfg: dict):
    bbox = cfg["bbox"]
    minlon, minlat, maxlon, maxlat = bbox
    aspect = (maxlon - minlon) / (maxlat - minlat)
    cols = GRID_N
    rows = int(GRID_N / aspect)
    shape = (rows, cols)
    transform = _make_transform(bbox, shape)

    log.info("[%s] Fetching GEM-15 DTM, %dx%d grid ...", event_id, rows, cols)
    elev = _read_gem15_window(bbox, shape, transform)
    log.info("[%s] elevation: min=%.1f max=%.1f median=%.1f", event_id, np.nanmin(elev), np.nanmax(elev), np.nanmedian(elev))

    lons = np.linspace(minlon, maxlon, cols)
    lats = np.linspace(maxlat, minlat, rows)  # row 0 = north
    X, Y = np.meshgrid(lons, lats)

    ls = LightSource(azdeg=315, altdeg=45)
    rgb = ls.shade(elev, cmap=plt.cm.terrain, vert_exag=cfg["vert_exag"], blend_mode="soft")

    d = np.load(DATA_DIR / f"{event_id}_masks.npz")
    mask_bbox = tuple(float(v) for v in d["bbox"])
    summary = json.loads((DATA_DIR / f"{event_id}_summary.json").read_text())

    for phase in ("baseline", "peak", "recession"):
        mask = d[f"water_{phase}"]
        water_grid = _resample_mask_to_grid(mask, mask_bbox, rows, cols, bbox)
        phase_date = summary["scene_dates"][phase]
        cloud_pct = summary["aoi_cloud_masked_pct"].get(phase, 0.0)
        out_png = HERE / "data" / f"{cfg['out_prefix']}_{phase}_3d_terrain.png"
        render_phase(elev, X, Y, rgb, aspect, water_grid, cfg["title"], phase, phase_date, cloud_pct, out_png)


def main():
    for event_id, cfg in EVENTS.items():
        render_event(event_id, cfg)


if __name__ == "__main__":
    main()
