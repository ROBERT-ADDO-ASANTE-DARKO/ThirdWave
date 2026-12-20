"""
garid_sites_risk_crossref.py -- gap analysis: do GARID's planned flood-
mitigation / sanitation / community-upgrading sites (Greater Accra
Resilient and Integrated Development project) actually sit in the
highest-vulnerability zones this project's own risk grid identifies, or
elsewhere?

Input: data/GARID SITES.kml -- a Google Earth project layer the user
exported directly from GARID's own published project map (24 placemarks:
dredging sections, detention ponds, an interceptor weir, two bridges to
be raised, drainage lining repairs, dumpsite capping, a transfer station,
and four low-income "participatory upgrading" areas: Old Fadama
Residential, Alogboshie, Akweteyman, Nima). Its own <description> groups
these into three GARID workstreams, reproduced here as CATEGORY so this
script's categorization is traceable to that source text, not invented:
    1. Climate Resilient Drainage and Flood Mitigation Measures
    2. Solid Waste management Capacity Improvement
    3. Participatory Upgrading of Targeted Flood Prone Low-income Communities

Reference: data/pilot_risk_grid.geojson -- the 500m RiskZone grid
(risk_grid.py), already computed from Sentinel-1 SAR water occurrence +
GEM-15 bare-earth elevation + ESA WorldCover. For each GARID site, this
script finds the overlapping grid cell(s) (area-weighted mean score for
polygons, length-weighted for lines, nearest cell for points) and reports
its vulnerability score -- or, honestly, "no data" if the site sits
outside the grid's actual modeled extent instead of guessing one.

First run of this script (grid = the original 7 pilot assemblies, topping
out at lat 5.6127) found 13 of 25 GARID sites OUT_OF_COVERAGE -- north of
that line. The initial assumption that they'd all fall in "Ayawaso West
Municipal" was wrong: real OCHA ADM2 point-in-polygon checks (not a
guess) showed they actually span 4 different assemblies -- Ga East
(Agbogba, Pantang dumpsite, GAEC transfer station, all 3 detention
ponds, Alogboshie), Ga Central Municipal (the Anyaa sites, Abofu), Ga
North Municipal (Haatso), and Okaikwei North Municipal (Drainage Lining
Repairs, Akweteyman) -- none of which is Ayawaso West at all. PILOT_ZONES
now includes all 4, so every site resolves to a real score; this
out-of-coverage handling is kept so a *future* GARID site/region that
still falls outside the (now 11-assembly) grid gets reported honestly
instead of silently dropped or guessed at.

Each site is also matched against data/historical_flood_events.json (this
project's own hindsight-curated, news-sourced flood log) for the nearest
documented event and its distance -- 12 of 25 sites land within 1.5km of
one, almost all clustered on the Old Fadama/Korle Lagoon/Kwame Nkrumah
Circle corridor, Accra's most-repeated flood site. See HISTORICAL_HIT_KM's
own comment for why 1.5km, and the JSON's "note" field for the full
reading (including how this lines up with the detention-pond/upstream-
siting hypothesis above).

Usage
-----
    python3 garid_sites_risk_crossref.py
"""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
import matplotlib.patheffects as pe
from shapely.geometry import Point, LineString, Polygon
from shapely.ops import unary_union

HERE = Path(__file__).parent
KML_PATH = HERE / "data" / "GARID SITES.kml"
GRID_PATH = HERE / "data" / "pilot_risk_grid.geojson"
BOUNDARY_PATH = HERE / "data" / "pilot_district_boundary.geojson"
HISTORICAL_EVENTS_PATH = HERE / "data" / "historical_flood_events.json"
OUT_JSON = HERE / "data" / "garid_sites_risk_crossref.json"
OUT_PNG = HERE / "data" / "garid_sites_risk_crossref.png"

# A site counts as "in" a documented flood's corridor, not just "in the
# same district", below this distance -- chosen from the actual gap in the
# data: the Old Fadama/Korle Lagoon/Kwame Nkrumah Circle corridor sites
# all land under 1.4km from a logged event, while the next-nearest cluster
# (Achimota 1995, Alajo, Weija, Madina/Pantang) is 2.4km+ away -- same
# district, not the same site.
HISTORICAL_HIT_KM = 1.5

