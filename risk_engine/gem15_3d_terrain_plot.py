"""
gem15_3d_terrain_plot.py — quick static 3D surface render of the pilot
district's GEM-15 v1.1 DTM (the bare-earth elevation source
geospatial_vulnerability.py was swapped to -- see that file's docstring).

Standalone investigation script, not wired into the production pipeline.
Reuses _read_gem15_window()/_make_transform() unchanged so this renders
exactly the same elevation values the scoring pipeline actually reads.

Usage
-----
    python3 gem15_3d_terrain_plot.py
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
GRID_N = 180  # coarser than the production 1013-cell grid -- plenty for a visual, keeps the render fast

# Pilot district's overall extent (union of the 7 risk_zones.json zones,
# same bbox diff_gem15_all_zones.py uses), padded slightly.
_PILOT_PAD = 0.01
PILOT_BBOX = (-0.427612 - _PILOT_PAD, 5.469727 - _PILOT_PAD, -0.175360 + _PILOT_PAD, 5.613871 + _PILOT_PAD)

# Asuogyaman district's FULL admin extent (gha_admin2.geojson adm2_name ==
# "Asuogyaman" total_bounds) stretches ~48km N-S along the whole lake, which
# renders as a near-flat sliver with the dam's hills squeezed into one
# corner. Cropped instead to a square window centered on the actual peak
# pixel (404.95m at lon=0.0042, lat=6.2165 -- confirmed by argmax over the
# full district, matching the real Akosombo dam/hills location) so the
# interesting relief fills the frame.
_AKOSOMBO_PEAK = (0.004232, 6.216513)
_AKOSOMBO_PAD = 0.09
ASUOGYAMAN_BBOX = (
    _AKOSOMBO_PEAK[0] - _AKOSOMBO_PAD, _AKOSOMBO_PEAK[1] - _AKOSOMBO_PAD,
    _AKOSOMBO_PEAK[0] + _AKOSOMBO_PAD, _AKOSOMBO_PEAK[1] + _AKOSOMBO_PAD,
)


def render(bbox, title: str, out_png: Path, vert_exag: float = 0.00015):
    minlon, minlat, maxlon, maxlat = bbox
    aspect = (maxlon - minlon) / (maxlat - minlat)
    cols = GRID_N
    rows = int(GRID_N / aspect)
    shape = (rows, cols)
    transform = _make_transform(bbox, shape)

    log.info("Fetching GEM-15 DTM for %s, %dx%d grid ...", title, rows, cols)
    elev = _read_gem15_window(bbox, shape, transform)
    log.info("elevation: min=%.1f max=%.1f median=%.1f", np.nanmin(elev), np.nanmax(elev), np.nanmedian(elev))

    lons = np.linspace(minlon, maxlon, cols)
    lats = np.linspace(maxlat, minlat, rows)  # row 0 = north
    X, Y = np.meshgrid(lons, lats)

    ls = LightSource(azdeg=315, altdeg=45)
    rgb = ls.shade(elev, cmap=plt.cm.terrain, vert_exag=vert_exag, blend_mode="soft")

    fig = plt.figure(figsize=(12, 9))
    ax = fig.add_subplot(111, projection="3d")
    ax.plot_surface(
        X, Y, elev, facecolors=rgb, rstride=1, cstride=1,
        linewidth=0, antialiased=True, shade=False,
    )
    ax.set_zlabel("Elevation (m)")
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    ax.view_init(elev=55, azim=-60)
    ax.set_box_aspect((aspect, 1, 0.35))
    fig.suptitle(
        f"{title} -- GEM-15 v1.1 bare-earth DTM\n"
        f"min={np.nanmin(elev):.1f}m  max={np.nanmax(elev):.1f}m  median={np.nanmedian(elev):.1f}m",
        fontsize=13,
    )
    fig.tight_layout()
    fig.savefig(out_png, dpi=130)
    plt.close(fig)
    log.info("saved -> %s", out_png)


def main():
    render(PILOT_BBOX, "Ablekuma Central pilot district", HERE / "data" / "gem15_pilot_3d_terrain.png")
    render(
        ASUOGYAMAN_BBOX, "Asuogyaman (Akosombo/Kpong dam, Lake Volta)",
        HERE / "data" / "gem15_asuogyaman_3d_terrain.png", vert_exag=0.00008,
    )


if __name__ == "__main__":
    main()
