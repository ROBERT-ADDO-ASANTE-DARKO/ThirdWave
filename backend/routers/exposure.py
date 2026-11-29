"""
routers/exposure.py — Feature 4 (govt dashboard): Population /
Infrastructure Exposure. Citizen-facing read, no officer key needed --
same tier as /districts/* (an already-computed, non-operational
dataset, not an internal workflow).

WorldPop Ghana 2020 gridded population + a clean, non-double-counted
OSM building count per pilot grid cell -- see
geo_data.population_exposure()'s docstring and the raw JSON's own
source_note for exactly what was fixed (a naive reuse of
channel_encroachment_index.py's per-cell building counts overstated
the district-wide total by ~85,000 buildings via boundary
double-counting; this endpoint serves the corrected, deduplicated
counts, same as the Streamlit feature it ports).
"""

from fastapi import APIRouter

import geo_data

router = APIRouter(prefix="/exposure", tags=["exposure"])


@router.get("")
def exposure():
    data = geo_data.population_exposure()
    zones = [{"zone_id": zid, **z} for zid, z in data["zones"].items()]
    return {"source_note": data["source_note"], "zones": zones}