NS = {"kml": "http://www.opengis.net/kml/2.2"}

# Category assignment is traceable to the KML's own <description> text
# (reproduced in the module docstring) plus each placemark's explicit
# name -- not a guess. "Car Price Site" is left UNCLEAR rather than
# force-fit: its name doesn't match any of the three workstream bullets,
# though its geometry (a haul line from the Anyaa dredging site) suggests
# it's related to category 1.
CATEGORY_1_DRAINAGE_FLOOD = {
    "Anyaa Site for Dredged materials", "Anyaa main site",
    "Proposed Material Handling site", "Abofu", "Haatso", "Agbogba",
    "Interceptor Weir Area", "Korle Lagoon area",
    "Proposed Handling Site for Dredged Materials",
    "PROPOSED SITE FOR DETENTION POND", "PROPOSED SITE FOR DETENTION POND 2",
    "PROPOSED SITE FOR DETENTION POND 1", "Section to be dredged(Part a)",
    "Bridge to be raised.", "Bridge to be raised", "Sections to be Dredged",
    "Drainage Lining Repairs",
}
CATEGORY_2_SOLID_WASTE = {
    "OLD FADAMA Commercial Area( Capping of Dumpsite)",
    "Pantang Dumpsite (Capping)", "GAEC SITE FOR TRANSFER STATION",
}
CATEGORY_3_UPGRADING = {
    "Old Fadama Residential", "Alogboshie area", "Akweteyman Area", "Nima Area",
}


def _category(name: str) -> str:
    if name in CATEGORY_1_DRAINAGE_FLOOD:
        return "1. Drainage & flood mitigation"
    if name in CATEGORY_2_SOLID_WASTE:
        return "2. Solid waste management"
    if name in CATEGORY_3_UPGRADING:
        return "3. Participatory upgrading"
    return "unclear"


def _parse_coords(text: str) -> list[tuple[float, float]]:
    pts = []
    for tok in text.split():
        parts = tok.split(",")
        if len(parts) >= 2:
            pts.append((float(parts[0]), float(parts[1])))
    return pts


def parse_kml_sites(path: Path) -> list[dict]:
    tree = ET.parse(path)
    root = tree.getroot()
    sites = []
    for pm in root.iter("{http://www.opengis.net/kml/2.2}Placemark"):
        name_el = pm.find("kml:name", NS)
        name = (name_el.text or "").strip() if name_el is not None else "(unnamed)"

        geom = None
        point_el = pm.find(".//kml:Point/kml:coordinates", NS)
        line_el = pm.find(".//kml:LineString/kml:coordinates", NS)
        poly_el = pm.find(".//kml:Polygon//kml:coordinates", NS)
        if point_el is not None:
            coords = _parse_coords(point_el.text)
            geom = Point(coords[0])
        elif line_el is not None:
            coords = _parse_coords(line_el.text)
            geom = LineString(coords)
        elif poly_el is not None:
            coords = _parse_coords(poly_el.text)
            geom = Polygon(coords)

        if geom is None:
            continue
        sites.append({"name": name, "category": _category(name), "geometry": geom})
    return sites


