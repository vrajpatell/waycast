import { memo, useState } from "react";
import type { Route } from "../types";
import { RISK_COLOR, RISK_INK, RISK_LABEL } from "../lib/risk";
import { clock, duration, when } from "../lib/format";

interface Props {
  route: Route;
  intervalMiles: number;
  onFocus: (routeId: string, index: number) => void;
}

type Row = { kind: "cp"; mile: number; i: number } | { kind: "rest"; mile: number; i: number };

function CheckpointTableImpl({ route, intervalMiles, onFocus }: Props) {
  const [open, setOpen] = useState(false);
  const rows: Row[] = [
    ...route.checkpoints.map((c, i) => ({ kind: "cp" as const, mile: c.mile, i })),
    ...route.rest_stops.map((s, i) => ({ kind: "rest" as const, mile: s.mile + 0.001, i })),
  ].sort((a, b) => a.mile - b.mile);
  const visible = open ? rows : rows.slice(0, 8);

  return (
    <section className="cps" aria-labelledby="cps-title">
      <h3 id="cps-title">
        {route.label} checkpoints <small>every {intervalMiles} mi, weather at the truck's arrival time</small>
      </h3>
      <div className="table-scroll"><table>
        <thead>
          <tr>
            <th scope="col">Mile</th>
            <th scope="col">Arrives</th>
            <th scope="col">Wind</th>
            <th scope="col">Rain</th>
            <th scope="col">Snow</th>
            <th scope="col">Risk</th>
          </tr>
        </thead>
        <tbody>
          {visible.map((row) => {
            if (row.kind === "rest") {
              const s = route.rest_stops[row.i];
              return (
                <tr key={`r${row.i}`} className="rest-row">
                  <td>{Math.round(s.mile)}</td>
                  <td colSpan={5}>
                    {s.kind === "break" ? "30 min break" : "10 h off duty"}, {when(s.start_iso)} to {clock(s.end_iso)}
                  </td>
                </tr>
              );
            }
            const cp = route.checkpoints[row.i];
            const lvl = cp.risk.level;
            return (
              <tr
                key={`c${row.i}`}
                tabIndex={0}
                onClick={() => onFocus(route.id, row.i)}
                onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onFocus(route.id, row.i))}
                aria-label={`Mile ${Math.round(cp.mile)}, ${RISK_LABEL[lvl]}. Show on map.`}
              >
                <td>{Math.round(cp.mile)}</td>
                <td title={`${duration(cp.elapsed_seconds)} after departure`}>{when(cp.eta_iso)}</td>
                <td className={cp.risk.factors.wind > 1 ? "hot" : ""}>
                  {Number(cp.weather.wind_mph.toFixed(2))}
                  <small> / {cp.weather.gust_mph == null ? "—" : Math.round(cp.weather.gust_mph)}</small>
                </td>
                <td className={cp.risk.factors.rain > 1 ? "hot" : ""}>{cp.weather.rain_in_hr.toFixed(3)}</td>
                <td className={cp.risk.factors.snow > 1 ? "hot" : ""}>{cp.weather.snow_in_hr.toFixed(3)}</td>
                <td>
                  <span className="pill pill-sm" style={{ background: RISK_COLOR[lvl], color: RISK_INK[lvl] }} title={cp.risk.load_reason ?? undefined}>
                    {RISK_LABEL[lvl]}
                    {cp.risk.load_override ? "*" : ""}
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table></div>
      <p className="cps-foot">
        Wind shows sustained / gust mph. Rain and snow use in/hr. * Load increased the risk.
      </p>
      {rows.length > 8 && (
        <button type="button" className="link" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          {open ? "Show fewer" : `Show all ${route.checkpoints.length} checkpoints`}
        </button>
      )}
    </section>
  );
}

export const CheckpointTable = memo(CheckpointTableImpl);
