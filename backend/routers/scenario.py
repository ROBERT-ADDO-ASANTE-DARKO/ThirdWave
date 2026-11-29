"""
routers/scenario.py — Feature 9 (govt dashboard): Before/After Scenario
Simulator. Citizen-facing read, no officer key needed -- same tier as
/districts/* (serves already-public composite-score components, not an
internal workflow).

A what-if tool, not a measured before/after comparison: no real
completed drainage/road project has before/after data in the pilot
district (see streamlit_app/features/govt_scenario_simulator.py's
docstring for the full reasoning). This endpoint serves each pilot
grid cell's CURRENT real component values the simulator starts from;
the what-if math itself (the same 0.45/0.35/0.20 weighted formula) runs
client-side, since there's no reason to round-trip a slider drag to
the backend for a plain arithmetic formula.
"""

from fastapi import APIRouter

import geo_data

router = APIRouter(prefix="/scenario-simulator", tags=["scenario-simulator"])


@router.get("/zones")
def zones():
    cells = geo_data.pilot_risk_grid()
    return [
        {
            "zone_id": c["properties"]["zone_id"],
            "assembly": c["properties"]["assembly"],
            "score": c["properties"]["score"],
            "level": c["properties"]["level"],
            "water_occ_pct": c["properties"]["water_occ_pct"],
            "low_elev_frac_pct": c["properties"]["low_elev_frac_pct"],
            "impervious_pct": c["properties"]["impervious_pct"],
        }
        for c in cells
    ]
