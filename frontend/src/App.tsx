import { useCallback, useRef, useState } from "react";
import { analyze, ApiError } from "./api";
import type { Analysis, AnalyzeRequest, HeatMetric } from "./types";
import { TripForm } from "./components/TripForm";
import { Recommendation } from "./components/Recommendation";
import { RouteList } from "./components/RouteList";
import { CheckpointTable } from "./components/CheckpointTable";
import { MapView } from "./components/MapView";
import { ForecastScrubber } from "./components/ForecastScrubber";
import { lb, whenFull } from "./lib/format";

export default function App() {
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hour, setHour] = useState(0);
  const [metric, setMetric] = useState<HeatMetric>("risk");
  const [heatVisible, setHeatVisible] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [focus, setFocus] = useState<{ routeId: string; index: number; nonce: number } | null>(null);
  const inflight = useRef<AbortController | null>(null);

  const run = useCallback(async (req: AnalyzeRequest) => {
    inflight.current?.abort();
    const ctl = new AbortController();
    inflight.current = ctl;
    setLoading(true);
    setAnalysis(null);
    setError(null);
    try {
      const result = await analyze(req, ctl.signal);
      if (ctl.signal.aborted) return;
      setAnalysis(result);
      setSelectedId(result.routes[0].id);
      setHeatVisible(true);
      setMetric("risk");
      if (window.innerWidth <= 900) window.scrollTo({ top: 0 });
      setHour(0);
      setFocus(null);
    } catch (e) {
      if ((e as Error).name === "AbortError") return;
      setError(e instanceof ApiError ? e.message : "Something went wrong while analysing the trip. Try again.");
    } finally {
      if (inflight.current === ctl) setLoading(false);
    }
  }, []);

  const focusCheckpoint = useCallback((routeId: string, index: number) => {
    setSelectedId(routeId);
    if (window.innerWidth <= 900) window.scrollTo({ top: 0 });
    setFocus({ routeId, index, nonce: Date.now() });
  }, []);

  const selected = analysis?.routes.find((r) => r.id === selectedId) ?? null;

  return (
    <div className="app">
      <aside className="panel">
        <header className="brand">
          <svg viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="6" /><path d="M7 24 L16 7 L25 24 M16 13 v3 M16 19 v3" /></svg>
          <div>
            <h1>Waycast</h1>
            <p>Pick the safest truck route for the weather ahead.</p>
          </div>
        </header>

        <TripForm loading={loading} onSubmit={run} />

        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}

        {analysis && (
          <div className="results" aria-busy={loading}>
            <div className="trip-context">
              <strong>{analysis.request.demo ? "Storm demo · simulated conditions" : "Forecast comparison"}</strong>
              <div>{analysis.request.origin} → {analysis.request.destination}</div>
              <div>Depart {whenFull(analysis.request.departure_iso)} · {lb(analysis.request.load_weight_lb)}</div>
            </div>
            <Recommendation analysis={analysis} />
            {analysis.departure_options.length > 0 && (
              <details className="departures">
                <summary>Compare later departures</summary>
                <p>Same roads and driving times. Each row uses the forecast at every shifted ETA.</p>
                {analysis.departure_options.map(option => (
                  <div key={option.delay_hours}>
                    <b>+{option.delay_hours} h</b>
                    <span>{option.route_id ? `Route ${option.route_id}` : "Delay"}</span>
                    <span>Worst · {option.summary.max_risk_label}</span>
                  </div>
                ))}
              </details>
            )}
            <h2 className="section-title">
              Routes, safest first <small>{lb(analysis.request.load_weight_lb)} load</small>
            </h2>
            <RouteList routes={analysis.routes} selectedId={selectedId} onSelect={setSelectedId} onFocusCheckpoint={focusCheckpoint} />
            {selected && <CheckpointTable route={selected} intervalMiles={analysis.request.interval_miles} onFocus={focusCheckpoint} />}
            <p className="fineprint">
              {analysis.request.demo
                ? "Simulation only. Saved OSRM roads with fictional weather. Do not use for travel."
                : `Calculated ${whenFull(analysis.generated_at)} with Open-Meteo and ${analysis.meta.routing_provider.startsWith("openrouteservice") ? "OpenRouteService (truck)" : "OSRM (car profile, no truck restrictions)"}. Speed cap ${analysis.meta.truck_speed_cap_mph} mph.`}
              {analysis.request.hos_enabled ? " Arrival times include required rest stops." : " Arrival times exclude rest stops."}
            </p>
          </div>
        )}
      </aside>

      <main className="stage">
        <MapView
          analysis={analysis}
          selectedId={selectedId}
          hour={hour}
          metric={metric}
          heatVisible={heatVisible}
          focus={focus}
          onSelect={setSelectedId}
          onFocus={focusCheckpoint}
        />
        {!analysis && !loading && (
          <div className="stage-empty">
            <p>Enter a trip to compare three routes by forecast wind, rain and snow along the way.</p>
          </div>
        )}
        {loading && (
          <div className="stage-loading" role="status">
            <span className="spinner" aria-hidden="true" />
            Finding routes and checking the forecast at every checkpoint…
          </div>
        )}
        {analysis && (
          <ForecastScrubber
            analysis={analysis}
            route={selected}
            hour={hour}
            metric={metric}
            heatVisible={heatVisible}
            onHour={setHour}
            onMetric={setMetric}
            onHeatVisible={setHeatVisible}
          />
        )}
      </main>
    </div>
  );
}
