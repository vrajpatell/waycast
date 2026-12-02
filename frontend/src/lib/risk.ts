import type { ExpressionSpecification } from "maplibre-gl";
import type { HeatMetric, RiskLevel } from "../types";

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

/**
 * Colour stops per metric. Every stop sits on a threshold from the brief's risk
 * table, so a cell's colour on the Wind layer means the same tier as on the Risk layer.
 */
const STOPS: Record<Exclude<HeatMetric, "risk">, [number, string, number][]> = {
  // value, colour, opacity
  wind: [
    [0, RISK_COLOR[1], 0.04],
    [15, RISK_COLOR[1], 0.22],
    [25, RISK_COLOR[2], 0.55],
    [35, RISK_COLOR[3], 0.62],
    [45, RISK_COLOR[4], 0.68],
    [55, RISK_COLOR[5], 0.75],
  ],
  rain: [
    [0, RISK_COLOR[1], 0],
    [0.01, RISK_COLOR[1], 0.25],
    [0.1, RISK_COLOR[2], 0.55],
    [0.25, RISK_COLOR[3], 0.62],
    [0.5, RISK_COLOR[4], 0.68],
    [1.0, RISK_COLOR[5], 0.75],
  ],
  snow: [
    [0, RISK_COLOR[1], 0],
    [0.05, RISK_COLOR[1], 0.25],
    [0.5, RISK_COLOR[2], 0.55],
    [1.0, RISK_COLOR[3], 0.62],
    [2.0, RISK_COLOR[4], 0.68],
    [3.0, RISK_COLOR[5], 0.75],
  ],
};

export const LEGEND_STOPS = STOPS;

/** Value at fractional hour `t`, linearly blended between the two neighbouring hourly frames. */
export function blendedValue(metric: HeatMetric, t: number, maxFrame: number): ExpressionSpecification {
  const h0 = Math.max(0, Math.min(maxFrame, Math.floor(t)));
  const h1 = Math.min(maxFrame, h0 + 1);
  const f = Math.max(0, Math.min(1, t - h0));
  if (f < 0.001 || h0 === h1) return ["to-number", ["get", `${metric}${h0}`]];
  return [
    "+",
    ["*", ["to-number", ["get", `${metric}${h0}`]], 1 - f],
    ["*", ["to-number", ["get", `${metric}${h1}`]], f],
  ];
}

export function heatColor(metric: HeatMetric, t: number, maxFrame: number): ExpressionSpecification {
  const v = blendedValue(metric, t, maxFrame);
  if (metric === "risk") {
    return ["step", v, RISK_COLOR[1], 1.5, RISK_COLOR[2], 2.5, RISK_COLOR[3], 3.5, RISK_COLOR[4], 4.5, RISK_COLOR[5]];
  }
  const stops = STOPS[metric].flatMap(([x, c]) => [x, c]);
  return ["interpolate", ["linear"], v, ...stops] as unknown as ExpressionSpecification;
}

export function heatOpacity(metric: HeatMetric, t: number, maxFrame: number): ExpressionSpecification {
  const v = blendedValue(metric, t, maxFrame);
  if (metric === "risk") {
    return ["step", v, 0.1, 1.5, 0.55, 2.5, 0.62, 3.5, 0.7, 4.5, 0.78];
  }
  const stops = STOPS[metric].flatMap(([x, , o]) => [x, o]);
  return ["interpolate", ["linear"], v, ...stops] as unknown as ExpressionSpecification;
}

export function describeDrivers(drivers: string[]): string {
  if (!drivers.length) return "No hazardous conditions";
  const names: Record<string, string> = { wind: "wind", rain: "rain", snow: "snow", "wind+load": "wind with this load" };
  const parts = drivers.map((d) => names[d] ?? d);
  const text = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0];
  return `Driven by ${text}`;
}
