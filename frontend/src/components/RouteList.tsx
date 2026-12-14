import { memo } from "react";
import type { Route } from "../types";
import { RISK_COLOR, RISK_INK, RISK_LABEL } from "../lib/risk";
import { checkpointSpans } from "../lib/geo";
import { duration, when } from "../lib/format";
import { Shield } from "./Shield";

interface Props {
  routes: Route[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onFocusCheckpoint: (routeId: string, index: number) => void;
}

/** Risk along the route by distance: one block per checkpoint span. */
export function RiskRibbon({ route, onPick }: { route: Route; onPick?: (i: number) => void }) {
  const spans = checkpointSpans(route.checkpoints, route.distance_miles);
  return (
    <div className="ribbon" role="img" aria-label={`${route.label} risk by mile`}>
      {spans.map(([a, b], i) => {
        const lvl = route.checkpoints[i].risk.level;
        return (
          <span
            key={i}
            style={{ flexGrow: Math.max(0.001, b - a), background: RISK_COLOR[lvl] }}
            title={`Mile ${Math.round(route.checkpoints[i].mile)}: ${RISK_LABEL[lvl]}`}
            onClick={onPick ? (e) => (e.stopPropagation(), onPick(i)) : undefined}
          />
        );
      })}
    </div>
  );
}

function MilesStat({ value, label, level }: { value: number; label: string; level: 3 | 4 | 5 }) {
  return (
    <div className={`stat${value > 0 ? " stat-hot" : ""}`}>
      <strong style={value > 0 ? { color: level === 5 ? RISK_COLOR[5] : RISK_COLOR[level] } : undefined}>{value > 0 && value < 0.1 ? "<0.1" : Number(value.toFixed(1))}</strong>
      <span>{label} mi</span>
    </div>
  );
}

function RouteListImpl({ routes, selectedId, onSelect, onFocusCheckpoint }: Props) {
  return (
    <ol className="routes" aria-label="Routes, safest first">
      {routes.map((r) => {
        const s = r.summary;
        const sel = r.id === selectedId;
        return (
          <li key={r.id}>
            <button type="button" className={`route${sel ? " is-selected" : ""}`} aria-pressed={sel} onClick={() => onSelect(r.id)}>
              <div className="route-head">
                <Shield id={r.id} size={26} muted={!r.recommended} />
                <div className="route-name">
                  <strong>{r.label}</strong>
                  <span>{s.max_risk === 5 ? "Do not travel" : r.recommended ? "Recommended" : `Ranked ${r.rank} of ${routes.length}`}</span>
                </div>
                <span className="pill" style={{ background: RISK_COLOR[s.max_risk], color: RISK_INK[s.max_risk] }}>
                  Worst: {s.max_risk_label}
                </span>
              </div>
              <div className="route-facts">
                <span>{Math.round(r.distance_miles).toLocaleString()} mi</span>
                <span title={`Driving ${duration(r.drive_seconds)}${r.rest_seconds ? `, rest ${duration(r.rest_seconds)}` : ""}`}>
                  {duration(r.trip_seconds)}
                </span>
                <span>Arrive {when(r.arrival_iso)}</span>
              </div>
              <RiskRibbon route={r} onPick={(i) => onFocusCheckpoint(r.id, i)} />
              <div className="route-stats">
                <MilesStat value={s.no_travel_miles} label="No Travel" level={5} />
                <MilesStat value={s.severe_miles} label="Severe" level={4} />
                <MilesStat value={s.high_miles} label="High" level={3} />
                <div className="stat">
                  <strong>{s.avg_risk.toFixed(2)}</strong>
                  <span>avg risk of 5</span>
                </div>
              </div>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

export const RouteList = memo(RouteListImpl);
