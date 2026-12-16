"""
ai_tools.py — tool functions the AI Assistant chat can call, backend port
of streamlit_app/geo_tools.py's TOOLS/TOOL_FUNCTIONS for Phase 4 feature
#6. Each function reads data already computed by risk_engine/*.py (or
queries this backend's own live Report table); none of them compute
anything new (same Tier 1 scope as the Streamlit version).

Scope cuts from the Streamlit version, documented rather than silently
dropped (same discipline as geo_data.py's Phase 1 notes):
- find_zone_by_address, get_assembly_comparison, and get_drain_priority
  now also cover the 3 extended-coverage regions (Ayawaso West/East
  Legon, La-Nkwantanang-Madina, Lower Volta) at the same reduced fidelity
  geo_data.py's citizen-facing lookups use -- find_zone_by_address gets
  this for free via zone_info_for_point()'s own fallback chain; the
  other two merge in each region's grid/vulnerability data explicitly
  (see their docstrings for how Ayawaso West's assembly-level figure,
  which doesn't exist as an independently-computed file the way Madina's
  and Lower Volta's do, is derived instead).
- get_population_exposure_summary() remains PILOT-ONLY, and deliberately
  not extended alongside the three tools above: Lower Volta has a real
  population_exposure.json equivalent, but Madina and Ayawaso West don't,
  and extending this for only one of three extended regions would read
  as full extended-coverage parity when it isn't. Revisit once population
  exposure is computed for all three (or clearly caveat partial coverage
  in the tool's own output, not just here).
- No Sentinel-1 SAR corroboration on citizen reports (citizen_report_sar_check.py
  is a separate offline pipeline script, not ported here) -- live reports
  are returned without the sar_corroboration field the Streamlit version
  attaches.
- No per-district channel-encroachment breakdown or satellite-evidence-
  image lookup (get_channel_encroachment_for_district /
  get_satellite_evidence_paths_for_district) -- those are government-
  briefing-specific tools (demo imagery tied to parallel git branches);
  get_drain_priority covers the citizen-relevant "where's encroachment
  worst" question pilot-wide instead.
- get_active_incidents reads this backend's real Report table instead of
  Streamlit's synthetic demo-seed/session-state incidents -- a live
  replacement, not a missing feature.

Live DB access (get_active_incidents, get_verified_citizen_reports_for_district,
and the nearby-reports join inside find_zone_by_address) needs a SQLModel
Session, which a tool-input schema from Claude can't supply -- build_tool_functions()
binds the current request's session via closure instead, called fresh per
request by routers/assistant.py (same reason routers/routing.py doesn't
reuse a module-level session).
"""

from __future__ import annotations

from sqlmodel import Session, select

import geo_data
from models import Report
from report_queries import summarize, verified_reports_near

NEARBY_REPORT_RADIUS_KM = 2.0

SYSTEM_PROMPT = """You are the ThirdWave AI Assistant, embedded in a flood early-warning \
system for a pilot district in Accra, Ghana, plus three extended-coverage regions at \
reduced fidelity: Ayawaso West Municipal (covers East Legon), La-Nkwantanang-Madina \
Municipal, and the Lower Volta region (Ada East/West, South/North/Central Tongu, Lower \
Manya, Asuogyaman -- the 2023 Akosombo dam-spillage flood corridor). You answer questions \
about flood vulnerability by calling the tools available to you -- all of them read data \
that was already computed by an offline geospatial pipeline (Sentinel-1 SAR water \
occurrence, Copernicus DEM elevation, ESA WorldCover, OpenStreetMap buildings/waterways, \
WorldPop population) or this app's own live, officer-verified citizen reports. You do \
not have live satellite access and cannot run new geospatial analysis -- only look up \
what has already been computed.

Rules:
- Always call a tool rather than guessing at numbers, zone IDs, or scores.
- If a tool returns an error (e.g. an address couldn't be geocoded, or a location is \
outside both the pilot district and the three extended-coverage regions), say so plainly \
-- don't invent a fallback answer.
- Keep answers concise and concrete: cite zone IDs, scores, and levels when relevant.
- This is a proof-of-concept covering a small area of Ghana, not the whole country -- if \
asked about somewhere clearly outside the pilot district AND the three extended-coverage \
regions, say so rather than guessing.
- A result from an extended-coverage region carries its own coverage_note (or, for \
get_assembly_comparison/get_drain_priority, a "coverage": "extended" tag) -- always relay \
that reduced-fidelity caveat when present, the same way you'd relay a coverage_note from \
find_zone_by_address. Don't present an extended-coverage figure with the same confidence \
as a pilot-area one.
- The computed score is NOT the whole picture. find_zone_by_address also returns any \
documented historical flood events, and any live verified citizen reports, near that \
location -- always mention them when present, and treat them as real, independent \
evidence, not a footnote. The score is built from satellite/terrain data (SAR, DEM, \
land cover) and structurally cannot see hazard types like dam-release floods, drainage \
encroachment, or one-off infrastructure failures -- a "Low" score next to a documented \
flood history is a real gap in what the score can see, not a contradiction to explain \
away. Say so plainly when it happens.
"""


