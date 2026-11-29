import { useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fetchExposure } from "../../api/exposure";
import type { ExposureZone } from "../../api/types";
import { LEVEL_RANK, SIGNAL_TEAL, STEEL_BLUE } from "../../colors";
import { TopBar } from "../../components/TopBar";
import { Card, KpiTile, LevelPill } from "../../components/ui";
import { matchesQuery } from "../../searchMatch";
import "./Exposure.css";

// Mirrors streamlit_app/features/govt_exposure.py exactly -- the one
// Planning screen whose Streamlit original has no map at all, so none
// is added here either (KPI/chart/table only, not a scope gap).

interface AssemblyTotals {
  assembly: string;
  population: number;
  buildings: number;
}

function groupByAssembly(zones: ExposureZone[]): AssemblyTotals[] {
  const map = new Map<string, { population: number; buildings: number }>();
  for (const z of zones) {
    const g = map.get(z.assembly) ?? { population: 0, buildings: 0 };
    g.population += z.estimated_population;
    g.buildings += z.n_buildings;
    map.set(z.assembly, g);
  }
  return [...map.entries()]
    .map(([assembly, g]) => ({ assembly, population: g.population, buildings: g.buildings }))
    .sort((a, b) => b.population - a.population);
}

export function Exposure() {
  const [zones, setZones] = useState<ExposureZone[]>([]);
  const [sourceNote, setSourceNote] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetchExposure()
      .then((res) => {
        if (cancelled) return;
        setZones(res.zones);
        setSourceNote(res.source_note);
        setError(null);
      })
      .catch((err) => !cancelled && setError(err?.response?.data?.detail ?? err?.message ?? "Could not reach the backend."))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, []);

  const filteredZones = zones.filter((z) => matchesQuery([z.assembly, z.zone_id], query));

  const totalPop = zones.reduce((s, z) => s + z.estimated_population, 0);
  const totalBuildings = zones.reduce((s, z) => s + z.n_buildings, 0);
  const highRisk = zones.filter((z) => z.level === "High" || z.level === "Very High");
  const highRiskPop = highRisk.reduce((s, z) => s + z.estimated_population, 0);
  const highRiskBuildings = highRisk.reduce((s, z) => s + z.n_buildings, 0);

  // Same assembly ordering (by population, descending) drives both charts
  // below -- mirrors govt_exposure.py's by_assembly, which sorts once and
  // reuses that order for the buildings chart too, not a second sort.
  const chartData = useMemo(() => [...groupByAssembly(filteredZones)].reverse(), [filteredZones]);

  const top20 = useMemo(
    () =>
      [...filteredZones]
        .sort((a, b) => LEVEL_RANK[b.level] - LEVEL_RANK[a.level] || b.estimated_population - a.estimated_population)
        .slice(0, 20),
    [filteredZones],
  );

  return (
    <>
      <TopBar
        title="Population / Infrastructure Exposure"
        subtitle="Estimated population and infrastructure exposed at each risk level"
        search={{ value: query, onChange: setQuery, placeholder: "Search by assembly name or zone…" }}
      />

      {error && (
        <Card>
          <p className="error-text">{error}</p>
        </Card>
      )}

      {loading && <p className="section-caption">Loading…</p>}

      {sourceNote && <p className="section-caption ex-source-note">{sourceNote}</p>}

      {zones.length > 0 && (
        <>
          <section className="section-kpis">
            <Card>
              <KpiTile label="Estimated population" value={totalPop.toLocaleString(undefined, { maximumFractionDigits: 0 })} />
            </Card>
            <Card>
              <KpiTile label="Buildings" value={totalBuildings.toLocaleString()} />
            </Card>
            <Card>
              <KpiTile
                label="Population in High+ zones"
                value={highRiskPop.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                note={totalPop > 0 ? `${((100 * highRiskPop) / totalPop).toFixed(1)}% of total` : undefined}
              />
            </Card>
            <Card>
              <KpiTile
                label="Buildings in High+ zones"
                value={highRiskBuildings.toLocaleString()}
                note={totalBuildings > 0 ? `${((100 * highRiskBuildings) / totalBuildings).toFixed(1)}% of total` : undefined}
              />
            </Card>
          </section>

          {filteredZones.length === 0 ? (
            <Card>
              <p className="section-caption">No zones match "{query}".</p>
            </Card>
          ) : (
            <>
              <div className="ex-chart-row">
                <Card>
                  <h2 className="section-title">Population by assembly</h2>
                  <ResponsiveContainer width="100%" height={Math.max(220, 46 * chartData.length)}>
                    <BarChart data={chartData} layout="vertical" margin={{ left: 8, right: 16, top: 8, bottom: 8 }}>
                      <CartesianGrid horizontal={false} stroke="var(--surface-border-soft)" />
                      <XAxis type="number" tick={{ fontSize: 11, fill: "var(--text-secondary)" }} allowDecimals={false} />
                      <YAxis type="category" dataKey="assembly" width={170} tick={{ fontSize: 11.5, fill: "var(--text-primary)" }} />
                      <Tooltip
                        formatter={(v) => Number(v).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                        contentStyle={{ fontFamily: "inherit", fontSize: 12, borderRadius: 8 }}
                      />
                      <Bar dataKey="population" fill={SIGNAL_TEAL} radius={[0, 4, 4, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </Card>
                <Card>
                  <h2 className="section-title">Buildings by assembly</h2>
                  <ResponsiveContainer width="100%" height={Math.max(220, 46 * chartData.length)}>
                    <BarChart data={chartData} layout="vertical" margin={{ left: 8, right: 16, top: 8, bottom: 8 }}>
                      <CartesianGrid horizontal={false} stroke="var(--surface-border-soft)" />
                      <XAxis type="number" tick={{ fontSize: 11, fill: "var(--text-secondary)" }} allowDecimals={false} />
                      <YAxis type="category" dataKey="assembly" width={170} tick={{ fontSize: 11.5, fill: "var(--text-primary)" }} />
                      <Tooltip formatter={(v) => Number(v).toLocaleString()} contentStyle={{ fontFamily: "inherit", fontSize: 12, borderRadius: 8 }} />
                      <Bar dataKey="buildings" fill={STEEL_BLUE} radius={[0, 4, 4, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </Card>
              </div>

              <Card>
                <h2 className="section-title">Exposure vs. risk — which zones carry the most people at the highest risk?</h2>
                <div className="ex-table-scroll">
                  <table className="ex-table">
                    <thead>
                      <tr>
                        <th>Zone</th>
                        <th>Assembly</th>
                        <th>Level</th>
                        <th>Score</th>
                        <th>Est. Population</th>
                        <th>Buildings</th>
                      </tr>
                    </thead>
                    <tbody>
                      {top20.map((z) => (
                        <tr key={z.zone_id}>
                          <td>{z.zone_id}</td>
                          <td>{z.assembly}</td>
                          <td>
                            <LevelPill level={z.level} />
                          </td>
                          <td>{z.score.toFixed(1)}</td>
                          <td>{z.estimated_population.toLocaleString(undefined, { maximumFractionDigits: 0 })}</td>
                          <td>{z.n_buildings.toLocaleString()}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="section-caption ex-table-caption">
                  Sorted by risk level (Very High first), then population within each level. Not a formal exposure
                  model (that would combine hazard probability × exposure × vulnerability) — a simple ranking to
                  help prioritize outreach.
                </p>
              </Card>
            </>
          )}
        </>
      )}
    </>
  );
}
