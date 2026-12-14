"""
Route risk aggregation and recommendation.

Ranking is lexicographic, in the order the brief lists its preferences, with
No Travel placed first because it is strictly worse than Severe:

    1. fewest No Travel miles
    2. fewest Severe miles
    3. fewest High miles
    4. lowest mile-weighted average risk
    5. shortest total trip time (driving + mandatory rest)

Keep sub-mile exposure and compare risk before rounding for the display.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .risk import RiskLevel

LEVEL_KEYS = {
    RiskLevel.NO_TRAVEL: "no_travel_miles",
    RiskLevel.SEVERE: "severe_miles",
    RiskLevel.HIGH: "high_miles",
    RiskLevel.MODERATE: "moderate_miles",
    RiskLevel.LOW: "low_miles",
}


def summarize(checkpoints: Sequence[dict[str, Any]], distance_mi: float) -> dict[str, Any]:
    miles = {k: 0.0 for k in LEVEL_KEYS.values()}
    weighted = 0.0
    covered = 0.0
    worst_idx = 0
    worst = RiskLevel.LOW
    for cp in checkpoints:
        lvl = RiskLevel(int(cp["risk"]["level"]))
        seg = max(0.0, float(cp["segment_miles"]))
        miles[LEVEL_KEYS[lvl]] += seg
        weighted += int(lvl) * seg
        covered += seg
        if lvl > worst:
            worst, worst_idx = lvl, cp["index"]
    avg = weighted / covered if covered > 0 else (
        sum(int(c["risk"]["level"]) for c in checkpoints) / len(checkpoints) if checkpoints else 1.0
    )
    return {
        **{k: round(v, 6) for k, v in miles.items()},
        "avg_risk": round(avg, 12),
        "max_risk": int(worst),
        "max_risk_label": worst.label,
        "worst_checkpoint_index": worst_idx,
        "distance_miles": round(distance_mi, 1),
        "checkpoint_count": len(checkpoints),
    }


def rank_key(route: dict[str, Any]) -> tuple:
    s = route["summary"]
    return (s["no_travel_miles"], s["severe_miles"], s["high_miles"], s["avg_risk"], route["trip_seconds"])


def exposure(n: float) -> str:
    return f"{n:.3f}".rstrip("0").rstrip(".") if n >= 0.001 else "<0.001"


def fmt_duration(seconds: float) -> str:
    seconds = int(abs(seconds))
    if seconds < 60:
        return f"{seconds}s"
    h, m = divmod(round(seconds / 60), 60)
    if h and m:
        return f"{h}h {m}m"
    return f"{h}h" if h else f"{m}m"


def _compare(winner: dict, other: dict) -> str:
    """One clause explaining why `winner` beats `other`, naming the deciding criterion."""
    a, b = rank_key(winner), rank_key(other)
    sw, so = winner["summary"], other["summary"]
    name = other["label"]
    dt = other["trip_seconds"] - winner["trip_seconds"]
    time_note = ""
    if dt < 0:
        time_note = f", at the cost of {fmt_duration(-dt)} more travel time"
    elif dt > 0:
        time_note = f", and is {fmt_duration(dt)} faster"

    for i, (key, label) in enumerate((
        ("no_travel_miles", "No Travel"), ("severe_miles", "Severe"), ("high_miles", "High-risk")
    )):
        if a[i] != b[i]:
            return f"has {exposure(so[key] - sw[key])} fewer {label} miles than {name}{time_note}"
    if a[3] != b[3]:
        values = f"{a[3]:.3f} vs {b[3]:.3f}"
        detail = f" ({values})" if round(a[3], 3) != round(b[3], 3) else ""
        return f"has lower average risk than {name}{detail}{time_note}"
    if dt > 0:
        return f"matches {name}'s risk profile and is {fmt_duration(dt)} faster"
    return f"is equivalent to {name}"


def rank_routes(routes: Sequence[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Sort routes best-first, mark ranks, and build the recommendation explanation."""
    ordered = sorted(routes, key=rank_key)
    for i, r in enumerate(ordered):
        r["rank"] = i + 1
        r["recommended"] = i == 0 and r["summary"]["no_travel_miles"] == 0
    best = ordered[0]
    s = best["summary"]

    if s["no_travel_miles"] > 0:
        status = "no_travel"
        headline = (
            "Every evaluated route crosses No Travel conditions at this departure time. "
            "Consider delaying departure and checking the forecast again."
        )
    elif s["severe_miles"] > 0:
        status = "caution"
        headline = f"{best['label']} is the safest option, but it still includes {exposure(s['severe_miles'])} Severe miles."
    elif s["high_miles"] > 0:
        status = "caution"
        headline = f"{best['label']} is the safest option with {exposure(s['high_miles'])} High-risk miles."
    else:
        status = "clear"
        headline = f"{best['label']} is recommended: no High, Severe, or No Travel conditions forecast."

    reasons = [f"{best['label']} {_compare(best, o)}." for o in ordered[1:]]
    reasons = [r[0].upper() + r[1:] for r in reasons]
    return ordered, {
        "route_id": best["id"] if best["recommended"] else None,
        "status": status,
        "headline": headline,
        "reasons": reasons,
        "criteria": [
            "Fewest No Travel miles",
            "Fewest Severe miles",
            "Fewest High miles",
            "Lowest average risk",
            "Shortest travel time",
        ],
    }
