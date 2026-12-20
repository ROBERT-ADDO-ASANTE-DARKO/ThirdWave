import { useEffect, useRef, useState } from "react";
import { DeckGL, PathLayer, PolygonLayer } from "deck.gl";
import { geocodeAddress } from "../../api/geocode";
import { fetchFlood3D, fetchFlood3DFrames, fetchFlood3DGaridSites, fetchFlood3DHistoricalEvents } from "../../api/flood3d";
import type { Flood3DGaridSite, Flood3DHistoricalEvent, Flood3DResponse, Flood3DWaterPolygon } from "../../api/types";
import { FullscreenToggle } from "../../components/FullscreenToggle";
import { TopBar } from "../../components/TopBar";
import { Card } from "../../components/ui";
import "./FloodView3D.css";

// Mirrors streamlit_app/features/govt_3d_flood_view.py exactly -- a local,
// close-up 3D mockup of the Pluvial Flood Simulator's own simulate_ponding()
// output against real OSM buildings/roads around a chosen point. Not a new
// simulation: see backend/routers/flood3d.py's docstring for the honesty
// notes this screen's warning banner repeats.

const RADIUS_OPTIONS = [300, 500, 800] as const;
// Historical mode has no simulate_ponding() cost tied to radius_m (the
// water is a precomputed mask, not a live CA run), so it can offer a much
// wider view -- useful since a river's meander is a multi-km feature that
// a <=800m radius often can't show as a visible curve at all (confirmed:
// the default anchor used to sit right at a bend's apex, where even an
// 800m crop reads as a flat line -- not a bug, just too tight a window).
const HISTORICAL_RADIUS_OPTIONS = [500, 800, 2000, 4000] as const;
const HISTORICAL_DEFAULT_RADIUS_M = 2000;
const DEFAULT_ADDRESS = "Kwame Nkrumah Circle";
// GARID sites are specific small installations (a detention pond, a
// bridge), not a multi-km feature like the historical event's river
// meander -- the tightest rainfall-mode radius reads better here than the
// default 500m.
const GARID_DEFAULT_RADIUS_M = 300;

const TERRAIN_LOW_COLOR: [number, number, number] = [142, 180, 120];
const TERRAIN_HIGH_COLOR: [number, number, number] = [150, 115, 80];
const ROAD_COLOR: [number, number, number, number] = [90, 90, 90, 200];
const BUILDING_FILL_COLOR: [number, number, number, number] = [176, 164, 148, 235];
const BUILDING_LINE_COLOR: [number, number, number, number] = [120, 110, 95, 255];

const DEPTH_LEGEND = [
  { emoji: "🟦", label: "Shallow (2-15cm)" },
  { emoji: "🔵", label: "Moderate (15-40cm)" },
  { emoji: "🟪", label: "Severe (>40cm)" },
];

const PLAY_FRAME_MS = 120;

const REGION_LABELS: Record<string, string> = {
  pilot: "pilot district",
  ayawaso_west: "Ayawaso West extended-coverage",
  madina: "La-Nkwantanang-Madina extended-coverage",
  lower_volta: "Lower Volta basin extended-coverage",
};

function regionLabel(coverage: string): string {
  return REGION_LABELS[coverage] ?? coverage;
}

function terrainColor(elevation: number, maxElevation: number): [number, number, number, number] {
  const t = maxElevation > 0 ? Math.min(Math.max(elevation / maxElevation, 0), 1) : 0;
  return [
    Math.round(TERRAIN_LOW_COLOR[0] + (TERRAIN_HIGH_COLOR[0] - TERRAIN_LOW_COLOR[0]) * t),
    Math.round(TERRAIN_LOW_COLOR[1] + (TERRAIN_HIGH_COLOR[1] - TERRAIN_LOW_COLOR[1]) * t),
    Math.round(TERRAIN_LOW_COLOR[2] + (TERRAIN_HIGH_COLOR[2] - TERRAIN_LOW_COLOR[2]) * t),
    255,
  ];
}

