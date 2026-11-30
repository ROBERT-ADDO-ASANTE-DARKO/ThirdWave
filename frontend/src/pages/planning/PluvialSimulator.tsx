import { useEffect, useRef, useState } from "react";
import type L from "leaflet";
import { ImageOverlay, MapContainer, Marker, Tooltip as LeafletTooltip } from "react-leaflet";
import { divIcon } from "leaflet";
import { geocodeAddress } from "../../api/geocode";
import { fetchPluvialSimulation } from "../../api/pluvial";
import type { PluvialSimulation } from "../../api/types";
import { FullscreenToggle } from "../../components/FullscreenToggle";
import { MapStylePicker, StyleTileLayer, type MapStyle } from "../../components/MapStyle";
import { TopBar } from "../../components/TopBar";
import { Card, KpiTile } from "../../components/ui";
import "./PluvialSimulator.css";

// Mirrors streamlit_app/features/govt_inundation_simulator.py exactly --
// a transparent rainfall x land-cover runoff proxy (inundation_model.py,
// ported verbatim to backend/), NOT a calibrated hydraulic model
// (HEC-RAS/SWMM/LISFLOOD-FP). No drain/culvert capacity, channel
// cross-section, or calibrated roughness data exists for the pilot
// district, and the 30m Copernicus DEM is too coarse for trustworthy
// street-scale hydraulics -- the same data-scarcity wall as the
// Before/After Scenario Simulator.

const WARNING_MM = 60;
const CRITICAL_MM = 110;

function markerIcon(depthM: number) {
  const color = depthM > 0.1 ? "#B0241D" : "#1B7A9E";
  return divIcon({
    className: "pf-marker-icon",
    html: `<span style="background:${color}"></span>`,
    iconSize: [16, 16],
    iconAnchor: [8, 8],
  });
}

