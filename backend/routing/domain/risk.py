"""
Weather risk classification and truck load-weight rules.

This module is the single source of truth for the assessment's risk table.
Everything here is pure (no I/O) and exhaustively unit-tested.

Risk table (from the assessment brief)
--------------------------------------
| Condition | Low        | Moderate  | High      | Severe    | No Travel  |
|-----------|------------|-----------|-----------|-----------|------------|
| Wind      | < 25 mph   | 25-34     | 35-44     | 45-54     | >= 55 mph  |
| Rain      | < 0.10 in/h| 0.10-0.25 | 0.25-0.50 | 0.50-1.00 | > 1.00     |
| Snow      | < 0.5 in/h | 0.5-1.0   | 1.0-2.0   | 2.0-3.0   | > 3.0      |

Boundary interpretation
-----------------------
The brief's ranges share their end points (e.g. rain "0.10-0.25" and
"0.25-0.50"). We resolve every shared boundary the same way the brief resolves
the ones it states explicitly ("< 25 mph" is Low, so 25 is Moderate; ">= 55" is
No Travel): **a value equal to a tier's lower bound belongs to that tier**
(i.e. the more cautious tier). The only exceptions are the two upper bounds the
brief writes with a strict ">" (rain > 1.00, snow > 3.0), so rain of exactly
1.00 in/h is Severe and snow of exactly 3.0 in/h is Severe.

Wind values are continuous (the forecast gives 34.6 mph, not 34 or 35), so
"25-34" is treated as the half-open interval [25, 35).

Load rules
----------
* wind >= 55 mph                        -> No Travel for any load
* 45 <= wind < 55 mph and load > 30,000 -> No Travel
* 35 <= wind < 45 mph and load > 40,000 -> Severe

Load rules can only *raise* a checkpoint's risk, never lower it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import IntEnum


class RiskLevel(IntEnum):
    """Ordered tiers so max() and mile-weighted averages are well defined."""

    LOW = 1
    MODERATE = 2
    HIGH = 3
    SEVERE = 4
    NO_TRAVEL = 5

    @property
    def label(self) -> str:
        return _LABELS[self]


_LABELS = {
    RiskLevel.LOW: "Low",
    RiskLevel.MODERATE: "Moderate",
    RiskLevel.HIGH: "High",
    RiskLevel.SEVERE: "Severe",
    RiskLevel.NO_TRAVEL: "No Travel",
}


@dataclass(frozen=True)
class Band:
    """A tier boundary: values >= `threshold` (or > when `strict`) reach `level`."""

    threshold: float
    level: RiskLevel
    strict: bool = False

    def matches(self, value: float) -> bool:
        return value > self.threshold if self.strict else value >= self.threshold


# Bands are listed from most to least severe; the first match wins.
WIND_BANDS_MPH: tuple[Band, ...] = (
    Band(55.0, RiskLevel.NO_TRAVEL),
    Band(45.0, RiskLevel.SEVERE),
    Band(35.0, RiskLevel.HIGH),
    Band(25.0, RiskLevel.MODERATE),
)
RAIN_BANDS_IN_HR: tuple[Band, ...] = (
    Band(1.00, RiskLevel.NO_TRAVEL, strict=True),
    Band(0.50, RiskLevel.SEVERE),
    Band(0.25, RiskLevel.HIGH),
    Band(0.10, RiskLevel.MODERATE),
)
SNOW_BANDS_IN_HR: tuple[Band, ...] = (
    Band(3.0, RiskLevel.NO_TRAVEL, strict=True),
    Band(2.0, RiskLevel.SEVERE),
    Band(1.0, RiskLevel.HIGH),
    Band(0.5, RiskLevel.MODERATE),
)

# Load rules, evaluated in order. (min_wind, max_wind_exclusive, min_load_exclusive, level)
LOAD_RULES: tuple[tuple[float, float, float, RiskLevel], ...] = (
    (45.0, 55.0, 30_000.0, RiskLevel.NO_TRAVEL),
    (35.0, 45.0, 40_000.0, RiskLevel.SEVERE),
)


def _classify(value: float | None, bands: tuple[Band, ...]) -> RiskLevel:
    if value is None or not math.isfinite(value):
        raise ValueError("A finite weather observation is required.")
    v = max(0.0, float(value))
    for band in bands:
        if band.matches(v):
            return band.level
    return RiskLevel.LOW


def classify_wind(wind_mph: float | None) -> RiskLevel:
    return _classify(wind_mph, WIND_BANDS_MPH)


def classify_rain(rain_in_hr: float | None) -> RiskLevel:
    return _classify(rain_in_hr, RAIN_BANDS_IN_HR)


def classify_snow(snow_in_hr: float | None) -> RiskLevel:
    return _classify(snow_in_hr, SNOW_BANDS_IN_HR)


def load_rule_level(wind_mph: float | None, load_weight_lb: float) -> tuple[RiskLevel | None, str | None]:
    """Return the level a load rule forces (if any) and a human-readable reason."""
    w = 0.0 if wind_mph is None else max(0.0, float(wind_mph))
    load = max(0.0, float(load_weight_lb))
    for lo, hi, min_load, level in LOAD_RULES:
        if lo <= w < hi and load > min_load:
            return level, (
                f"Wind {w:g} mph with a {load:,.0f} lb load "
                f"(> {min_load:,.0f} lb) is {level.label}"
            )
    return None, None


@dataclass(frozen=True)
class Assessment:
    level: RiskLevel
    wind: RiskLevel
    rain: RiskLevel
    snow: RiskLevel
    load_override: bool
    load_reason: str | None
    drivers: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict:
        return {
            "level": int(self.level),
            "label": self.level.label,
            "factors": {
                "wind": int(self.wind),
                "rain": int(self.rain),
                "snow": int(self.snow),
            },
            "drivers": list(self.drivers),
            "load_override": self.load_override,
            "load_reason": self.load_reason,
        }


def assess(
    wind_mph: float | None,
    rain_in_hr: float | None,
    snow_in_hr: float | None,
    load_weight_lb: float,
) -> Assessment:
    """
    Classify one point in space/time.

    The weather tier is the worst of the three conditions; a load rule may then
    raise it. `drivers` lists which factors produced the final tier, so the UI
    can say *why* a checkpoint is risky.
    """
    wind = classify_wind(wind_mph)
    rain = classify_rain(rain_in_hr)
    snow = classify_snow(snow_in_hr)
    weather_level = max(wind, rain, snow)

    forced, reason = load_rule_level(wind_mph, load_weight_lb)
    override = forced is not None and forced > weather_level
    level = forced if override else weather_level

    if override:
        drivers: tuple[str, ...] = ("wind+load",)
    elif level == RiskLevel.LOW:
        drivers = ()
    else:
        drivers = tuple(
            name for name, lvl in (("wind", wind), ("rain", rain), ("snow", snow)) if lvl == level
        )
    return Assessment(
        level=level,
        wind=wind,
        rain=rain,
        snow=snow,
        load_override=override,
        load_reason=reason if override else None,
        drivers=drivers,
    )


def rules_payload() -> dict:
    """Thresholds serialised for the frontend (legend + heatmap colour ramps)."""

    def bands(b: tuple[Band, ...]) -> list[dict]:
        return [
            {"threshold": x.threshold, "level": int(x.level), "strict": x.strict}
            for x in sorted(b, key=lambda x: x.threshold)
        ]

    return {
        "levels": [{"level": int(lv), "label": lv.label} for lv in RiskLevel],
        "wind_mph": bands(WIND_BANDS_MPH),
        "rain_in_hr": bands(RAIN_BANDS_IN_HR),
        "snow_in_hr": bands(SNOW_BANDS_IN_HR),
        "load_rules": [
            {"wind_min_mph": lo, "wind_max_mph": hi, "load_over_lb": ml, "level": int(lv)}
            for lo, hi, ml, lv in LOAD_RULES
        ],
    }
