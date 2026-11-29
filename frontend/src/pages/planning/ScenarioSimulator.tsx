import { useEffect, useMemo, useState } from "react";
import { fetchScenarioZones } from "../../api/scenario";
import type { Level, ScenarioZone } from "../../api/types";
import { TopBar } from "../../components/TopBar";
import { Card, KpiTile, LevelPill } from "../../components/ui";
import { matchesQuery } from "../../searchMatch";
import "./ScenarioSimulator.css";

// Mirrors streamlit_app/features/govt_scenario_simulator.py exactly --
// a what-if sensitivity tool, NOT a measured before/after comparison.
// No real completed drainage/road project has before/after data in the
// pilot district, so this uses the identical weighted formula the real
// composite score is built from (geospatial_vulnerability.py) to show
// how sensitive a zone's score is to a hypothetical change. Elevation
// is deliberately not adjustable -- it's terrain, not something a
// drainage project changes.

const W_WATER = 0.45;
const W_ELEV = 0.35;
const W_IMPERVIOUS = 0.2;

function scoreAndLevel(waterPct: number, lowElevPct: number, imperviousPct: number): { score: number; level: Level } {
  const raw = W_WATER * (waterPct / 100) + W_ELEV * (lowElevPct / 100) + W_IMPERVIOUS * (imperviousPct / 100);
  const score = Math.round(Math.max(0, Math.min(100, raw * 100)) * 10) / 10;
  const level: Level = score >= 65 ? "Very High" : score >= 45 ? "High" : score >= 25 ? "Moderate" : "Low";
  return { score, level };
}

const DEFAULT_ZONE_ID = "grid_r11_c14";

