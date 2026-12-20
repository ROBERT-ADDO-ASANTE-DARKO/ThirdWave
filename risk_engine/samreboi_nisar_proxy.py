"""
samreboi_nisar_proxy.py -- NISAR L-band SAR change detection over
Samreboi, Western Region, Ghana, for the June 2026 Tano/Samre River
floods (NADMO: flooding began Sunday 2026-06-14; ~100 buildings reported
collapsed by 2026-07-02; 2 deaths; officials and Samartex, the timber
company whose operations are based in Samreboi, blamed illegal mining
(galamsey) for silting up the rivers and worsening the flooding).

Thin per-event wrapper around nisar_sar_comparison.py's shared run_event()
-- see that module's docstring for the data-product details, prerequisites
(NASA Earthdata Login, ~7 GB/date disk), and the DROP_DB/etc. thresholds.

WHY THIS EVENT, AND WHY IT'S NOT A CLEAN BEFORE/DURING/AFTER
---------------------------------------------------------------
This is a capability rehearsal, the same move as build_amsterdam_swmm.py
and kaziranga_nisar_proxy.py: real validation on a real event, not a
claim wired into this project's Ghana risk engine. Unlike Kaziranga,
this one IS in Ghana -- it's the user's own candidate, chosen because
Samreboi sits in dense Western Region rainforest (Samartex's timber/
plywood concession is there), making it a much closer analog to
new_juaben_sar_comparison.py's Akwadum canopy problem than Kaziranga's
grassland/forest mix is.

The problem: this flood started 2026-06-14, but NISAR's public archive
only begins 2026-06-16/17 -- there is NO pre-flood NISAR scene for this
event, unlike Kaziranga (which had a clean baseline well before its
August peak). The earliest available Samreboi pass on this track is
2026-06-21, already a week into an event NADMO was still describing as
active (100 collapsed buildings) three weeks later.

This script therefore does NOT use chronological baseline->peak->
recession order. nisar_sar_comparison.py's run_event() only cares which
scene is darker/wetter, not which came first, so EVENT below instead
assigns:
  "baseline" = 2026-12-06, a LATER date chosen as a presumed-drier
      reference (early in Ghana's Dec-Feb harmattan/dry season -- a
      climatological assumption, not a confirmed ground-truth dry state
      for this exact date/location).
  "peak"     = 2026-06-21, the earliest available scene, 7 days into
      the flood -- the best available proxy for "during the flood," not
      a confirmed exact peak day (no NISAR scene exists from the actual
      June 14-20 peak window).
  "recession" = 2026-09-01, roughly 2.5 months after "peak", chosen as a
      midpoint to see how much of whatever "peak" detects has receded by
      then.
All three dates are the same path/frame/direction (109 / 85 / DESCENDING)
with a "DHDH"-mode granule confirmed available, so there's no cross-orbit
mismatch -- just a reversed role assignment, which is why the resulting
summary's dates do not read baseline < peak < recession and why this is
flagged in EVENT["known_limitation"] rather than left implicit.

One more confound worth naming: illegal mining (galamsey) was blamed for
silting up the Tano/Samre riverbeds, which can itself alter radar
backscatter over time independent of standing floodwater (channel
morphology change, not just water presence). This script can't
distinguish "new flood water" from "altered riverbed/sediment" -- read
any detected change here more cautiously than Kaziranga's result for
that reason too.

Usage
-----
    python3 samreboi_nisar_proxy.py
"""

from __future__ import annotations

from pathlib import Path

from nisar_sar_comparison import run_event

HERE = Path(__file__).parent
OUT_DIR = HERE / "data" / "nisar_samreboi_proxy"

EVENT = {
    "event_id": "SAMREBOI-TANO-FLOOD-2026-06-14",
    "name": "Samreboi / Tano-Samre River flood, Western Region, Ghana (2026)",
    "bbox": (-2.70, 5.50, -2.40, 5.75),  # Samreboi (~5.617N, 2.555-2.567W) + surrounding Tano/Samre floodplain
    "path": 109,
    "frame": 86,  # NOT 85 -- 85's footprint overlaps the AOI bbox query but its actual swath
                  # polygon excludes Samreboi itself (confirmed: HHHH was NaN at the town's exact
                  # coordinates in all 3 phases downloaded under frame 85). Frame 86 was verified,
                  # via its real footprint polygon (not just a bbox-intersects search), to fully
                  # contain the AOI (100% coverage) on all three dates below.
    "flight_direction": "DESCENDING",
    "baseline": "2026-12-06",   # presumed-drier reference (harmattan/dry season) -- NOT pre-flood, see docstring
    "peak": "2026-06-21",       # earliest available scene, 7 days into the flood -- NOT a confirmed peak day
    "recession": "2026-09-01",  # ~2.5 months after "peak"
    "known_limitation": "This event's flood began 2026-06-14, before NISAR's public archive starts "
        "(2026-06-16/17) -- there is no pre-flood NISAR scene, unlike Kaziranga. 'baseline' here is "
        "therefore a LATER date (2026-12-06) chosen as a presumed-drier reference (Ghana's Dec-Feb "
        "harmattan/dry season), not a true pre-event state; 'peak' (2026-06-21) is the earliest "
        "available scene, 7 days into a flood NADMO was still describing as active (100 collapsed "
        "buildings) three weeks later, not a confirmed exact peak day. The change-detection math only "
        "cares which scene is darker/wetter, not chronological order, so this still works, but read the "
        "dates as algorithm roles, not a time series. Separately: illegal mining (galamsey) was blamed "
        "for silting up the Tano/Samre riverbeds, which can alter radar backscatter via channel "
        "morphology change independent of standing floodwater -- this script can't distinguish the two, "
        "so read any detected change here more cautiously than Kaziranga's.",
}


def run():
    run_event(EVENT, OUT_DIR, cache_dir_name="nisar_samreboi")


if __name__ == "__main__":
    run()
