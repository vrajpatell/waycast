import type { Analysis } from "../types";
import { duration, when } from "../lib/format";
import { Shield } from "./Shield";

/** The recommended route, set like a highway guide sign. Turns into a red regulatory sign when every route has No Travel miles. */
export function Recommendation({ analysis }: { analysis: Analysis }) {
  const rec = analysis.recommendation;
  const route = analysis.routes.find((r) => r.id === rec.route_id)!;
  const stop = rec.status === "no_travel";
  return (
    <section className={`sign sign-${rec.status}`} aria-labelledby="sign-title">
      <div className="sign-top">
        <Shield id={route.id} size={40} />
        <div>
          <h2 id="sign-title">{stop ? "Delay departure" : `Take ${route.label}`}</h2>
          <p className="sign-sub">
            {Math.round(route.distance_miles).toLocaleString()} mi, {duration(route.trip_seconds)}, arrive {when(route.arrival_iso)}
          </p>
        </div>
      </div>
      <p className="sign-headline">{rec.headline}</p>
      {rec.reasons.length > 0 && (
        <ul className="sign-reasons">
          {rec.reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      )}
      {analysis.meta.routes_found < 3 && (
        <p className="sign-note">Only {analysis.meta.routes_found} distinct route{analysis.meta.routes_found > 1 ? "s" : ""} exist between these places.</p>
      )}
    </section>
  );
}
