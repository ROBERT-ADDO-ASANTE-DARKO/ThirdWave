"""
gem15_3d_terrain_plot.py — quick static 3D surface render of the pilot
district's GEM-15 v1.1 DTM (the bare-earth elevation source
geospatial_vulnerability.py was swapped to -- see that file's docstring).

Standalone investigation script, not wired into the production pipeline.
Reuses _read_gem15_window()/_make_transform() unchanged so this renders
exactly the same elevation values the scoring pipeline actually reads.

render(..., show_buildings=True) extrudes OSM building footprints onto the
terrain (landmark-scale crops only -- see GHANA_EXTRACT_PATH's own
comment). Buildings come from a local Geofabrik Ghana extract when
downloaded (fast, reliable), falling back to live Overpass otherwise (the
public instances were down/rate-limited across every mirror tried for an
extended stretch of this project's development, which is why the local
extract is the preferred path).

Usage
-----
    python3 gem15_3d_terrain_plot.py
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import numpy as np
import requests
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LightSource
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

from geospatial_vulnerability import _make_transform, _read_gem15_window

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

HERE = Path(__file__).parent
GRID_N = 180  # coarser than the production 2200-cell grid -- plenty for a visual, keeps the render fast

# Pilot district's overall extent (union of the 11 risk_zones.json zones,
# same bbox diff_gem15_all_zones.py uses), padded slightly.
_PILOT_PAD = 0.01
PILOT_BBOX = (-0.427612 - _PILOT_PAD, 5.469727 - _PILOT_PAD, -0.175110 + _PILOT_PAD, 5.808257 + _PILOT_PAD)

# Same Overpass instance/retry spirit as backend/routers/flood3d.py's
# _fetch_local_buildings -- that one fails fast (no retry) because it's on
# a live request's budget; this script isn't, so it retries across mirrors
# instead of just giving up on the main public instance's well-documented
# flakiness (hit mid-session: overpass-api.de 502'd 3x in a row while
# overpass.kumi.systems answered immediately).
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
M_PER_DEG_LAT = 111_320.0
# Only worth doing for a close-up crop -- a multi-km district bbox would
# return thousands of footprints too small to read as anything but noise
# at this render's scale, and would make the Overpass query itself far
# slower/likelier to fail. Callers opting in (show_buildings=True) are
# expected to already be passing a landmark-scale bbox, not a district one.
BUILDING_FILL_COLOR = (176 / 255, 164 / 255, 148 / 255, 0.92)  # matches
# frontend/src/pages/planning/FloodView3D.tsx's BUILDING_FILL_COLOR, so the
# static renders and the live 3D view read as the same visual language.
BUILDING_LINE_COLOR = (120 / 255, 110 / 255, 95 / 255, 1.0)  # matches that
# same file's BUILDING_LINE_COLOR.

# Geofabrik's Ghana country extract (not committed -- see .gitignore's
# risk_engine/cache/ rule -- download with:
#   curl -L -o cache/ghana-latest.osm.pbf https://download.geofabrik.de/africa/ghana-latest.osm.pbf
# ~110MB). Primary building source when present: a local pyrosm query
# against this file is both faster and far more reliable than the public
# Overpass instances below, which were down/rate-limited across every
# mirror tried (overpass-api.de, kumi.systems, osm.ch, nchc.org.tw,
# private.coffee) for an extended stretch this session. Live Overpass
# stays as the fallback for anyone who hasn't downloaded the extract.
GHANA_EXTRACT_PATH = HERE / "cache" / "ghana-latest.osm.pbf"


def _fetch_bbox_buildings_local(bbox) -> list[list[list[float]]] | None:
    """Building footprints from the local Ghana extract -- returns None
    (not []) when the extract file isn't present, so the caller can fall
    back to live Overpass instead of silently reporting zero buildings for
    an area that may well have some."""
    if not GHANA_EXTRACT_PATH.exists():
        return None
    from pyrosm import OSM

    minlon, minlat, maxlon, maxlat = bbox
    osm = OSM(str(GHANA_EXTRACT_PATH), bounding_box=[minlon, minlat, maxlon, maxlat])
    gdf = osm.get_buildings()
    buildings = []
    for geom in gdf.geometry:
        polys = geom.geoms if geom.geom_type == "MultiPolygon" else [geom]
        for poly in polys:
            coords = list(poly.exterior.coords)
            if len(coords) >= 3:
                buildings.append([[lon, lat] for lon, lat in coords])
    return buildings


def _fetch_bbox_buildings(bbox) -> list[list[list[float]]]:
    minlon, minlat, maxlon, maxlat = bbox
    query = f'[out:json][timeout:25];way["building"]({minlat},{minlon},{maxlat},{maxlon});out geom;'
    headers = {"User-Agent": "ThirdWave-risk_engine/1.0"}
    elements = []
    attempts = [(url, i) for i in range(2) for url in OVERPASS_URLS]  # try each
    # mirror before re-trying the first one a second time
    for n, (url, _) in enumerate(attempts):
        try:
            resp = requests.post(url, data=query, headers=headers, timeout=30)
            resp.raise_for_status()
            elements = resp.json().get("elements", [])
            break
        except Exception as e:
            log.warning("Overpass buildings fetch via %s failed (attempt %d/%d): %s", url, n + 1, len(attempts), e)
            if n == len(attempts) - 1:
                return []
            time.sleep(5)
    buildings = []
    for e in elements:
        geom = e.get("geometry")
        if not geom or len(geom) < 3:
            continue
        buildings.append([[pt["lon"], pt["lat"]] for pt in geom])
    return buildings


def _footprint_area_m2(coords: list[list[float]], lat0: float) -> float:
    """Same planar-shoelace heuristic as backend/routers/flood3d.py's own
    _footprint_area_m2 -- kept identical so a building's estimated height
    here matches what the live 3D view would show for the same footprint."""
    m_per_deg_lon = M_PER_DEG_LAT * np.cos(np.radians(lat0))
    xs = [c[0] * m_per_deg_lon for c in coords]
    ys = [c[1] * M_PER_DEG_LAT for c in coords]
    area = 0.0
    n = len(coords)
    for i in range(n):
        x1, y1 = xs[i], ys[i]
        x2, y2 = xs[(i + 1) % n], ys[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


def _building_polys(buildings: list[list[list[float]]], lat0: float, elev_at) -> list[np.ndarray]:
    """Extrudes each OSM footprint into wall + roof faces for Poly3DCollection.
    Height is the same footprint-area heuristic flood3d.py uses (4-16m,
    scaled off sqrt(area)) -- OSM rarely has real building:height for Accra,
    so this is an estimate, not survey data, same caveat the live view
    already carries."""
    faces = []
    for coords in buildings:
        area = _footprint_area_m2(coords, lat0)
        height = float(np.clip(np.sqrt(max(area, 1.0)) * 0.5, 4.0, 16.0))
        base = [(lon, lat, elev_at(lon, lat)) for lon, lat in coords]
        roof = [(lon, lat, z + height) for lon, lat, z in base]
        faces.append(np.array(roof))
        n = len(base)
        for i in range(n):
            j = (i + 1) % n
            wall = [base[i], base[j], roof[j], roof[i]]
            faces.append(np.array(wall))
    return faces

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


def render(bbox, title: str, out_png: Path, vert_exag: float = 0.00015, show_buildings: bool = False,
           markers: list[tuple[float, float, str, str]] | None = None):
    minlon, minlat, maxlon, maxlat = bbox
    aspect = (maxlon - minlon) / (maxlat - minlat)
    cols = GRID_N
    rows = int(GRID_N / aspect)
    shape = (rows, cols)
    transform = _make_transform(bbox, shape)

    log.info("Fetching GEM-15 DTM for %s, %dx%d grid ...", title, rows, cols)
    elev = _read_gem15_window(bbox, shape, transform)
    log.info("elevation: min=%.1f max=%.1f median=%.1f", np.nanmin(elev), np.nanmax(elev), np.nanmedian(elev))

    def elev_at(lon, lat):
        col = int(np.clip((lon - minlon) / (maxlon - minlon) * (cols - 1), 0, cols - 1))
        row = int(np.clip((maxlat - lat) / (maxlat - minlat) * (rows - 1), 0, rows - 1))
        return float(elev[row, col])

    lons = np.linspace(minlon, maxlon, cols)
    lats = np.linspace(maxlat, minlat, rows)  # row 0 = north
    X, Y = np.meshgrid(lons, lats)

    ls = LightSource(azdeg=315, altdeg=45)
    rgb = ls.shade(elev, cmap=plt.cm.terrain, vert_exag=vert_exag, blend_mode="soft")

    fig = plt.figure(figsize=(12, 9))
    ax = fig.add_subplot(111, projection="3d")
    # mplot3d's default depth-sorting only approximates z-order per artist
    # (not per-pixel), which silently hides a separately-added
    # Poly3DCollection (buildings) behind an opaque plot_surface regardless
    # of true depth -- confirmed by a diagnostic render where a building box
    # floating 200m above the terrain still didn't show. computed_zorder =
    # False switches to explicit, manually-assigned zorder across artists,
    # which is matplotlib's own documented fix for mixing a surface with
    # overlaid 3D objects.
    ax.computed_zorder = False
    surf = ax.plot_surface(
        X, Y, elev, facecolors=rgb, rstride=1, cstride=1,
        linewidth=0, antialiased=True, shade=False,
    )
    surf.set_zorder(1)

    n_buildings = 0
    if show_buildings:
        lat0 = (minlat + maxlat) / 2
        buildings = _fetch_bbox_buildings_local(bbox)
        source = "local Ghana extract"
        if buildings is None:
            buildings = _fetch_bbox_buildings(bbox)
            source = "live Overpass"
        n_buildings = len(buildings)
        log.info("fetched %d OSM building footprints (%s)", n_buildings, source)
        if buildings:
            faces = _building_polys(buildings, lat0, elev_at)
            coll = Poly3DCollection(faces, facecolor=BUILDING_FILL_COLOR, edgecolor=BUILDING_LINE_COLOR, linewidths=0.3)
            coll.set_zorder(2)
            ax.add_collection3d(coll)

    if markers:
        # Small fixed lift above the terrain surface so a marker doesn't
        # z-fight with plot_surface at its own exact elevation -- same
        # computed_zorder=False + explicit zorder discipline as the
        # buildings collection above, just a per-point offset instead of
        # extruded geometry.
        marker_lift = (np.nanmax(elev) - np.nanmin(elev)) * 0.01 + 2.0
        seen_labels = set()
        for lon, lat, color, label in markers:
            z = elev_at(lon, lat) + marker_lift
            ax.scatter(
                [lon], [lat], [z], color=color, s=50, edgecolor="black", linewidth=0.5,
                depthshade=False, zorder=3, label=(label if label not in seen_labels else None),
            )
            seen_labels.add(label)
        ax.legend(loc="upper left", fontsize=8, framealpha=0.85)

    ax.set_zlabel("Elevation (m)")
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    ax.view_init(elev=55, azim=-60)
    ax.set_box_aspect((aspect, 1, 0.35))
    buildings_note = f"  ·  {n_buildings} OSM buildings (estimated height)" if show_buildings else ""
    markers_note = f"  ·  {len(markers)} GARID sites" if markers else ""
    fig.suptitle(
        f"{title} -- GEM-15 v1.1 bare-earth DTM\n"
        f"min={np.nanmin(elev):.1f}m  max={np.nanmax(elev):.1f}m  median={np.nanmedian(elev):.1f}m{buildings_note}{markers_note}",
        fontsize=13,
    )
    fig.tight_layout()
    fig.savefig(out_png, dpi=130)
    plt.close(fig)
    log.info("saved -> %s", out_png)


# Kwame Nkrumah Circle (geocoded via Nominatim, same point the earlier
# one-off render used: lon=-0.215, lat=5.5695), padded tight enough to stay
# landmark-scale -- this is the demo crop for show_buildings=True, not the
# district-wide renders below (see that flag's own docstring note on why).
_CIRCLE_CENTER = (-0.215, 5.5695)
_CIRCLE_PAD = 0.006
CIRCLE_BBOX = (
    _CIRCLE_CENTER[0] - _CIRCLE_PAD, _CIRCLE_CENTER[1] - _CIRCLE_PAD,
    _CIRCLE_CENTER[0] + _CIRCLE_PAD, _CIRCLE_CENTER[1] + _CIRCLE_PAD,
)


def _garid_markers() -> list[tuple[float, float, str, str]]:
    """(lon, lat, color, category) for each GARID site already scored by
    garid_sites_risk_crossref.py -- same CAT_COLORS/category labels as that
    script's own 2D map, reused (not redefined) so the two stay visually
    consistent. Requires that script to have been run at least once (its
    data/garid_sites_risk_crossref.json committed to the repo)."""
    import json
    from garid_sites_risk_crossref import CAT_COLORS

    data = json.loads((HERE / "data" / "garid_sites_risk_crossref.json").read_text())
    return [(s["lon"], s["lat"], CAT_COLORS[s["category"]], s["category"]) for s in data["sites"]]


def main():
    render(PILOT_BBOX, "Ablekuma Central pilot district", HERE / "data" / "gem15_pilot_3d_terrain.png")
    render(
        ASUOGYAMAN_BBOX, "Asuogyaman (Akosombo/Kpong dam, Lake Volta)",
        HERE / "data" / "gem15_asuogyaman_3d_terrain.png", vert_exag=0.00008,
    )
    render(
        CIRCLE_BBOX, "Kwame Nkrumah Circle",
        HERE / "data" / "gem15_kwame_nkrumah_circle_3d_terrain.png", vert_exag=0.0002,
        show_buildings=True,
    )
    render(
        PILOT_BBOX, "GARID project sites over the pilot district",
        HERE / "data" / "gem15_garid_sites_3d_terrain.png", markers=_garid_markers(),
    )


if __name__ == "__main__":
    main()
