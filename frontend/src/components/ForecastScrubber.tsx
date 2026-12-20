import { useEffect, useMemo, useRef, useState } from "react";
import type { Analysis, HeatMetric, Route, Rules } from "../types";
import { bandsFor, METRICS, RISK_COLOR, RISK_LABEL } from "../lib/risk";
import { truckAt } from "../lib/geo";
import { when } from "../lib/format";

interface Props {
  analysis: Analysis;
  route: Route | null;
  hour: number;
  metric: HeatMetric;
  heatVisible: boolean;
  onHour: (h: number) => void;
  onMetric: (m: HeatMetric) => void;
  onHeatVisible: (v: boolean) => void;
}

const HOURS_PER_SECOND = 4;

/**
 * 0-48 h forecast control. Underneath the slider, the selected route's own timeline is drawn on the
 * same time axis (risk by hour, rest stops, arrival), so scrubbing shows where the truck is relative
 * to the weather on the map.
 */
export function ForecastScrubber({ analysis, route, hour, metric, heatVisible, onHour, onMetric, onHeatVisible }: Props) {
  const frames = analysis.heatmap.frames - 1;
  const start = Date.parse(analysis.heatmap.start_iso);
  const [playing, setPlaying] = useState(false);
  const hourRef = useRef(hour);
  hourRef.current = hour;

  useEffect(() => {
    if (!playing) return;
    let raf = 0;
    let last = performance.now();
    const tick = (now: number) => {
      if (now - last < 1000 / 30) {
        raf = requestAnimationFrame(tick);
        return;
      }
      const next = hourRef.current + (Math.min(100, now - last) / 1000) * HOURS_PER_SECOND;
      last = now;
      if (next >= frames) {
        onHour(frames);
        setPlaying(false);
        return;
      }
      onHour(next);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, frames, onHour]);

  useEffect(() => setPlaying(false), [analysis]);

  const now = start + hour * 3600_000;
  const truck = route ? truckAt(route, (now - Date.parse(route.departure_iso)) / 1000) : null;

  const timeline = useMemo(() => {
    if (!route) return null;
    const dep = Date.parse(route.departure_iso);
    const toPct = (t: number) => Math.max(0, Math.min(100, (((t - start) / 3600_000) / frames) * 100));
    const cps = route.checkpoints;
    const blocks = cps.map((cp, i) => {
      const t0 = i === 0 ? dep : dep + ((cps[i - 1].elapsed_seconds + cp.elapsed_seconds) / 2) * 1000;
      const t1 = i === cps.length - 1 ? dep + cp.elapsed_seconds * 1000 : dep + ((cp.elapsed_seconds + cps[i + 1].elapsed_seconds) / 2) * 1000;
      return { left: toPct(t0), width: toPct(t1) - toPct(t0), level: cp.risk.level, i };
    });
    const rests = route.rest_stops.map((s) => ({
      left: toPct(Date.parse(s.start_iso)),
      width: toPct(Date.parse(s.end_iso)) - toPct(Date.parse(s.start_iso)),
      kind: s.kind,
    }));
    const arrival = Date.parse(route.arrival_iso);
    return { blocks, rests, arrivalPct: toPct(arrival), arrivesInWindow: arrival <= start + frames * 3600_000 };
  }, [route, start, frames]);

  const ticks = Array.from({ length: frames / 6 + 1 }, (_, i) => i * 6);
  const status = (() => {
    if (!truck || !route) return null;
    const name = route.label;
    switch (truck.phase) {
      case "waiting":
        return `${name} hasn't departed yet`;
      case "arrived":
        return `${name} has arrived`;
      case "break":
        return `${name}: 30 min break at mile ${Math.round(truck.mile)}`;
      case "off_duty":
        return `${name}: 10 h off duty at mile ${Math.round(truck.mile)}`;
      default:
        return `${name}: mile ${Math.round(truck.mile)}, near ${RISK_LABEL[truck.nearest.risk.level].toLowerCase()} risk`;
    }
  })();

  return (
    <section className="scrub" aria-label="Forecast timeline">
      <div className="scrub-top">
        <button
          type="button"
          className="play"
          onClick={() => {
            if (!playing && hour >= frames) onHour(0);
            setPlaying((p) => !p);
          }}
          aria-label={playing ? "Pause forecast" : "Play forecast"}
        >
          {playing ? (
            <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 3h3v10H4zM9 3h3v10H9z" /></svg>
          ) : (
            <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.5v11l9-5.5z" /></svg>
          )}
        </button>
        <div className="scrub-time">
          <strong>{when(now)}</strong>
          <span>{relative(now - Date.parse(analysis.request.departure_iso))}</span>
        </div>
        <div className="scrub-status" >{status}</div>
        <div className="layer-pick" role="radiogroup" aria-label="Heatmap layer">
          {METRICS.map((m) => (
            <button key={m.id} type="button" role="radio" aria-checked={metric === m.id} className={metric === m.id ? "on" : ""} onClick={() => { onMetric(m.id); onHeatVisible(true); }}>
              {m.label}
            </button>
          ))}
          <button type="button" className={`eye${heatVisible ? "" : " off"}`} aria-pressed={!heatVisible} onClick={() => onHeatVisible(!heatVisible)}>
            {heatVisible ? "Hide" : "Show"}
          </button>
        </div>
      </div>

      <div className="scrub-track">
        <input
          type="range"
          min={0}
          max={frames}
          step={0.25}
          value={hour}
          onChange={(e) => {
            setPlaying(false);
            onHour(Number(e.target.value));
          }}
          aria-label="Forecast hour"
          aria-valuetext={`${when(now)}, ${relative(now - Date.parse(analysis.request.departure_iso))}`}
        />
        {timeline && route && (
          <div className="route-time" aria-hidden="true">
            {timeline.blocks.map((b) => (
              <span key={b.i} className="rt-block" style={{ left: `${b.left}%`, width: `${b.width}%`, background: RISK_COLOR[b.level] }} />
            ))}
            {timeline.rests.map((r, i) => (
              <span key={`r${i}`} className={`rt-rest rt-${r.kind}`} style={{ left: `${r.left}%`, width: `${r.width}%` }} />
            ))}
            {timeline.arrivesInWindow && <span className="rt-arrive" style={{ left: `${timeline.arrivalPct}%` }} />}
          </div>
        )}
        <div className="scrub-ticks" aria-hidden="true">
          {ticks.map((t) => (
            <span key={t} style={{ left: `${(t / frames) * 100}%` }}>
              {t === 0 ? "Depart" : `+${t} h`}
            </span>
          ))}
        </div>
      </div>

      <Legend metric={heatVisible ? metric : "risk"} rules={analysis.rules} />
      <div className="forecast-note">
        {heatVisible ? `Corridor forecast · ${when(start + Math.round(hour) * 3600_000)}` : "Corridor layer hidden"}
        {heatVisible && analysis.heatmap.risk.some(row => row[Math.round(hour)] == null) && " · Grey means unavailable"}
        {" · Road colours show risk at each ETA"}
      </div>
    </section>
  );
}

function relative(ms: number): string {
  const mins = Math.round(ms / 60000);
  if (Math.abs(mins) < 1) return "At departure";
  const h = Math.floor(Math.abs(mins) / 60);
  const m = Math.abs(mins) % 60;
  const text = h ? (m ? `${h} h ${m} min` : `${h} h`) : `${m} min`;
  return mins < 0 ? `${text} before departure` : `${text} after departure`;
}

function Legend({ metric, rules }: { metric: HeatMetric; rules: Rules }) {
  if (metric === "risk") {
    return (
      <div className="legend">
        {([1, 2, 3, 4, 5] as const).map((l) => (
          <span key={l}>
            <i style={{ background: RISK_COLOR[l] }} />
            {RISK_LABEL[l]}
          </span>
        ))}
        <em>Risk includes your load weight</em>
      </div>
    );
  }
  const unit = METRICS.find((m) => m.id === metric)!.unit;
  const stops = bandsFor(metric, rules);
  return (
    <div className="legend">
      <span>
        <i style={{ background: RISK_COLOR[1] }} />
        below {stops[0].threshold}
      </span>
      {stops.map(({threshold: v, level, strict}) => (
        <span key={v}>
          <i style={{ background: RISK_COLOR[level] }} />
          {strict ? `over ${v}` : `${v}+`}
        </span>
      ))}
      <em>{unit}</em>
    </div>
  );
}
