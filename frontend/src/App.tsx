import { useCallback, useRef, useState } from "react";
import { analyze, ApiError } from "./api";
import type { Analysis, AnalyzeRequest, HeatMetric } from "./types";
import { TripForm } from "./components/TripForm";
import { Recommendation } from "./components/Recommendation";
import { RouteList } from "./components/RouteList";
import { CheckpointTable } from "./components/CheckpointTable";
import { MapView } from "./components/MapView";
import { ForecastScrubber } from "./components/ForecastScrubber";
import { lb } from "./lib/format";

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
    setError(null);
    try {
      const result = await analyze(req, ctl.signal);
      setAnalysis(result);
      setSelectedId(result.recommendation.route_id);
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
            <Recommendation analysis={analysis} />
            <h2 className="section-title">
              Routes, safest first <small>{lb(analysis.request.load_weight_lb)} load</small>
            </h2>
            <RouteList routes={analysis.routes} selectedId={selectedId} onSelect={setSelectedId} onFocusCheckpoint={focusCheckpoint} />
            {selected && <CheckpointTable route={selected} intervalMiles={analysis.request.interval_miles} onFocus={focusCheckpoint} />}
            <p className="fineprint">
              Routing by {analysis.meta.routing_provider.startsWith("openrouteservice") ? "OpenRouteService (truck profile)" : "OSRM"}, truck speeds capped at{" "}
              {analysis.meta.truck_speed_cap_mph} mph. Forecasts from Open-Meteo.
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