def _nearby_verified_reports(session: Session, lon: float, lat: float) -> list[dict]:
    hits = verified_reports_near(session, lon, lat, radius_km=NEARBY_REPORT_RADIUS_KM)
    return [summarize(r, d) for r, d in hits]


def _find_zone_by_address(session: Session, address: str) -> dict:
    geocoded = geo_data.geocode_address(address)
    if "error" in geocoded:
        return geocoded
    lat, lon, label = geocoded["lat"], geocoded["lon"], geocoded["resolved_address"]
    out = geo_data.zone_info_for_point(lon, lat, label)
    out["nearby_verified_citizen_reports"] = _nearby_verified_reports(session, lon, lat)
    return out


def _get_top_risk_zones(n: int = 5, level_filter: str | None = None) -> dict:
    zones = geo_data.risk_zones()
    if level_filter:
        zones = [z for z in zones if z["level"] == level_filter]
    zones = sorted(zones, key=lambda z: -z["score"])[:n]
    return {"zones": [
        {"zone_id": z["id"].replace("RZ-", ""), "assembly": z["assembly"], "score": z["score"], "level": z["level"]}
        for z in zones
    ]}


def _get_assembly_comparison() -> dict:
    """Pilot's 7 assemblies plus the 3 extended-coverage regions' 9
    assemblies (Madina, Ayawaso West, and Lower Volta's 7), each tagged
    with `coverage` so a caller/Claude can tell a full-fidelity pilot
    figure from a reduced-fidelity extended one -- same distinction the
    citizen app's coverage_note text makes. Ayawaso West's entry also
    carries `derived: true` (see _ayawaso_west_assembly_vulnerability())."""
    assemblies = [{**a, "coverage": "pilot"} for a in geo_data.assembly_scores()]
    for loader in (
        geo_data.madina_assembly_vulnerability,
        geo_data.lower_volta_assembly_vulnerability,
        geo_data.ayawaso_west_assembly_vulnerability,
    ):
        for name, r in loader().items():
            assemblies.append({
                "assembly": name, "score": r["score"], "level": r["level"],
                "water_occ_pct": r["water_occ_pct"], "impervious_pct": r["impervious_pct"],
                "coverage": "extended", **({"derived": True} if r.get("derived") else {}),
            })
    return {"assemblies": assemblies}


def _get_drain_priority(n: int = 5) -> dict:
    """Pilot's 1013-cell grid plus the 3 extended-coverage regions' grids,
    merged into one list and sorted by closest building-to-waterway
    distance -- every region has its own real channel-encroachment index
    computed the same way, so this is a straightforward merge, not a
    reduced-fidelity approximation like _get_assembly_comparison()'s
    Ayawaso West entry. Each row's `coverage` still distinguishes pilot
    from extended, since the underlying risk SCORE (not the encroachment
    measurement) is reduced-fidelity outside the pilot grid."""
    rows = []
    for zone_id, assembly, score, enc in _pilot_encroachment_rows():
        rows.append({"zone_id": zone_id, "assembly": assembly, "score": score, "coverage": "pilot", **enc})
    for grid, index, coverage_label in (
        (geo_data.madina_risk_grid(), geo_data.madina_channel_encroachment_index(), "extended"),
        (geo_data.ayawaso_west_risk_grid(), geo_data.ayawaso_west_channel_encroachment_index(), "extended"),
        (geo_data.lower_volta_risk_grid(), geo_data.lower_volta_channel_encroachment_index(), "extended"),
    ):
        for _, row in grid.iterrows():
            enc = index.get(row["zone_id"], {})
            if enc.get("status") != "ok":
                continue
            rows.append({
                "zone_id": row["zone_id"], "assembly": row["assembly"], "score": round(float(row["score"]), 1),
                "coverage": coverage_label,
                "min_building_to_waterway_m": enc["min_building_to_waterway_m"],
                "encroachment_level": enc["encroachment_level"],
            })
    rows.sort(key=lambda r: r["min_building_to_waterway_m"])
    return {"priority_zones": rows[:n],
            "note": "Sorted by closest building-to-waterway distance (most encroached first), "
                    "across both the pilot district and the extended-coverage regions."}


