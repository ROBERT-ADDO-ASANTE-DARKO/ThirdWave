import { useEffect, useRef, useState } from "react";
import { DeckGL, PathLayer, PolygonLayer } from "deck.gl";
import { geocodeAddress } from "../../api/geocode";
import { fetchFlood3D, fetchFlood3DFrames } from "../../api/flood3d";
import type { Flood3DResponse, Flood3DWaterPolygon } from "../../api/types";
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
const DEFAULT_ADDRESS = "Kwame Nkrumah Circle";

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

  // Debounced: dragging the rainfall slider shouldn't fire a fresh
  // Overpass + CA-simulation round trip on every intermediate value.
  useEffect(() => {
    if (!point) return;
    const handle = setTimeout(() => {
      setSceneLoading(true);
      setPlaying(false);
      setPlayWater(null);
      if (playTimerRef.current) clearInterval(playTimerRef.current);
      fetchFlood3D(point.lat, point.lon, radiusM, rainfallMm)
        .then((res) => {
          setScene(res);
          setSceneError(null);
        })
        .catch((err) => setSceneError(err?.response?.data?.detail ?? err?.message ?? "Could not reach the backend."))
        .finally(() => setSceneLoading(false));
    }, 400);
    return () => clearTimeout(handle);
  }, [point, radiusM, rainfallMm]);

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

  const viewKey = point ? `${point.lat.toFixed(5)},${point.lon.toFixed(5)}` : "none";
  const initialViewState = {
    longitude: point?.lon ?? -0.2037,
    latitude: point?.lat ?? 5.5642,
    zoom: 16.2,
    pitch: 55,
    bearing: 15,
  };

  return (
    <>
      <TopBar title="3D Flood View" subtitle="Local 3D visualization of simulated water against real buildings and roads" />

      <div className="f3-warning-banner">
        <span>⚠️</span>
        <span>
          <strong>A visualization aid, not a new simulation.</strong> Water depth here comes from the same
          simulate_ponding() model the Pluvial Flood Simulator uses, run against whichever district's precomputed
          elevation/land-cover grid covers this point (pilot district, or one of the Ayawaso West/Madina/Lower Volta
          extended-coverage regions — see the caption below the scene), then cropped to a small area and shown in 3D.
          Things to know before reading it: (1) the ground now shows <strong>real GEM-15 terrain relief</strong> —
          a grid of small flat-topped cells at the DEM's native ~100m resolution, not a smooth survey mesh, so
          expect a stepped rather than perfectly smooth surface, and it's <strong>vertically exaggerated
          (2.5x)</strong> so relief reads at this view's close-up radius — building height and water depth below
          are NOT exaggerated; (2){" "}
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
                onChange={(e) => setAddressInput(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && checkLocation()}
              />
              <button type="button" onClick={() => checkLocation()} disabled={geocoding}>
                {geocoding ? "Checking…" : "Check"}
              </button>
            </div>
            {geocodeError && <span className="error-text f3-geocode-error">{geocodeError}</span>}
          </label>

          <label className="f3-radius-row">
            <span>View radius</span>
            <select value={radiusM} onChange={(e) => setRadiusM(Number(e.target.value))}>
              {RADIUS_OPTIONS.map((r) => (
                <option key={r} value={r}>
                  {r}m
                </option>
              ))}
            </select>
          </label>

          <label className="f3-rainfall-row">
            <span>Rainfall (mm)</span>
            <div className="f3-slider-control">
              <input type="range" min={0} max={180} step={5} value={rainfallMm} onChange={(e) => setRainfallMm(Number(e.target.value))} />
              <span className="f3-slider-value">{rainfallMm}mm</span>
            </div>
          </label>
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
              <button type="button" className="f3-play-button" onClick={playRise} disabled={playing || !scene}>
                {playing ? "Playing…" : "▶ Play rise"}
              </button>
              <p className="section-caption f3-play-caption">
                "Play rise" replays the same CA model's own iteration order as a progression — there's no real-world
                seconds-per-frame meaning, only earlier-vs-later in how the water redistributes.
              </p>
            </div>
            {playError && <p className="error-text">{playError}</p>}
          </Card>

          {sceneLoading && <p className="section-caption">Building scene…</p>}

          <div className="f3-scene-wrap" ref={sceneWrapRef}>
            <DeckGL key={viewKey} initialViewState={initialViewState} controller={true} layers={layers} />
            <FullscreenToggle targetRef={sceneWrapRef} />
            <div className="f3-scene-legend">
              {DEPTH_LEGEND.map((d) => (
                <span key={d.label}>
                  {d.emoji} {d.label}
                </span>
              ))}
            </div>
          </div>

          {scene && (
            <Card>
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
              {scene.n_buildings === 0 && (
                <p className="section-caption">No OSM building footprints returned for this area/radius — try a larger radius.</p>
              )}
            </Card>
          )}
        </>
      )}
    </>
  );
}
