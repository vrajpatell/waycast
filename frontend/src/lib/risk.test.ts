import { createExpression } from "@maplibre/maplibre-gl-style-spec";
import { describe, expect, it } from "vitest";
import type { HeatMetric, Rules } from "../types";
import { heatColor, heatOpacity, RISK_COLOR } from "./risk";

const rules: Rules = {
  rain_in_hr: [{ threshold: 0.5, level: 4, strict: false }, { threshold: 1, level: 5, strict: true }],
  snow_in_hr: [{ threshold: 2, level: 4, strict: false }, { threshold: 3, level: 5, strict: true }],
  wind_mph: [{ threshold: 55, level: 5, strict: false }],
};

describe("MapLibre weather expressions", () => {
  it.each([
    ["wind", 55, RISK_COLOR[5]],
    ["snow", 3, RISK_COLOR[4]],
    ["rain", 1, RISK_COLOR[4]],
    ["rain", 1.001, RISK_COLOR[5]],
    ["risk", 3, RISK_COLOR[3]],
    ["risk", -1, "#687281"],
  ] as const)("paints %s at %s", (metric: HeatMetric, value, expected) => {
    const feature = { type: "Point" as const, properties: { [metric + 48]: value } };
    const color = createExpression(heatColor(metric, 48, rules));
    const opacity = createExpression(heatOpacity(metric, 48, rules));
    if (color.result === "error" || opacity.result === "error") throw Error("Invalid map expression");
    expect(color.value.evaluate({ zoom: 5 }, feature)).toBe(expected);
    expect(opacity.value.evaluate({ zoom: 5 }, feature)).toBeGreaterThan(0);
  });
});