def _pilot_encroachment_rows():
    """Yields (zone_id, assembly, score, encroachment_dict) for pilot
    zones with an 'ok' encroachment entry -- factored out of
    _get_drain_priority() so that function reads as "pilot rows + each
    extended region's rows" without the pilot loop's zone_id-stripping
    (RZ- prefix) mixed in among the three near-identical extended-region
    loops."""
    encroachment = geo_data.encroachment_index()
    for z in geo_data.risk_zones():
        zone_id = z["id"].replace("RZ-", "")
        enc = encroachment.get(zone_id, {})
        if enc.get("status") != "ok":
            continue
        yield zone_id, z["assembly"], z["score"], {
            "min_building_to_waterway_m": enc["min_building_to_waterway_m"],
            "encroachment_level": enc["encroachment_level"],
        }


def _get_population_exposure_summary() -> dict:
    zones = geo_data.population_exposure()["zones"]
    total_pop = sum(z["estimated_population"] for z in zones.values())
    total_buildings = sum(z["n_buildings"] for z in zones.values())
    by_level: dict[str, dict] = {}
    for z in zones.values():
        lvl = z["level"]
        by_level.setdefault(lvl, {"population": 0, "buildings": 0})
        by_level[lvl]["population"] += z["estimated_population"]
        by_level[lvl]["buildings"] += z["n_buildings"]
    return {
        "total_estimated_population": round(total_pop), "total_buildings": total_buildings,
        "by_risk_level": {k: {"population": round(v["population"]), "buildings": v["buildings"]}
                           for k, v in by_level.items()},
        "source": "WorldPop Ghana 2020 gridded estimate + OSM building footprints",
    }


def _get_historical_flood_events() -> dict:
    events = geo_data.historical_events()
    return {"events": [
        {"date": e["date"], "name": e["name"], "location": e.get("location_name"),
         "deaths": e.get("deaths"), "source": e.get("source")}
        for e in events
    ]}


def _get_active_incidents(session: Session) -> dict:
    reports = session.exec(select(Report).where(Report.status == "verified")).all()
    return {"incidents": [
        {
            "id": r.id, "hazard_type": r.hazard_type, "district": r.district,
            "depth_lo_m": r.depth_lo_m, "depth_hi_m": r.depth_hi_m,
            "synthetic": r.synthetic,
        }
        for r in reports
    ]}


def _get_verified_citizen_reports_for_district(session: Session, district: str) -> dict:
    reports = session.exec(
        select(Report).where(Report.status == "verified", Report.district == district)
    ).all()
    return {
        "district": district, "n_verified_reports": len(reports),
        "reports": [
            {
                "report_id": r.id, "hazard_type": r.hazard_type, "description": r.description,
                "location_label": r.location_label, "verified_at": r.verified_at.isoformat() if r.verified_at else None,
            }
            for r in reports
        ],
    }


TOOLS = [
    {
        "name": "find_zone_by_address",
        "description": "Look up the flood vulnerability zone containing a given address or landmark, in the pilot district or one of the three extended-coverage regions (Ayawaso West/East Legon, La-Nkwantanang-Madina, Lower Volta). Also returns any documented historical flood events and live officer-verified citizen reports within ~2km, since the computed score alone can miss hazard types (like dam-release floods or localized drainage encroachment) its satellite/terrain inputs can't detect -- always consider all three together. A result outside the pilot district carries a coverage_note explaining its reduced fidelity -- always relay it.",
        "input_schema": {"type": "object", "properties": {
            "address": {"type": "string", "description": "An address or landmark, e.g. 'Kwame Nkrumah Circle'"}},
            "required": ["address"]},
    },
    {
        "name": "get_top_risk_zones",
        "description": "Get the top N highest-vulnerability zones in the pilot district, optionally filtered by risk level.",
        "input_schema": {"type": "object", "properties": {
            "n": {"type": "integer", "description": "Number of zones to return, default 5"},
            "level_filter": {"type": "string", "enum": ["Low", "Moderate", "High", "Very High"],
                              "description": "Optional: only return zones at this risk level"}},
            "required": []},
    },
    {
        "name": "get_assembly_comparison",
        "description": "Compare vulnerability scores across all assemblies this app covers: the pilot district's 7, plus the 9 extended-coverage assemblies (Ayawaso West, Madina, and Lower Volta's 7). Each entry's \"coverage\" field is \"pilot\" or \"extended\" -- extended figures are reduced-fidelity, and Ayawaso West's is additionally \"derived\" (averaged from its grid cells, not independently computed like the others).",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_drain_priority",
        "description": "Get the top N zones prioritized for drain maintenance, based on vulnerability score and how close buildings sit to mapped waterways (OSM encroachment analysis), across the pilot district and the three extended-coverage regions. Each entry's \"coverage\" field is \"pilot\" or \"extended\".",
        "input_schema": {"type": "object", "properties": {
            "n": {"type": "integer", "description": "Number of zones to return, default 5"}}, "required": []},
    },
    {
        "name": "get_population_exposure_summary",
        "description": "Get pilot-district-wide estimated population and building counts, broken down by flood risk level. Pilot district only -- not yet available for the extended-coverage regions.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_historical_flood_events",
        "description": "Get documented historical Accra flood events used to validate this project's flood risk model.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_active_incidents",
        "description": "Get currently active, officer-verified flood incidents in the pilot district.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_verified_citizen_reports_for_district",
        "description": "Get live, officer-verified citizen flood reports for one specific district/assembly in the pilot district.",
        "input_schema": {"type": "object", "properties": {
            "district": {"type": "string", "description": "Exact assembly/district name, e.g. 'Weija Gbawe Municipal'"}},
            "required": ["district"]},
    },
]