def _site_score(geom, grid: gpd.GeoDataFrame) -> dict:
    """Area/length-weighted mean score + level from whichever grid cells
    this site's geometry actually overlaps. Returns a dict with score=None
    if the site doesn't overlap any scored cell at all (out of coverage),
    rather than inventing a nearest-neighbour fallback."""
    if isinstance(geom, Point):
        hit = grid[grid.contains(geom)]
        if len(hit) == 0:
            # Points can land in a grid gap (min 15% boundary overlap cells
            # are kept, so coverage isn't perfectly contiguous) -- try a
            # small buffer before giving up.
            hit = grid[grid.intersects(geom.buffer(0.002))]
        if len(hit) == 0:
            return {"score": None, "level": None, "cells_overlapped": 0}
        return {
            "score": round(float(hit["score"].mean()), 1),
            "level": hit.iloc[hit["score"].values.argmax()]["level"],
            "cells_overlapped": len(hit),
        }

    weights, scores, levels = [], [], []
    for _, row in grid.iterrows():
        inter = geom.intersection(row["geometry"])
        if inter.is_empty:
            continue
        w = inter.length if isinstance(geom, LineString) else inter.area
        if w <= 0:
            continue
        weights.append(w)
        scores.append(row["score"])
        levels.append(row["level"])
    if not weights:
        return {"score": None, "level": None, "cells_overlapped": 0}
    total_w = sum(weights)
    mean_score = sum(s * w for s, w in zip(scores, weights)) / total_w
    worst_level = levels[scores.index(max(scores))]
    return {"score": round(mean_score, 1), "level": worst_level, "cells_overlapped": len(weights)}


def _rep_point(geom) -> tuple[float, float]:
    if isinstance(geom, Point):
        return geom.x, geom.y
    c = geom.centroid
    return c.x, c.y


def _haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def load_historical_events() -> list[dict]:
    """Geocoded events only -- several entries in historical_flood_events.json
    are deliberately left with lon/lat=null where the source named no specific
    site (see that file's own description), so they can't be distance-ranked."""
    data = json.loads(HISTORICAL_EVENTS_PATH.read_text(encoding="utf-8"))
    return [e for e in data["events"] if e.get("lon") is not None]


def _nearest_historical_event(lon: float, lat: float, events: list[dict]) -> dict:
    if not events:
        return {"nearest_historical_event": None, "historical_event_km": None, "near_documented_flood": False}
    best = min(events, key=lambda e: _haversine_km(lon, lat, e["lon"], e["lat"]))
    d = round(_haversine_km(lon, lat, best["lon"], best["lat"]), 2)
    return {
        "nearest_historical_event": {
            "event_id": best["event_id"], "name": best["name"], "date": best["date"],
            "location_name": best["location_name"],
        },
        "historical_event_km": d,
        "near_documented_flood": d <= HISTORICAL_HIT_KM,
    }


