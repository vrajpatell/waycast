import type { ExpressionSpecification } from "maplibre-gl";
import type { Band, HeatMetric, RiskLevel, Rules } from "../types";

/** Tier colours. Sign-shop yellow/orange/red, with a deep plum for "No Travel" so it reads as distinct from Severe. */
export const RISK_COLOR: Record<RiskLevel, string> = {
  1: "#3D8B5A",
  2: "#E2B40C",
  3: "#E36E1B",
  4: "#C42B2F",
  5: "#5E1B5C",
};

export const RISK_LABEL: Record<RiskLevel, string> = {
  1: "Low",
  2: "Moderate",
  3: "High",
  4: "Severe",
  5: "No Travel",
};

export const asLevel = (n: number): RiskLevel => Math.min(5, Math.max(1, Math.round(n))) as RiskLevel;

/** Text colour that stays readable on a tier swatch. */
export const RISK_INK: Record<RiskLevel, string> = {
  1: "#FFFFFF",
  2: "#2A2300",
  3: "#FFFFFF",
  4: "#FFFFFF",
  5: "#FFFFFF",
};

export const METRICS: { id: HeatMetric; label: string; unit: string; key: "risk" | "wind_mph" | "rain_in_hr" | "snow_in_hr" }[] = [
  { id: "risk", label: "Risk", unit: "", key: "risk" },
  { id: "wind", label: "Wind", unit: "mph", key: "wind_mph" },
  { id: "rain", label: "Rain", unit: "in/hr", key: "rain_in_hr" },
  { id: "snow", label: "Snow", unit: "in/hr", key: "snow_in_hr" },
];

export function bandsFor(metric: HeatMetric, rules: Rules): Band[] {
  if (metric === "risk") return ([2, 3, 4, 5] as const).map(level => ({ threshold: level, level, strict: false }));
  return rules[metric === "wind" ? "wind_mph" : metric === "rain" ? "rain_in_hr" : "snow_in_hr"];
}

/** Use the API's exact inclusive/strict boundaries. Missing cells stay grey.
 * Rounding a blended category can invent an intermediate hazard that never occurred. */
export function heatColor(metric: HeatMetric, frame: number, rules: Rules): ExpressionSpecification {
  const value: ExpressionSpecification = ["get", metric + frame];
  const tests = bandsFor(metric, rules).slice().reverse().flatMap(band => [
    [band.strict ? ">" : ">=", ["to-number", value], band.threshold], RISK_COLOR[band.level],
  ]);
  return ["case", ["==", ["to-number", value], -1], "#687281", ...tests, RISK_COLOR[1]] as ExpressionSpecification;
}

export function heatOpacity(metric: HeatMetric, frame: number, rules: Rules): ExpressionSpecification {
  const value: ExpressionSpecification = ["get", metric + frame];
  const low = bandsFor(metric, rules)[0].threshold;
  return ["case", ["==", ["to-number", value], -1], 0.52,
    ["interpolate", ["linear"], ["to-number", value], 0, 0, low, 0.55, low * 2, 0.78],
  ] as ExpressionSpecification;
}

export function describeDrivers(drivers: string[]): string {
  if (!drivers.length) return "No hazardous conditions";
  const names: Record<string, string> = { wind: "wind", rain: "rain", snow: "snow", "wind+load": "wind with this load" };
  const parts = drivers.map((d) => names[d] ?? d);
  const text = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0];
  return `Driven by ${text}`;
}