# Client-executed tools -- two separate lists, one offered to the React
# government dashboard (routers/assistant.py's ChatBody.client ==
# "dashboard") and one to the Flutter citizen app ("citizen"), each only
# ever seeing its own list. Unlike every tool above, these aren't executed
# here: a UI action (panning a Leaflet map, filling and running a
# citizen-app screen's search) only makes sense on the client, so
# claude_chat.run_tool_loop() records the call instead of running a
# python function -- see that module's client_tool_names param. Kept
# deliberately small and tightly constrained (enums of real route paths /
# screens / known districts, never free text where an enum will do) so
# Claude can't target a screen or filter that doesn't exist. Nothing here
# mutates data -- verifying a report, dispatching a resource, submitting a
# citizen's flood report, etc. stay button-driven, never chat-driven.
DASHBOARD_ACTION_TOOLS_ADDENDUM = """

You can also control the dashboard's UI directly with the tools below, in \
addition to the lookup tools above. Only use one of these when the user's \
request clearly asks you to navigate, filter, or change what's on screen -- \
not for an ordinary factual question (answer those with the lookup tools and \
plain text, same as always). After calling one, briefly confirm in your reply \
what you did (e.g. "Done -- I've zoomed the map to Ayawaso West.")."""

DASHBOARD_ACTION_TOOLS = [
    {
        "name": "navigate_to_screen",
        "description": "Navigate the dashboard to a different screen.",
        "input_schema": {"type": "object", "properties": {
            "path": {
                "type": "string",
                "description": "The screen to navigate to.",
                "enum": [
                    "operations", "operations/live-map", "operations/reports-queue",
                    "operations/verification", "operations/resource-allocation",
                    "operations/road-closures", "operations/timeline", "operations/analytics",
                    "operations/briefing-review",
                    "planning", "planning/vulnerability", "planning/encroachment-trend",
                    "planning/drain-priority", "planning/exposure", "planning/scenario-simulator",
                    "planning/pluvial-simulator", "planning/flood-3d",
                ],
            }},
            "required": ["path"]},
    },
    {
        "name": "filter_by_district",
        "description": "Filter the current screen's incident/report list down to one district/assembly. Only takes effect on a screen that has a district filter (e.g. Live Incident Map, Reports Queue) -- navigate there first if the user isn't already on one.",
        "input_schema": {"type": "object", "properties": {
            "district": {"type": "string", "description": "Exact assembly/district name, e.g. 'Weija Gbawe Municipal', or 'all' to clear the filter"}},
            "required": ["district"]},
    },
    {
        "name": "focus_map_on_assembly",
        "description": "Pan/zoom the currently visible map to center on one assembly/district. Only takes effect on a screen with a map (e.g. Live Incident Map, District Vulnerability) -- navigate there first if the user isn't already on one.",
        "input_schema": {"type": "object", "properties": {
            "assembly": {"type": "string", "description": "Exact assembly/district name, e.g. 'Ayawaso West Municipal'"}},
            "required": ["assembly"]},
    },
    {
        "name": "set_overlay_layer",
        "description": "Show or hide a raw satellite/terrain evidence layer on the District Vulnerability map (pilot coverage scope only). Navigate there first if the user isn't already on that screen.",
        "input_schema": {"type": "object", "properties": {
            "layer": {
                "type": ["string", "null"],
                "enum": ["sar_water_occurrence", "dem_elevation", "worldcover", None],
                "description": "Which layer to show, or null to clear it back to the plain score view",
            }},
            "required": ["layer"]},
    },
]