def main() -> None:
    sites = parse_kml_sites(KML_PATH)
    grid = gpd.read_file(GRID_PATH)
    boundary = unary_union(gpd.read_file(BOUNDARY_PATH).geometry)
    historical_events = load_historical_events()

    results = []
    for s in sites:
        lon, lat = _rep_point(s["geometry"])
        in_pilot_boundary = bool(boundary.intersects(s["geometry"]))
        sc = _site_score(s["geometry"], grid)
        hist = _nearest_historical_event(lon, lat, historical_events)
        results.append({
            "name": s["name"],
            "category": s["category"],
            "geom_type": s["geometry"].geom_type,
            "lon": round(lon, 6), "lat": round(lat, 6),
            "in_pilot_boundary": in_pilot_boundary,
            **sc,
            **hist,
        })

    scored = [r for r in results if r["score"] is not None]
    out_of_coverage = [r for r in results if r["score"] is None]
    near_flood = [r for r in results if r["near_documented_flood"]]
    scored.sort(key=lambda r: -r["score"])

    print(f"\n{len(sites)} GARID sites parsed from {KML_PATH.name}\n")
    print(f"{'name':<45} {'category':<32} {'score':>6}  level")
    for r in scored:
        print(f"{r['name'][:45]:<45} {r['category']:<32} {r['score']:>6.1f}  {r['level']}")
    if out_of_coverage:
        print(f"\n{len(out_of_coverage)} site(s) OUTSIDE current risk-grid coverage (no score available):")
        for r in out_of_coverage:
            reason = "outside pilot boundary" if not r["in_pilot_boundary"] else "inside boundary but no grid cell overlap"
            print(f"  {r['name']:<45} ({r['lat']:.4f}N, {r['lon']:.4f}E) -- {reason}")

    print(f"\n{len(near_flood)} site(s) within {HISTORICAL_HIT_KM}km of a documented historical flood:")
    for r in sorted(near_flood, key=lambda r: r["historical_event_km"]):
        ev = r["nearest_historical_event"]
        print(f"  {r['name'][:45]:<45} {r['historical_event_km']:>5.2f}km -> {ev['event_id']} ({ev['date']})")

    summary = {
        "source_kml": KML_PATH.name,
        "num_sites": len(sites),
        "num_scored": len(scored),
        "num_out_of_coverage": len(out_of_coverage),
        "num_near_documented_flood": len(near_flood),
        "sites": results,
        "note": (
            "Scores come from this project's own pilot_risk_grid.geojson (500m cells, "
            "Sentinel-1 SAR water occurrence + GEM-15 DTM + ESA WorldCover), not from GARID's "
            "own site-selection methodology, which isn't public here. All 3 proposed detention "
            "ponds and the GAEC transfer station score low (0.5-4.7, Low) -- plausible if they're "
            "sited upstream to intercept runoff before it reaches the high-risk zones downstream "
            "(Old Fadama/Korle Lagoon score High), but this script can't tell design intent from "
            "a genuine siting gap on its own. The pilot grid originally stopped at lat 5.6127 (the "
            "7 original assemblies), which put 13 of these 25 sites OUT_OF_COVERAGE; the grid was "
            "extended to 4 more assemblies (Ga East, Ga Central, Ga North, Okaikwei North) "
            "specifically so every site here would get a real score instead of a gap. "
            f"nearest_historical_event/historical_event_km/near_documented_flood come from "
            f"data/historical_flood_events.json (this project's own hindsight-curated, "
            f"news-sourced log, not an official hydrological record); near_documented_flood is "
            f"true within {HISTORICAL_HIT_KM}km, chosen from a real gap in the data -- the Old "
            "Fadama/Korle Lagoon/Kwame Nkrumah Circle corridor sites all land under 1.4km from a "
            "logged event, the next-nearest cluster (Achimota 1995, Alajo, Weija, Madina/Pantang) "
            "is 2.4km+ away. The 3 detention ponds and the transfer station -- already flagged "
            "above as plausibly sited upstream on purpose -- are also the ones with no documented "
            "flood nearby at all (nearest is ~5km), which is independent, if circumstantial, "
            "support for that reading."
        ),
    }
    OUT_JSON.write_text(json.dumps(summary, indent=2))
    print(f"\nSaved -> {OUT_JSON}")

    _plot(results, grid, boundary, historical_events)


DARK, CARD, BORDER = "#0d1117", "#161b22", "#30363d"
TEXT, MUTED = "#e6edf3", "#8b949e"
CAT_COLORS = {
    "1. Drainage & flood mitigation": "#4fc3f7",
    "2. Solid waste management": "#d4a017",
    "3. Participatory upgrading": "#ef5350",
    "unclear": "#8b949e",
}


