# NADMO Demo — Flow & Talking Points

Prep notes for the demo/discussion a NADMO official requested after seeing
the GARID outreach email. Goal: leave them with a clear, honest picture of
what ThirdWave actually does today, what it doesn't, and what you need
from NADMO to close the biggest real gap (Odaw Basin drainage data).

## 0. Framing, before you open anything (30 seconds)

Set the frame up front so nothing that follows needs defending:

- "This is a non-commercial civic-tech pilot built entirely on free, open
  satellite data — Sentinel-1, Sentinel-2, GEM-15 elevation, ESA
  WorldCover — plus OpenStreetMap. No proprietary sensors, no recurring
  licensing cost."
- "It's explainable by design — rule-based thresholds with full
  provenance, not a black-box model. Every risk level traces back to a
  specific rainfall/river reading and a timestamp."
- "We know FEWS-Accra exists and is the official system. This isn't
  trying to replace it — it's filling the gap while FEWS-Accra is still
  mid-validation, and it's architected to use real drainage data if
  NADMO can share it."

That last line pre-empts the "why not just wait for FEWS-Accra" question
before it's asked.

## 1. The problem, in one slide/sentence (1 minute)

Lead with the 2015 Accra floods (159 deaths) as the shared reference
point — it's the same origin story FEWS-Accra itself cites, so it
grounds the conversation in something NADMO already owns institutionally.
Then: most of Accra's documented flood hotspots cluster on one corridor
— Circle/Odawna, Kaneshie, Alajo, Old Fadama/Agbogbloshie — all on the
Odaw. Show `risk_engine/data/odaw_basin_vulnerability_comparison.png`
here: real composite vulnerability scores for the assemblies the Odaw
corridor demonstrably runs through (derived from actual historical event
coordinates, not guessed), ranked, with the documented flood sites
marked.

## 2. Live risk engine (3-4 minutes)

Open the government dashboard. Show:

- The live incident map — real-time clustering, severity colors.
- Click into a zone, show its threshold config: rainfall/river-level
  Warning and Critical cutoffs, tuned per zone (not one blanket
  threshold for the whole city).
- Point out the staleness guard: a reading older than 45 minutes is
  shown as unavailable, never silently presented as current. This is a
  good moment to say explicitly: "we built this because a wrong 'all
  clear' is worse than no data at all" — NADMO will recognize that
  concern immediately.