# Citizen-app action tools -- mirror of DASHBOARD_ACTION_TOOLS above, but
# scoped to what the citizen app's own screens actually have: each one
# switches the bottom-nav tab AND fills + runs that screen's existing
# address-driven lookup (My Zone's search, Alert's check, Routing's find
# routes), rather than requiring a separate navigate call first -- the
# citizen app's nav shell keeps every screen mounted at once (see
# citizen_app's main.dart _NavShell), so there's no "wrong screen is
# open" case to sequence around the way the dashboard's floating panel
# has. start_flood_report deliberately stops at filling in the location --
# it never drafts a description or presses Submit, same no-data-mutation
# rule as the dashboard tools.
CITIZEN_ACTION_TOOLS_ADDENDUM = """

You can also control the app's screens directly with the tools below, in \
addition to the lookup tools above. Use one of these -- instead of, or \
alongside, a plain lookup tool -- whenever the user's request implies \
moving around the app itself: naming a screen/tab (My Zone, Alert, Report, \
Routing), or asking you to check/pull up/show/open something, take them \
somewhere, or start a report. A plain lookup tool only fetches data for \
your reply -- it cannot move the user to a screen, so don't let it stand in \
for an action tool just because it would return the same data. For an \
ordinary factual question with no such request (e.g. "what's the flood risk \
near Osu?" with nothing about a screen), answer with the lookup tools and \
plain text as always. After calling an action tool, briefly confirm in your \
reply what you did (e.g. "Done -- I've pulled up Osu on the My Zone \
screen.")."""

CITIZEN_ACTION_TOOLS = [
    {
        "name": "navigate_to_tab",
        "description": "Switch the app to a different bottom-nav tab, with no other action.",
        "input_schema": {"type": "object", "properties": {
            "tab": {
                "type": "string",
                "description": "The tab to switch to.",
                "enum": ["home", "my_zone", "report", "rainfall", "alert", "routing", "assistant"],
            }},
            "required": ["tab"]},
    },
    {
        "name": "check_zone_vulnerability",
        "description": "Switch to the My Zone screen, look up an address there, and run the vulnerability search -- same as the user typing it into that screen themselves.",
        "input_schema": {"type": "object", "properties": {
            "address": {"type": "string", "description": "An address or landmark, e.g. 'Kwame Nkrumah Circle'"}},
            "required": ["address"]},
    },
    {
        "name": "check_high_risk_alert",
        "description": "Switch to the Alert screen and run its on-demand high-risk-zone check (vulnerability + live rainfall + nearby verified incidents) for an address.",
        "input_schema": {"type": "object", "properties": {
            "address": {"type": "string", "description": "An address or landmark, e.g. 'Weija'"}},
            "required": ["address"]},
    },
    {
        "name": "start_flood_report",
        "description": "Switch to the Report screen and fill in the location for a new flood report from an address. Only sets the location -- never adds a photo, description, or submits; the user still has to do that themselves.",
        "input_schema": {"type": "object", "properties": {
            "address": {"type": "string", "description": "An address or landmark for where the flooding is"}},
            "required": ["address"]},
    },
    {
        "name": "find_route",
        "description": "Switch to the Routing screen and find a route (fastest vs. safer, side by side) between two addresses.",
        "input_schema": {"type": "object", "properties": {
            "origin": {"type": "string", "description": "Starting address or landmark"},
            "destination": {"type": "string", "description": "Destination address or landmark"}},
            "required": ["origin", "destination"]},
    },
]


def build_tool_functions(session: Session) -> dict:
    """Binds the request's DB session into the tools that need one, via
    closure -- Claude's tool_use input schema has no way to pass a
    Session, so this is called fresh per request instead of module-level
    TOOL_FUNCTIONS (see module docstring)."""
    return {
        "find_zone_by_address": lambda address: _find_zone_by_address(session, address),
        "get_top_risk_zones": _get_top_risk_zones,
        "get_assembly_comparison": lambda: _get_assembly_comparison(),
        "get_drain_priority": _get_drain_priority,
        "get_population_exposure_summary": lambda: _get_population_exposure_summary(),
        "get_historical_flood_events": lambda: _get_historical_flood_events(),
        "get_active_incidents": lambda: _get_active_incidents(session),
        "get_verified_citizen_reports_for_district": lambda district: _get_verified_citizen_reports_for_district(session, district),
    }