def _plot(results, grid, boundary, historical_events) -> None:
    fig, ax = plt.subplots(figsize=(11, 10), facecolor=DARK)
    ax.set_facecolor(CARD)
    for spine in ax.spines.values():
        spine.set_edgecolor(BORDER)
    ax.tick_params(colors=MUTED, labelsize=8)

    cmap = matplotlib.colormaps["RdYlGn_r"]
    norm = mcolors.Normalize(vmin=0, vmax=100)
    grid.plot(column="score", ax=ax, cmap=cmap, norm=norm, edgecolor=BORDER, linewidth=0.2, alpha=0.85)
    gpd.GeoSeries([boundary]).boundary.plot(ax=ax, color=TEXT, linewidth=1.2)

    # Historical events drawn first/behind -- GARID site markers (zorder=5)
    # sit on top so a near-exact overlap (e.g. Old Fadama) doesn't hide the
    # site marker under the event star. Only events inside the mapped area
    # are plotted: several logged events are in the Volta/Eastern regions,
    # 100+km away (Akosombo, Kpetoe, Akwadum, the Volta-wide 2026 floods) --
    # real nearest-event candidates for the JSON's distance field, but
    # plotting them here would blow out the axis scale and shrink the
    # entire pilot area to a speck. Padding matches boundary.bounds, not a
    # fixed radius, so this stays correct if the boundary grows again.
    minx, miny, maxx, maxy = boundary.bounds
    pad_x, pad_y = (maxx - minx) * 0.15, (maxy - miny) * 0.15
    mapped_events = [
        ev for ev in historical_events
        if minx - pad_x <= ev["lon"] <= maxx + pad_x and miny - pad_y <= ev["lat"] <= maxy + pad_y
    ]
    for ev in mapped_events:
        ax.scatter(ev["lon"], ev["lat"], marker="*", s=140, color=TEXT,
                   edgecolor=DARK, linewidth=0.6, alpha=0.65, zorder=3)

    for r in results:
        color = CAT_COLORS[r["category"]]
        if r["score"] is None:
            ax.scatter(r["lon"], r["lat"], marker="x", s=90, color=TEXT, linewidth=2.2, zorder=5)
        else:
            # A thin red ring marks sites within HISTORICAL_HIT_KM of a
            # logged historical flood -- not just "same district", the
            # same corridor (see HISTORICAL_HIT_KM's own comment).
            if r["near_documented_flood"]:
                ax.scatter(r["lon"], r["lat"], marker="o", s=160, facecolor="none",
                           edgecolor="#ff5252", linewidth=1.6, zorder=4)
            ax.scatter(r["lon"], r["lat"], marker="o", s=60, color=color,
                       edgecolor=DARK, linewidth=0.8, zorder=5)

    sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
    sm.set_array([])
    cb = plt.colorbar(sm, ax=ax, fraction=0.035, pad=0.02)
    cb.set_label("Grid cell vulnerability score (0-100)", color=MUTED, fontsize=8)
    cb.ax.yaxis.set_tick_params(color=MUTED)
    plt.setp(cb.ax.yaxis.get_ticklabels(), color=MUTED, fontsize=7)

    handles = [plt.Line2D([0], [0], marker="o", color="none", markerfacecolor=c, markeredgecolor=DARK,
                           markersize=8, label=("unclear (name doesn't match any workstream)" if k == "unclear" else k))
               for k, c in CAT_COLORS.items()]
    handles.append(plt.Line2D([0], [0], marker="x", color=TEXT, linestyle="none",
                               markersize=9, label="outside risk-grid coverage"))
    handles.append(plt.Line2D([0], [0], marker="*", color=TEXT, linestyle="none",
                               markersize=11, alpha=0.65,
                               label=f"documented historical flood, this area ({len(mapped_events)} of {len(historical_events)} total)"))
    handles.append(plt.Line2D([0], [0], marker="o", color="none", markerfacecolor="none",
                               markeredgecolor="#ff5252", markersize=10, markeredgewidth=1.6,
                               label=f"GARID site within {HISTORICAL_HIT_KM}km of one"))
    ax.legend(handles=handles, loc="lower left", fontsize=7.5, facecolor=DARK,
              edgecolor=BORDER, labelcolor=TEXT)

    ax.set_title(
        "GARID project sites vs. ThirdWave risk grid (Odaw basin pilot assemblies)\n"
        "circles = scored by the 500m risk grid, x = outside its modeled extent",
        color=TEXT, fontsize=11, pad=10,
    )
    ax.set_xlabel("Longitude", color=MUTED, fontsize=8)
    ax.set_ylabel("Latitude", color=MUTED, fontsize=8)
    fig.text(
        0.5, 0.01,
        "Source: GARID SITES.kml (exported from GARID's published Google Earth project). "
        "Grid: risk_grid.py's pilot_risk_grid.geojson. See garid_sites_risk_crossref.json for per-site scores.",
        ha="center", color=MUTED, fontsize=7,
    )

    OUT_PNG.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_PNG, dpi=150, bbox_inches="tight", facecolor=DARK)
    print(f"Saved -> {OUT_PNG}")


if __name__ == "__main__":
    main()
