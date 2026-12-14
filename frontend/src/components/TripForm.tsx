import { useState, type FormEvent } from "react";
import type { AnalyzeRequest, Interval } from "../types";
import { timezoneName, toLocalInput } from "../lib/format";

interface Props {
  loading: boolean;
  onSubmit: (req: AnalyzeRequest) => void;
}

const SAMPLES = [
  { from: "Denver, CO", to: "Salt Lake City, UT", load: 42000 },
  { from: "Chicago, IL", to: "Minneapolis, MN", load: 34000 },
  { from: "Dallas, TX", to: "Albuquerque, NM", load: 28000 },
];

function nextHour(): string {
  const d = new Date(Date.now() + 60 * 60 * 1000);
  d.setMinutes(0, 0, 0);
  return toLocalInput(d);
}

export function TripForm({ loading, onSubmit }: Props) {
  const [origin, setOrigin] = useState("Denver, CO");
  const [destination, setDestination] = useState("Salt Lake City, UT");
  const [departure, setDeparture] = useState(nextHour);
  const [load, setLoad] = useState("42000");
  const [interval, setStep] = useState<Interval>(25);
  const [hos, setHos] = useState(true);
  const [problem, setProblem] = useState<string | null>(null);

  const min = toLocalInput(new Date(Date.now() - 60 * 60 * 1000));
  const max = toLocalInput(new Date(Date.now() + 7 * 24 * 3600 * 1000));

  function build(o = origin, d = destination, w = load): AnalyzeRequest | null {
    const weight = Number(w);
    if (!o.trim() || !d.trim()) return fail("Enter both an origin and a destination.");
    if (o.trim().toLowerCase() === d.trim().toLowerCase()) return fail("Origin and destination must be different places.");
    if (!w.trim() || !Number.isFinite(weight) || weight < 0 || weight > 120000) return fail("Load weight must be between 0 and 120,000 lb.");
    const dep = new Date(departure);
    if (Number.isNaN(dep.getTime())) return fail("Pick a departure date and time.");
    if (departure < min || departure > max) return fail("Choose a departure within the next seven days.");
    setProblem(null);
    return { origin: o.trim(), destination: d.trim(), departure: dep.toISOString(), load_weight_lb: weight, interval_miles: interval, hos_enabled: hos };
  }
  function fail(msg: string): null {
    setProblem(msg);
    return null;
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    const req = build();
    if (req) onSubmit(req);
  }

  function pickSample(s: (typeof SAMPLES)[number], demo = false) {
    setOrigin(s.from);
    setDestination(s.to);
    if (!demo) setLoad(String(s.load));
    const req = build(s.from, s.to, demo ? load : String(s.load));
    if (req) onSubmit({ ...req, demo });
  }

  return (
    <form className="trip" onSubmit={submit} noValidate>
      <div className="trip-ends">
        <label className="field">
          <span>From</span>
          <input value={origin} onChange={(e) => setOrigin(e.target.value)} placeholder="City, state or lat, lon" autoComplete="off" required />
        </label>
        <button
          type="button"
          className="swap"
          aria-label="Swap origin and destination"
          title="Swap origin and destination"
          onClick={() => {
            setOrigin(destination);
            setDestination(origin);
          }}
        >
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M5 2v10M2 9l3 3 3-3M11 14V4M8 7l3-3 3 3" /></svg>
        </button>
        <label className="field">
          <span>To</span>
          <input value={destination} onChange={(e) => setDestination(e.target.value)} placeholder="City, state or lat, lon" autoComplete="off" required />
        </label>
      </div>

      <div className="trip-row">
        <label className="field">
          <span>Departure <small>{timezoneName.replace(/_/g, " ")}</small></span>
          <input type="datetime-local" value={departure} min={min} max={max} onChange={(e) => setDeparture(e.target.value)} required />
        </label>
        <label className="field">
          <span>Load weight <small>lb</small></span>
          <input type="number" inputMode="numeric" min={0} max={120000} step={1} value={load} onChange={(e) => setLoad(e.target.value)} required />
        </label>
      </div>

      <div className="trip-row trip-row-tight">
        <fieldset className="segmented">
          <legend>Check weather every</legend>
          {([10, 25, 50] as const).map((mi) => (
            <label key={mi} className={interval === mi ? "on" : ""}>
              <input type="radio" name="interval" value={mi} checked={interval === mi} onChange={() => setStep(mi)} />
              {mi} mi
            </label>
          ))}
        </fieldset>
        <label className="check" title="Adds the FMCSA 30-minute break after 8 h of driving and 10 h off duty after 11 h.">
          <input type="checkbox" checked={hos} onChange={(e) => setHos(e.target.checked)} />
          <span>Include required rest stops</span>
        </label>
      </div>

      {problem && <p className="form-problem" role="alert">{problem}</p>}

      <button className="go" type="submit" disabled={loading}>
        {loading ? "Checking routes and forecasts…" : "Compare routes"}
      </button>

      <div className="samples" aria-label="Sample trips">
        <button type="button" className="demo" disabled={loading} onClick={() => pickSample(SAMPLES[0], true)}>
          Storm demo · simulated
        </button>
        {SAMPLES.map((s) => (
          <button type="button" key={s.from} disabled={loading} onClick={() => pickSample(s)}>
            {s.from.split(",")[0]} to {s.to.split(",")[0]}
          </button>
        ))}
      </div>
      <p className="fineprint">Live trips share corridor coordinates with Open-Meteo. OSRM uses car roads. Check truck restrictions before driving.</p>
    </form>
  );
}