export function PluvialSimulator() {
  const [rainfallMm, setRainfallMm] = useState(60);
  const [addressInput, setAddressInput] = useState("");
  const [point, setPoint] = useState<{ lat: number; lon: number; label: string } | null>(null);
  const [geocodeError, setGeocodeError] = useState<string | null>(null);
  const [geocoding, setGeocoding] = useState(false);
  const [simulation, setSimulation] = useState<PluvialSimulation | null>(null);
  const [simLoading, setSimLoading] = useState(true);
  const [simError, setSimError] = useState<string | null>(null);
  const [mapStyle, setMapStyle] = useState<MapStyle>("Streets");
  const mapWrapRef = useRef<HTMLDivElement>(null);
  const leafletMapRef = useRef<L.Map>(null);

  // Debounced: dragging the slider shouldn't fire a ~2-4s backend
  // simulation on every intermediate value, only once it settles.
  useEffect(() => {
    const handle = setTimeout(() => {
      setSimLoading(true);
      fetchPluvialSimulation(rainfallMm, point ?? undefined)
        .then((res) => {
          setSimulation(res);
          setSimError(null);
        })
        .catch((err) => setSimError(err?.response?.data?.detail ?? err?.message ?? "Could not reach the backend."))
        .finally(() => setSimLoading(false));
    }, 400);
    return () => clearTimeout(handle);
  }, [rainfallMm, point]);

  async function checkLocation() {
    const address = addressInput.trim();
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

  const center: [number, number] = point
    ? [point.lat, point.lon]
    : simulation
      ? [(simulation.bounds[0][0] + simulation.bounds[1][0]) / 2, (simulation.bounds[0][1] + simulation.bounds[1][1]) / 2]
      : [5.541, -0.301];

  return (
    <>
      <TopBar
        title="Pluvial Flood Simulator"
        subtitle="Simulate surface-water flooding under a given rainfall scenario"
        actions={<MapStylePicker value={mapStyle} onChange={setMapStyle} />}
      />

      <div className="pf-warning-banner">
        <span>⚠️</span>
        <span>
          <strong>This is a simplified proxy, not a hydraulic model.</strong> No HEC-RAS/SWMM/LISFLOOD-FP-style
          simulation is running — there's no drain/culvert capacity, channel cross-section, or calibrated roughness
          data for the pilot district, and the 30m DEM is too coarse for trustworthy street-scale hydraulics. This
          shows rainfall redistributed downhill over real terrain (Copernicus DEM) with a land-cover-based runoff
          coefficient — useful for where water would plausibly collect and roughly how deep, not for engineering
          decisions.
        </span>
      </div>

      {simError && (
        <Card>
          <p className="error-text">{simError}</p>
        </Card>
      )}

      <Card>
        <div className="pf-controls">
          <label className="pf-rainfall-row">
            <span className="pf-rainfall-label">6-hour rainfall depth (mm)</span>
            <div className="pf-slider-control">
              <input type="range" min={0} max={180} step={5} value={rainfallMm} onChange={(e) => setRainfallMm(Number(e.target.value))} />
              <span className="pf-slider-value">{rainfallMm}mm</span>
            </div>
            <span className="pf-rainfall-ref">
              ⚠️ Warning ref: {WARNING_MM}mm · 🔴 Critical ref: {CRITICAL_MM}mm
            </span>
          </label>

          <label className="pf-address-row">
            <span>Check a specific location</span>
            <div className="pf-address-control">
              <input
                type="text"
                placeholder="e.g. Kwame Nkrumah Circle"
                value={addressInput}
                onChange={(e) => setAddressInput(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && checkLocation()}
              />
              <button type="button" onClick={checkLocation} disabled={geocoding}>
                {geocoding ? "Checking…" : "Check"}
              </button>
            </div>
            {geocodeError && <span className="error-text pf-geocode-error">{geocodeError}</span>}
          </label>
        </div>
      </Card>

      <section className="section-kpis">
        <Card>
          <KpiTile label="Area with standing water > 2cm" value={simulation ? `${simulation.area_gt_2cm_pct.toFixed(1)}%` : "—"} />
        </Card>
        <Card>
          <KpiTile label="Deepest simulated ponding" value={simulation ? `${simulation.max_depth_m.toFixed(2)} m` : "—"} />
        </Card>
        <Card>
          {simulation?.point ? (
            <KpiTile
              label={`Depth near ${point?.label.split(",")[0] ?? "location"}`}
              value={`${(simulation.point.depth_m * 100).toFixed(0)} cm`}
              note={`elev ${simulation.point.elevation_m.toFixed(1)}m`}
            />
          ) : (
            <KpiTile label="Depth at a location" value="—" note="enter an address above" />
          )}
        </Card>
      </section>

      {simLoading && <p className="section-caption">Simulating…</p>}

      {simulation && (
        <>
          <div className="pf-map-wrap" ref={mapWrapRef}>
            <MapContainer ref={leafletMapRef} center={center} zoom={point ? 14 : 12} className="pf-map">
              <StyleTileLayer style={mapStyle} />
              <ImageOverlay url={simulation.image_data_uri} bounds={simulation.bounds} opacity={1} />
              {point && simulation.point && (
                <Marker position={[point.lat, point.lon]} icon={markerIcon(simulation.point.depth_m)}>
                  <LeafletTooltip>
                    {point.label}
                    <br />
                    Simulated depth: {(simulation.point.depth_m * 100).toFixed(0)}cm · elev {simulation.point.elevation_m.toFixed(1)}m
                  </LeafletTooltip>
                </Marker>
              )}
            </MapContainer>
            <FullscreenToggle targetRef={mapWrapRef} onToggle={() => setTimeout(() => leafletMapRef.current?.invalidateSize(), 50)} />
            <div className="pf-map-legend">
              <span className="pf-legend-gradient" />
              <span>shallow (~2-15cm)</span>
              <span>→</span>
              <span>moderate</span>
              <span>→</span>
              <span>severe (≥60cm)</span>
            </div>
          </div>

          <Card>
            <p className="section-caption">
              Color scale: pale cyan (shallow, ~2-15cm) → blue (moderate) → violet (severe, ≥60cm). Depths below 2cm
              aren't shown. Isolated low points can show unrealistically deep pooling since this proxy has no storm
              drains actively removing water — treat the deepest single pixels as "needs a real survey," not a
              literal forecast.
            </p>
          </Card>

          <Card>
            <h2 className="section-title">What this does and doesn't show</h2>
            <ul className="pf-caveat-list">
              <li>✅ Uses real terrain (Copernicus DEM) and real land cover (ESA WorldCover) for the pilot district.</li>
              <li>
                ✅ Shows plausible relative differences — low-lying, built-up areas like Circle pond more than
                elevated, vegetated ones, for the same rainfall.
              </li>
              <li>
                ❌ Does NOT model flow velocity, flood timing/duration, or storm drain/culvert capacity — a real
                drain would carry away water this proxy leaves standing.
              </li>
              <li>❌ Is NOT calibrated or validated against a measured flood event — treat depths as indicative, not predictive.</li>
              <li>❌ Not a substitute for real hydraulic modeling (HEC-RAS/SWMM) before any infrastructure decision.</li>
            </ul>
          </Card>
        </>
      )}
    </>
  );
}
