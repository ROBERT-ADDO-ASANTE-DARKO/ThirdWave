"""
kaziranga_nisar_proxy.py -- before / during / after NISAR L-band SAR
change detection over Kaziranga National Park, Assam, India, during the
2026 Brahmaputra floods (Kaziranga reported ~70% submerged; Assam's
overall 2026 flood death toll reached 100 by 2026-08-10).

Thin per-event wrapper around nisar_sar_comparison.py's shared run_event()
-- see that module's docstring for the data-product details, prerequisites
(NASA Earthdata Login, ~7 GB/date disk), and the DROP_DB/etc. thresholds.

WHY THIS EVENT -- read before running
---------------------------------------
This is a capability rehearsal, the same move as build_amsterdam_swmm.py:
real validation run on a place/event that actually has the needed public
data, explicitly NOT a claim about Ghana. It is NOT wired into this
project's Ghana risk engine or the live 3D Flood View.

The direct motivation is new_juaben_sar_comparison.py's AKWADUM-DENSU-
FLOOD-2022-10-02 result: Sentinel-1 (C-band, ~5.6cm wavelength) found
0.0 km2 of new flood there despite a real, news-confirmed river-overflow
flood, very likely because the whole AOI sits under dense, closed forest
canopy that C-band backscatter barely penetrates (see that script's
EVENT["known_limitation"]). NISAR's L-band (~24cm wavelength) penetrates
vegetation canopy far better and is the actual tool used for flooded-
forest mapping -- but NISAR only became public on 2026-07-20 (data
acquired from 2026-06-17 onward), so there is no NISAR coverage of the
2022 Akwadum event to test this against directly.

Kaziranga is the best available non-Ghana proxy: a huge, well-documented,
genuinely vegetated (grassland + forest) floodplain flood that happened
squarely inside NISAR's public-data window. It already ran and found real
positive signal: +34.8 km2 new flood at peak, 7.8 km2 still flooded a
month later -- a genuine detection, unlike Akwadum's 0.0 km2. See
samreboi_nisar_proxy.py for a Ghana-specific (Western Region) attempt at
the same question.

Granule selection (verified live via asf_search on 2026-12-18 -- see
EVENT below): all three dates are the SAME path/frame/flight direction
(141 / 15 / ASCENDING), so there is no cross-orbit geometry mismatch to
worry about, unlike most of this project's Sentinel-1 comparisons. The
peak date (2026-08-10) lands exactly on the day Assam's flood death toll
was reported at 100 -- a lucky, essentially exact hit, not a multi-day
revisit-gap compromise.

Usage
-----
    python3 kaziranga_nisar_proxy.py
"""

from __future__ import annotations

from pathlib import Path

from nisar_sar_comparison import run_event

HERE = Path(__file__).parent
OUT_DIR = HERE / "data" / "nisar_kaziranga_proxy"

EVENT = {
    "event_id": "KAZIRANGA-BRAHMAPUTRA-FLOOD-2026-08",
    "name": "Kaziranga National Park / Brahmaputra flood, Assam (2026)",
    "bbox": (93.05, 26.55, 93.65, 26.80),  # Kaziranga NP + surrounding Brahmaputra floodplain
    "path": 141,
    "frame": 15,
    "flight_direction": "ASCENDING",
    "baseline": "2026-06-23",
    "peak": "2026-08-10",      # exact day Assam's flood death toll was reported at 100 (AP, via OPB/KPBS/KUOW)
    "recession": "2026-09-15",
    "known_limitation": "This is a capability rehearsal on Kaziranga/Assam, chosen because it is a "
        "real, well-documented, genuinely vegetated floodplain flood inside NISAR's public-data window "
        "(from 2026-06-17) -- it is NOT a Ghana result and is not wired into this project's Ghana risk "
        "engine. It exists to check whether L-band SAR can see flooding under canopy where Sentinel-1's "
        "C-band structurally could not (new_juaben_sar_comparison.py's Akwadum result, 0.0 km2 detected "
        "under dense forest canopy). Kaziranga's grassland/forest mix is not identical to Akwadum's "
        "canopy, so a positive result here is encouraging, not proof it will also work for Ghana.",
}


def run():
    run_event(EVENT, OUT_DIR, cache_dir_name="nisar_kaziranga")


if __name__ == "__main__":
    run()