export function ScenarioSimulator() {
  const [zones, setZones] = useState<ScenarioZone[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [zoneId, setZoneId] = useState<string | null>(null);
  const [simWater, setSimWater] = useState(0);
  const [simImpervious, setSimImpervious] = useState(0);

  useEffect(() => {
    let cancelled = false;
    fetchScenarioZones()
      .then((res) => {
        if (cancelled) return;
        setZones(res);
        const sorted = [...res].sort((a, b) => a.zone_id.localeCompare(b.zone_id));
        const initial = sorted.find((z) => z.zone_id === DEFAULT_ZONE_ID) ?? sorted[0] ?? null;
        setZoneId(initial?.zone_id ?? null);
        setError(null);
      })
      .catch((err) => !cancelled && setError(err?.response?.data?.detail ?? err?.message ?? "Could not reach the backend."))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, []);

  const currentZone = zones.find((z) => z.zone_id === zoneId) ?? null;

  // Sliders reset to the newly-selected zone's real current values every
  // time the zone changes -- otherwise switching zones would silently
  // carry over the previous zone's hypothetical numbers.
  useEffect(() => {
    const z = zones.find((zz) => zz.zone_id === zoneId);
    if (z) {
      setSimWater(z.water_occ_pct);
      setSimImpervious(z.impervious_pct);
    }
  }, [zoneId, zones]);

  // The dropdown's own selection stays independent of search -- search
  // only narrows which options are offered, same as every other local
  // search in this app. The currently-selected zone is always kept in
  // the list so the <select>'s value never goes stale/blank.
  const zoneOptions = useMemo(() => {
    const matched = zones.filter((z) => matchesQuery([z.zone_id, z.assembly], query));
    if (zoneId && !matched.some((z) => z.zone_id === zoneId)) {
      const current = zones.find((z) => z.zone_id === zoneId);
      if (current) matched.push(current);
    }
    return [...matched].sort((a, b) => a.zone_id.localeCompare(b.zone_id));
  }, [zones, query, zoneId]);

  const sim = currentZone ? scoreAndLevel(simWater, currentZone.low_elev_frac_pct, simImpervious) : null;
  const delta = currentZone && sim ? sim.score - currentZone.score : 0;

  return (
    <>
      <TopBar
        title="Before/After Scenario Simulator"
        subtitle="Model the effect of proposed drain or enforcement interventions"
        search={{ value: query, onChange: setQuery, placeholder: "Search zones to narrow the picker…" }}
      />

      <div className="ss-warning-banner">
        <span>⚠️</span>
        <span>
          <strong>This is a what-if tool, not a measured comparison.</strong> No real before/after data exists for
          any completed drainage or road project in the pilot district. This uses the exact same formula as the
          real vulnerability score to show sensitivity to hypothetical changes — it does not model the actual
          hydraulic effect of any specific intervention.
        </span>
      </div>

      {error && (
        <Card>
          <p className="error-text">{error}</p>
        </Card>
      )}

      {loading && <p className="section-caption">Loading…</p>}

      {zones.length > 0 && (
        <Card>
          <label className="ss-zone-picker">
            Select a zone
            <select value={zoneId ?? ""} onChange={(e) => setZoneId(e.target.value)}>
              {zoneOptions.map((z) => (
                <option key={z.zone_id} value={z.zone_id}>
                  {z.zone_id} — {z.assembly}
                </option>
              ))}
            </select>
          </label>
          {zoneOptions.length === 0 && <p className="section-caption">No zones match "{query}".</p>}
        </Card>
      )}

      {currentZone && sim && (
        <>
          <p className="section-caption ss-zone-caption">
            Zone {currentZone.zone_id} · {currentZone.assembly} · current score {currentZone.score.toFixed(1)} (
            {currentZone.level})
          </p>

          <div className="ss-body">
            <Card className="ss-panel">
              <h2 className="section-title">Current (real, from geospatial_vulnerability.py)</h2>
              <div className="ss-metric-rows">
                <div className="ss-metric-row">
                  <span className="ss-metric-label">SAR water occurrence</span>
                  <span className="ss-metric-value">{currentZone.water_occ_pct.toFixed(1)}%</span>
                </div>
                <div className="ss-metric-row">
                  <span className="ss-metric-label">Low elevation fraction</span>
                  <span className="ss-metric-value">{currentZone.low_elev_frac_pct.toFixed(1)}%</span>
                </div>
                <p className="section-caption ss-not-adjustable">
                  Not adjustable in the scenario — terrain doesn't change with a drainage project.
                </p>
                <div className="ss-metric-row">
                  <span className="ss-metric-label">Impervious cover</span>
                  <span className="ss-metric-value">{currentZone.impervious_pct.toFixed(1)}%</span>
                </div>
              </div>
              <div className="ss-score-block">
                <KpiTile label="Score" value={currentZone.score.toFixed(1)} note={currentZone.level} />
              </div>
            </Card>

            <Card className="ss-panel">
              <h2 className="section-title">Hypothetical scenario</h2>
              <label className="ss-slider-row">
                <span>SAR water occurrence (simulating drainage maintenance)</span>
                <div className="ss-slider-control">
                  <input type="range" min={0} max={100} step={0.5} value={simWater} onChange={(e) => setSimWater(Number(e.target.value))} />
                  <span className="ss-slider-value">{simWater.toFixed(1)}%</span>
                </div>
              </label>
              <label className="ss-slider-row">
                <span>Impervious cover (simulating permeable surfaces/green infrastructure)</span>
                <div className="ss-slider-control">
                  <input
                    type="range"
                    min={0}
                    max={100}
                    step={0.5}
                    value={simImpervious}
                    onChange={(e) => setSimImpervious(Number(e.target.value))}
                  />
                  <span className="ss-slider-value">{simImpervious.toFixed(1)}%</span>
                </div>
              </label>
              <div className="ss-score-block">
                <KpiTile
                  label="Simulated score"
                  value={sim.score.toFixed(1)}
                  note={`${delta >= 0 ? "+" : ""}${delta.toFixed(1)}`}
                  noteTone={delta < 0 ? "good" : delta > 0 ? "bad" : "muted"}
                />
                <div className="ss-sim-level">
                  Simulated level: <LevelPill level={sim.level} />
                </div>
              </div>
            </Card>
          </div>

          <Card>
            <h2 className="section-title">What this does and doesn't show</h2>
            <ul className="ss-caveat-list">
              <li>✅ Shows exactly how much the score (not real-world flood risk) would shift if the two adjustable inputs changed by the amounts you set.</li>
              <li>✅ Uses the identical weighted formula as the real pipeline — no separate/invented model.</li>
              <li>❌ Does NOT simulate the actual hydraulic effect of a specific drain upgrade, culvert size, or paving change.</li>
              <li>
                ❌ Does NOT mean a real project has been measured — elevation stays fixed because it's terrain, not an
                input a project could plausibly move.
              </li>
            </ul>
          </Card>
        </>
      )}
    </>
  );
}