- Mention (don't over-dwell): the static vulnerability layer underneath
  these thresholds combines GEM-15 bare-earth elevation, Sentinel-1 SAR
  water-occurrence history, and ESA WorldCover land-use — per-assembly
  scores, already computed for 7 zones plus 3 extended districts.

## 3. 3D Flood View — the visual centerpiece (4-5 minutes)

This is the part that reads best live. Pick a familiar place — Kwame
Nkrumah Circle or Kaneshie — and:

1. Show the simulated-rainfall mode: drag the rainfall slider, watch
   water extent grow over real terrain and real OSM buildings/roads.
   Use "Play rise" to animate it.
2. Switch to **historical-event mode** on the Akosombo/Kpong 2023
   spillage. This is the strongest credibility moment in the whole
   demo: explain this isn't simulated — it's real Sentinel-2 MNDWI
   water classification from actual baseline/peak/recession dates
   around the real event, with Sentinel-1 SAR radar filling in the
   pixels clouds blocked from the optical scene (radar isn't blocked by
   cloud) — two independent satellites agreeing closes the gap further
   than either alone. Be upfront about the honesty caveat still built
   into the UI: any remaining gap (where neither sensor had a usable
   pass) is still a documented lower bound, not the full flooded area.
   NADMO people will trust the system *more*, not less, for volunteering
   that limitation unprompted.
3. Use the rotate controls to show the terrain from a couple of angles
   — it reads as a real, inspectable 3D scene, not a static image.

## 4. GARID site cross-reference — their own data, validated independently (2-3 minutes)

This is the strongest bridge into the ask, because it isn't a demo of our
own data — it's an audit against something GARID published themselves.

- Open the 3D Flood View, use the new "GARID site" picker, and jump
  straight to the Old Fadama/Korle Lagoon cluster.
- Explain what happened: we took GARID's own published Google Earth
  project (25 planned drainage, solid-waste, and community-upgrading
  sites across the Odaw Basin) and cross-referenced each one against
  ThirdWave's own risk grid and its independent historical-flood log —
  without ever seeing GARID's own site-selection rationale.
- Three honest findings worth saying out loud:
  1. 8 of GARID's drainage/dredging/bridge sites score High on ThirdWave's
     own grid, and 12 of the 25 sites overall land within 1.5km of a
     real, previously-documented flood (almost all on the Old
     Fadama/Korle Lagoon/Kwame Nkrumah Circle corridor) — two
     independent methods agreeing GARID picked the right corridor.
  2. GARID's own site list surfaced a real coverage gap in ThirdWave:
     13 of these 25 sites originally fell entirely outside the modeled
     pilot area, which is why the grid was extended to 4 more assemblies
     (Ga East, Ga Central, Ga North, Okaikwei North) specifically so
     every GARID site could be scored properly.
  3. One honest open question, worth raising if it fits naturally: the
     3 proposed detention ponds and the solid-waste transfer station all
     score Low and sit ~5km from any documented flood — plausible if
     they're deliberately sited upstream to intercept runoff before it
     reaches the high-risk zone downstream, but we can't confirm design
     intent from public data alone.
- Land it on: "We did all of this from your own public KML export —
  imagine what we could show with your actual drainage network data."
  That line sets up the ask directly.

## 5. Citizen reporting (2-3 minutes)

Flip to the citizen app (or describe it if not installed on the demo
device): photo-validated incident reports, corroborated against SAR/news
sources before being trusted, feeding the same incident pipeline the
government map clusters. This is the piece that doesn't require NADMO to
have sensors everywhere — citizens become the sensor network in
underinstrumented areas.

## 6. The ask (2 minutes)

This is the actual point of the meeting, so don't bury it:

- "Our model can flag a location as chronically wet, but it can't
  explain *why* a specific street floods at a specific rainfall
  threshold, or how a drainage intervention would change that — because
  we have no pipe/culvert capacity or condition data for the Odaw
  Basin."
- Ask directly: is any of GARID's Odaw Basin drainage network data
  available, even in aggregated/limited form, and what's the process?
- Offer something back, concretely: willing to share risk-scoring
  outputs, open about methodology, non-commercial, credit GARID/NADMO
  as a data source if that's useful to them.
- If the conversation goes well, this is also the moment to mention the
  FEWS-Accra validation status (publicly reported as operational but
  still being validated) and ask, carefully and only if it feels
  natural, whether there's room for ThirdWave to serve as a
  complementary/interim layer for specific wards while that validation
  continues — don't oversell this; let them raise adoption, don't
  pitch it as a replacement.

## Things to have ready but not lead with

- Multi-district coverage: pilot (6 assemblies) + Ayawaso West + Madina
  + Lower Volta/Akosombo — shows this isn't a single-neighborhood toy.
- If asked about accuracy/reliability work: mention that the terrain
  pipeline is actively verified and bugs get root-caused and fixed (a
  recent example: a GEM-15 multi-tile elevation merge bug was found and
  fixed this week) — shows engineering rigor without needing to detail
  it unless they're technical and ask.
- If asked "who else is doing this": be honest that several independent
  open-source projects exist (FloodGuard Ghana, FloodSense Ghana, a
  "FloodWatch Ghana" repo, floodwatchgh.com) but none are officially
  used by NADMO and at least one explicitly uses synthetic demo data —
  ThirdWave's differentiator is real data sources end-to-end plus
  documented, honest validation against real historical events. Worth
  adding, if it fits naturally: this meeting itself — an active
  GARID/NADMO data conversation, started from ThirdWave's own outreach —
  is further than this project has confirmed any of those other efforts
  getting. Don't overstate it as a fact about what they haven't done
  (that was never actually checked), just that it's a concrete step
  this project has taken that the others don't visibly show.

## Before the actual meeting

- [ ] Walk through the whole flow once yourself, end to end, on the
      actual device/browser you'll demo from.
- [ ] Confirm backend + frontend both start cleanly from a cold restart
      (no lingering dev-only state).
- [ ] Have 2-3 fallback screenshots/PNGs ready (e.g. the Akosombo
      historical render, the Odaw Basin comparison) in case of a live
      network hiccup — Overpass/Planetary Computer have both had
      transient outages during development.
- [ ] Bring (or have ready to send) the GARID outreach email itself, so
      the data-sharing ask has a written paper trail already in motion.