export function FloodView3D() {
  const [addressInput, setAddressInput] = useState(DEFAULT_ADDRESS);
  const [point, setPoint] = useState<{ lat: number; lon: number; label: string } | null>(null);
  const [geocodeError, setGeocodeError] = useState<string | null>(null);
  const [geocoding, setGeocoding] = useState(false);
  const [radiusM, setRadiusM] = useState<number>(500);
  const [rainfallMm, setRainfallMm] = useState(60);

  const [waterMode, setWaterMode] = useState<"simulation" | "historical">("simulation");
  const [historicalEvents, setHistoricalEvents] = useState<Flood3DHistoricalEvent[]>([]);
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null);
  const [selectedPhase, setSelectedPhase] = useState<string | null>(null);

  const [garidSites, setGaridSites] = useState<Flood3DGaridSite[]>([]);
  const [selectedGaridSite, setSelectedGaridSite] = useState<Flood3DGaridSite | null>(null);

  const [scene, setScene] = useState<Flood3DResponse | null>(null);
  const [sceneLoading, setSceneLoading] = useState(false);
  const [sceneError, setSceneError] = useState<string | null>(null);

  const [playing, setPlaying] = useState(false);
  const [playWater, setPlayWater] = useState<Flood3DWaterPolygon[] | null>(null);
  const [playError, setPlayError] = useState<string | null>(null);
  const playTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const sceneWrapRef = useRef<HTMLDivElement>(null);

  async function checkLocation(overrideAddress?: string) {
    const address = (overrideAddress ?? addressInput).trim();
    if (!address) {
      setPoint(null);
      setGeocodeError(null);
      return;
    }
    setGeocoding(true);
    setGeocodeError(null);
    try {
      const res = await geocodeAddress(address);
      if ("error" in res) {
        setGeocodeError(res.error);
        setPoint(null);
      } else {
        setPoint({ lat: res.lat, lon: res.lon, label: res.resolved_address });
      }
    } catch (err: unknown) {
      const e = err as { response?: { data?: { detail?: string } }; message?: string };
      setGeocodeError(e?.response?.data?.detail ?? e?.message ?? "Could not reach the backend.");
    } finally {
      setGeocoding(false);
    }
  }

  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { checkLocation(DEFAULT_ADDRESS); }, []);

  // Non-fatal if this fails -- historical mode just stays unavailable
  // (its toggle option is disabled when the list is empty).
  useEffect(() => {
    fetchFlood3DHistoricalEvents()
      .then((res) => setHistoricalEvents(res.events))
      .catch(() => {});
  }, []);

  // Non-fatal if this fails, or if garid_sites_risk_crossref.py has never
  // been run (empty list) -- the site picker just stays empty, same
  // contract as historical events above.
  useEffect(() => {
    fetchFlood3DGaridSites()
      .then((res) => setGaridSites(res.sites))
      .catch(() => {});
  }, []);

  // Entering historical mode (or once the event list finishes loading
  // after the user already switched) defaults to the first event/phase
  // and jumps the view there -- the water mask is anchored to that
  // event's own AOI, so showing it at whatever address was previously
  // typed would likely render no water at all.
  useEffect(() => {
    if (waterMode !== "historical" || selectedEventId || historicalEvents.length === 0) return;
    const ev = historicalEvents[0];
    setSelectedEventId(ev.id);
    setSelectedPhase(ev.phases[0]);
    setAddressInput(ev.name);
    setGeocodeError(null);
    setRadiusM(HISTORICAL_DEFAULT_RADIUS_M);
    setSelectedGaridSite(null);
    setPoint({ lat: ev.lat, lon: ev.lon, label: ev.name });
  }, [waterMode, selectedEventId, historicalEvents]);

  function handleEventChange(id: string) {
    setSelectedEventId(id);
    const ev = historicalEvents.find((e) => e.id === id);
    if (ev) {
      setSelectedPhase(ev.phases[0]);
      setAddressInput(ev.name);
      setGeocodeError(null);
      setRadiusM(HISTORICAL_DEFAULT_RADIUS_M);
      setSelectedGaridSite(null);
      setPoint({ lat: ev.lat, lon: ev.lon, label: ev.name });
    }
  }

  const selectedEvent = historicalEvents.find((e) => e.id === selectedEventId) ?? null;

  // Jumping to a GARID site always means "show me the rainfall simulation
  // here" -- the historical event mode's water mask is anchored to the
  // 2023 Akosombo spillage's own location, so leaving historical mode on
  // would just silently render no water at any GARID site.
  function handleGaridSiteChange(indexStr: string) {
    if (indexStr === "") {
      setSelectedGaridSite(null);
      return;
    }
    const site = garidSites[Number(indexStr)];
    if (!site) return;
    setSelectedGaridSite(site);
    setWaterMode("simulation");
    setSelectedEventId(null);
    setSelectedPhase(null);
    setAddressInput(site.name);
    setGeocodeError(null);
    setRadiusM(GARID_DEFAULT_RADIUS_M);
    setPoint({ lat: site.lat, lon: site.lon, label: site.name });
  }

  // Debounced: dragging the rainfall slider shouldn't fire a fresh
  // Overpass + CA-simulation round trip on every intermediate value.
  useEffect(() => {
    if (!point) return;
    if (waterMode === "historical" && (!selectedEventId || !selectedPhase)) return;
    const handle = setTimeout(() => {
      setSceneLoading(true);
      setPlaying(false);
      setPlayWater(null);
      if (playTimerRef.current) clearInterval(playTimerRef.current);
      const historical = waterMode === "historical" && selectedEventId && selectedPhase
        ? { event: selectedEventId, phase: selectedPhase }
        : undefined;
      fetchFlood3D(point.lat, point.lon, radiusM, rainfallMm, historical)
        .then((res) => {
          setScene(res);
          setSceneError(null);
        })
        .catch((err) => setSceneError(err?.response?.data?.detail ?? err?.message ?? "Could not reach the backend."))
        .finally(() => setSceneLoading(false));
    }, 400);
    return () => clearTimeout(handle);
  }, [point, radiusM, rainfallMm, waterMode, selectedEventId, selectedPhase]);

  useEffect(() => () => {
    if (playTimerRef.current) clearInterval(playTimerRef.current);
  }, []);

  async function playRise() {
    if (!point || playing || !scene) return;
    setPlaying(true);
    setPlayError(null);
    try {
      const res = await fetchFlood3DFrames(point.lat, point.lon, radiusM, rainfallMm);
      const frames = res.frames;
      if (frames.length === 0) {
        setPlaying(false);
        return;
      }
      let i = 0;
      setPlayWater(frames[0]);
      playTimerRef.current = setInterval(() => {
        i += 1;
        if (i >= frames.length) {
          if (playTimerRef.current) clearInterval(playTimerRef.current);
          playTimerRef.current = null;
          setPlaying(false);
          setPlayWater(null);
          return;
        }
        setPlayWater(frames[i]);
      }, PLAY_FRAME_MS);
    } catch (err: unknown) {
      const e = err as { response?: { data?: { detail?: string } }; message?: string };
      setPlayError(e?.response?.data?.detail ?? e?.message ?? "Could not reach the backend.");
      setPlaying(false);
    }
  }

  const waterRecords = playWater ?? scene?.water ?? [];

  const maxTerrainElevation = scene?.terrain.length
    ? Math.max(...scene.terrain.map((d) => d.elevation))
    : 0;

  const layers = scene
    ? [
        new PolygonLayer({
          id: "terrain",
          data: scene.terrain,
          getPolygon: (d) => d.polygon,
          getElevation: (d) => d.elevation,
          extruded: true,
          elevationScale: 1,
          getFillColor: (d) => terrainColor(d.elevation, maxTerrainElevation),
          getLineColor: [0, 0, 0, 0],
        }),
        new PathLayer({
          id: "roads",
          data: scene.roads,
          getPath: (d) => d.path,
          getWidth: 4,
          widthMinPixels: 2,
          getColor: ROAD_COLOR,
        }),
        new PolygonLayer({
          id: "water",
          data: waterRecords,
          getPolygon: (d) => d.polygon,
          getElevation: (d) => d.elevation,
          extruded: true,
          elevationScale: 1,
          getFillColor: (d) => d.color,
          getLineColor: [0, 0, 0, 0],
          updateTriggers: { data: waterRecords },
        }),
        new PolygonLayer({
          id: "buildings",
          data: scene.buildings,
          getPolygon: (d) => d.polygon,
          getElevation: (d) => d.elevation,
          extruded: true,
          elevationScale: 1,
          getFillColor: BUILDING_FILL_COLOR,
          getLineColor: BUILDING_LINE_COLOR,
          lineWidthMinPixels: 1,
        }),
      ]
    : [];

  const DEFAULT_BEARING = 15;
  const [viewState, setViewState] = useState({
    longitude: -0.2037,
    latitude: 5.5642,
    zoom: 16.2,
    pitch: 55,
    bearing: DEFAULT_BEARING,
  });

  // Re-centers on a new point without resetting the zoom/pitch/bearing the
  // user may have already dragged to -- a controlled viewState (not the
  // old initialViewState + remount-by-key trick) is what makes that
  // possible, and is also what the rotate buttons below write into.
  useEffect(() => {
    if (!point) return;
    setViewState((vs) => ({ ...vs, longitude: point.lon, latitude: point.lat }));
  }, [point]);

  function rotateBy(deltaBearing: number) {
    setViewState((vs) => ({ ...vs, bearing: vs.bearing + deltaBearing }));
  }

  function resetRotation() {
    setViewState((vs) => ({ ...vs, bearing: DEFAULT_BEARING }));
  }

  return (
    <>
      <TopBar title="3D Flood View" subtitle="Local 3D visualization of simulated or real historical flood water against real buildings and roads" />

      <div className="f3-warning-banner">
        <span>⚠️</span>
        {scene?.water_source === "historical_event" ? (
          <span>
            <strong>Real observed flood extent, not a new simulation.</strong> Water here is Sentinel-2 MNDWI water
            classification from actual satellite imagery of the 2023 Akosombo/Kpong Dam spillage — a real historical
            event, not a rainfall "what if" scenario. Things to know before reading it: (1) the ground still shows{" "}
            <strong>real GEM-15 terrain relief</strong>, vertically exaggerated{" "}
            {scene?.terrain_exaggeration?.toFixed(1) ?? "2.5"}x for this view (adaptive — a flatter area gets boosted
            more than a hillier one, same approach as the rainfall mode; building height is NOT exaggerated); (2)
            water here is <strong>binary wet/dry extent, not depth</strong>{" "}
            — MNDWI classifies "is this pixel water," not how deep, so it's shown as a single flat color instead of
            depth-binned; (3) every scene has some cloud cover, and cloud/cloud-shadow pixels are masked out and
            excluded, so the flooded area shown — especially at peak — is a <strong>LOWER BOUND</strong>, not the
            full extent; (4) building heights are still footprint-size estimates, same caveat as the rainfall mode.
          </span>
        ) : (
          <span>
            <strong>A visualization aid, not a new simulation.</strong> Water depth here comes from the same
            simulate_ponding() model the Pluvial Flood Simulator uses, run against whichever district's precomputed
            elevation/land-cover grid covers this point (pilot district, or one of the Ayawaso West/Madina/Lower Volta
            extended-coverage regions — see the caption below the scene), then cropped to a small area and shown in 3D.
            Things to know before reading it: (1) the ground now shows <strong>real GEM-15 terrain relief</strong> —
            a grid of small flat-topped cells at the DEM's native ~100m resolution, not a smooth survey mesh, so
            expect a stepped rather than perfectly smooth surface, and it's <strong>vertically exaggerated{" "}
            {scene?.terrain_exaggeration?.toFixed(1) ?? "2.5"}x</strong> for this view (adaptive — a flatter area
            gets boosted more than a hillier one so it doesn't look like a flat tabletop) — building height and water
            depth below are NOT exaggerated; (2){" "}
            <strong>building heights are estimated</strong> from footprint size, not real survey data (OSM rarely has
            building height for Accra); (3) water depth uses <strong>true scale, not exaggerated</strong> — so it will
            often look thin next to a building, which is the honest picture, not a rendering bug; (4) the DEM feeding
            the simulation has that area's mapped rivers/drains <strong>burned in</strong> so water routes toward real
            channels instead of spreading as uniform sheet flow — a coarse ~100m-grid correction, not surveyed channel
            geometry; (5) water is <strong>hidden under building footprints</strong> here so it never renders as
            pooling through a wall — this only fixes the picture, it does NOT reroute that water around the building
            (the CA simulation has no building obstacles), so treat footprint edges as a rendering cutoff, not a true
            flood boundary.
          </span>
        )}
      </div>

      {sceneError && (
        <Card>
          <p className="error-text">{sceneError}</p>
        </Card>
      )}

      <Card>
        <div className="f3-controls">
          <label className="f3-address-row">
            <span>Location</span>
            <div className="f3-address-control">
              <input
                type="text"
                placeholder={DEFAULT_ADDRESS}
                value={addressInput}
                onChange={(e) => {
                  setAddressInput(e.target.value);
                  setSelectedGaridSite(null);
                }}
                onKeyDown={(e) => e.key === "Enter" && checkLocation()}
                disabled={waterMode === "historical"}
              />
              <button type="button" onClick={() => checkLocation()} disabled={geocoding || waterMode === "historical"}>
                {geocoding ? "Checking…" : "Check"}
              </button>
            </div>
            {waterMode === "historical" ? (
              <span className="section-caption">Locked to this event's own location — switch back to "Rainfall scenario" to search a different address.</span>
            ) : (
              geocodeError && <span className="error-text f3-geocode-error">{geocodeError}</span>
            )}
          </label>

          <label className="f3-radius-row">
            <span>View radius</span>
            <select value={radiusM} onChange={(e) => setRadiusM(Number(e.target.value))}>
              {(waterMode === "historical" ? HISTORICAL_RADIUS_OPTIONS : RADIUS_OPTIONS).map((r) => (
                <option key={r} value={r}>
                  {r}m
                </option>
              ))}
            </select>
          </label>

          <label className="f3-radius-row">
            <span>Water source</span>
            <select
              value={waterMode}
              onChange={(e) => setWaterMode(e.target.value as "simulation" | "historical")}
              disabled={historicalEvents.length === 0}
            >
              <option value="simulation">Rainfall scenario</option>
              <option value="historical">Historical event (real satellite data)</option>
            </select>
          </label>

          {garidSites.length > 0 && (
            <label className="f3-radius-row">
              <span>GARID site</span>
              <select
                value={selectedGaridSite ? garidSites.indexOf(selectedGaridSite) : ""}
                onChange={(e) => handleGaridSiteChange(e.target.value)}
              >
                <option value="">— jump to a GARID project site —</option>
                {garidSites.map((site, i) => (
                  <option key={i} value={i}>
                    {site.name} ({site.level ?? "unscored"})
                  </option>
                ))}
              </select>
            </label>
          )}

          {waterMode === "simulation" ? (
            <label className="f3-rainfall-row">
              <span>Rainfall (mm)</span>
              <div className="f3-slider-control">
                <input type="range" min={0} max={180} step={5} value={rainfallMm} onChange={(e) => setRainfallMm(Number(e.target.value))} />
                <span className="f3-slider-value">{rainfallMm}mm</span>
              </div>
            </label>
          ) : (
            <>
              <label className="f3-radius-row">
                <span>Event</span>
                <select value={selectedEventId ?? ""} onChange={(e) => handleEventChange(e.target.value)}>
                  {historicalEvents.map((ev) => (
                    <option key={ev.id} value={ev.id}>{ev.name}</option>
                  ))}
                </select>
              </label>
              <label className="f3-radius-row">
                <span>Phase</span>
                <select value={selectedPhase ?? ""} onChange={(e) => setSelectedPhase(e.target.value)}>
                  {selectedEvent?.phases.map((ph) => (
                    <option key={ph} value={ph}>
                      {ph} ({selectedEvent.dates[ph]})
                    </option>
                  ))}
                </select>
              </label>
            </>
          )}
        </div>
      </Card>

      {!point && !geocoding && (
        <Card>
          <p className="section-caption">Enter a location to build the 3D scene.</p>
        </Card>
      )}

      {point && (
        <>
          <Card>
            <div className="f3-play-row">
              <button
                type="button"
                className="f3-play-button"
                onClick={playRise}
                disabled={playing || !scene || scene.water_source !== "simulated"}
              >
                {playing ? "Playing…" : "▶ Play rise"}
              </button>
              <p className="section-caption f3-play-caption">
                {scene && scene.water_source !== "simulated"
                  ? "Not available for a historical event — there's no CA progression to animate between 3 independent observed snapshots."
                  : "\"Play rise\" replays the same CA model's own iteration order as a progression — there's no real-world seconds-per-frame meaning, only earlier-vs-later in how the water redistributes."}
              </p>
            </div>
            {playError && <p className="error-text">{playError}</p>}
          </Card>

          {sceneLoading && <p className="section-caption">Building scene…</p>}

          <div className="f3-scene-wrap" ref={sceneWrapRef}>
            <DeckGL
              viewState={viewState}
              onViewStateChange={({ viewState: vs }) => setViewState(vs as typeof viewState)}
              controller={true}
              layers={layers}
            />
            <FullscreenToggle targetRef={sceneWrapRef} />
            <div className="f3-rotate-controls">
              <button type="button" title="Rotate left" aria-label="Rotate left" onClick={() => rotateBy(-30)}>
                ↺
              </button>
              <button type="button" title="Reset rotation" aria-label="Reset rotation" onClick={resetRotation}>
                ⟲
              </button>
              <button type="button" title="Rotate right" aria-label="Rotate right" onClick={() => rotateBy(30)}>
                ↻
              </button>
            </div>
            <div className="f3-scene-legend">
              {scene?.water_source === "historical_event" ? (
                <span>🟦 Observed flood extent (Sentinel-2 MNDWI, lower bound)</span>
              ) : (
                DEPTH_LEGEND.map((d) => (
                  <span key={d.label}>
                    {d.emoji} {d.label}
                  </span>
                ))
              )}
            </div>
          </div>

          {scene && (
            <Card>
              {scene.water_source === "historical_event" ? (
                <>
                  <p className="section-caption">
                    {point.label.split(",")[0]} · {scene.n_buildings} buildings · showing REAL observed flood extent
                    for {selectedEvent?.name ?? selectedEventId} — {selectedPhase} phase ({scene.event_phase_date}).
                  </p>
                  <p className="section-caption">
                    This is Sentinel-2 MNDWI water classification, not a depth model — extent only, at true scale, no
                    vertical exaggeration. Cloud-masked pixels in the optical scene are filled in from Sentinel-1
                    radar (not blocked by cloud) where available; any remaining gap is still a lower bound, not the
                    full flooded area.
                  </p>
                </>
              ) : (
                <>
                  <p className="section-caption">
                    {point.label.split(",")[0]} · {scene.n_buildings} buildings · rainfall {rainfallMm}mm (converged
                    state) · {DEPTH_LEGEND.map((d) => `${d.emoji} ${d.label.split(" (")[0].toLowerCase()}`).join(" · ")}{" "}
                    standing water.
                    {scene.coverage !== "pilot" && <> Simulated using the {regionLabel(scene.coverage)} grid.</>}
                  </p>
                  <p className="section-caption">
                    Water extent is smoothed from a coarse ~100m simulation grid (only a handful of raw cells fall inside
                    this small a radius) — read the smooth-looking boundary as an approximate extent, not a surveyed
                    flood line.
                  </p>
                </>
              )}
              {scene.n_buildings === 0 && (
                <p className="section-caption">No OSM building footprints returned for this area/radius — try a larger radius.</p>
              )}
              {selectedGaridSite && (
                <p className="section-caption">
                  GARID site: {selectedGaridSite.category}
                  {selectedGaridSite.level
                    ? ` · ${selectedGaridSite.level} (score ${selectedGaridSite.score})`
                    : " · outside this project's risk-grid coverage"}{" "}
                  — score/level are this project's own risk grid, not GARID's own site-selection methodology.
                </p>
              )}
            </Card>
          )}
        </>
      )}
    </>
  );
}
