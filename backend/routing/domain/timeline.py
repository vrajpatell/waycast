"""
Turns a provider route into a truck timeline and samples ETA-aligned checkpoints.

Why per-vertex time instead of `distance / average speed`?
A 500-mile route might spend 40 minutes crawling through a city and then run at
65 mph across open interstate. Linear interpolation by distance would put the
truck at the wrong place at the wrong hour, and therefore look up the wrong
forecast hour. We keep cumulative drive time at every vertex (from the routing
provider's per-segment durations), cap segment speeds at a truck limit, and
then convert drive time to wall-clock time with the Hours-of-Service model.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import hos
from .geo import (
    METERS_PER_MILE,
    cumulative_miles,
    interpolate_along,
    simplify_indices,
    value_to_mile,
)


@dataclass
class ProviderRoute:
    """Normalised output of any routing provider."""

    coords: list[list[float]]  # [[lon, lat], ...]
    distance_m: float
    duration_s: float
    seg_durations_s: list[float] | None = None  # len == len(coords) - 1 when available
    provider: str = "unknown"
    via_detour: bool = False


@dataclass
class TruckTimeline:
    coords: list[list[float]]
    cum_miles: list[float]
    cum_drive_s: list[float]
    distance_mi: float
    drive_s: float
    provider: str
    car_duration_s: float
    via_detour: bool = False


def build_timeline(
    route: ProviderRoute,
    speed_cap_mph: float = 65.0,
    simplify_tolerance_deg: float = 0.0004,
) -> TruckTimeline:
    coords = [[float(c[0]), float(c[1])] for c in route.coords]
    if len(coords) < 2:
        raise ValueError("Route geometry needs at least two points.")

    cum_raw = cumulative_miles(coords)
    seg_len = [cum_raw[i + 1] - cum_raw[i] for i in range(len(coords) - 1)]
    total_raw = cum_raw[-1]

    # Scale geometric length to the provider's road distance (they differ by a fraction of a percent).
    provider_mi = route.distance_m / METERS_PER_MILE if route.distance_m > 0 else total_raw
    scale = provider_mi / total_raw if total_raw > 0 else 1.0

    segs = route.seg_durations_s
    if not segs or len(segs) != len(seg_len) or sum(segs) <= 0:
        # Provider gave no per-segment timing: spread total duration by distance.
        segs = [route.duration_s * (seg / total_raw) if total_raw > 0 else 0.0 for seg in seg_len]

    cap_mi_per_s = speed_cap_mph / 3600.0 if speed_cap_mph > 0 else float("inf")
    cum_t = [0.0]
    for seg, t in zip(seg_len, segs):
        miles = seg * scale
        t = max(float(t), 0.0)
        if cap_mi_per_s != float("inf") and miles > 0:
            t = max(t, miles / cap_mi_per_s)  # trucks can't exceed the cap
        cum_t.append(cum_t[-1] + t)

    cum_mi = [c * scale for c in cum_raw]

    keep = simplify_indices(coords, simplify_tolerance_deg, cum_mi, cum_t, value_tolerance=30.0)
    return TruckTimeline(
        coords=[[round(coords[i][0], 5), round(coords[i][1], 5)] for i in keep],
        cum_miles=[cum_mi[i] for i in keep],
        cum_drive_s=[cum_t[i] for i in keep],
        distance_mi=cum_mi[-1],
        drive_s=cum_t[-1],
        provider=route.provider,
        car_duration_s=route.duration_s,
        via_detour=route.via_detour,
    )


def to_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def iso(dt: datetime) -> str:
    return to_utc(dt).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def checkpoint_miles(total_mi: float, interval_mi: float) -> list[float]:
    """
    0, k, 2k, ... plus the destination. If the last interval mark falls within
    1 mile of the destination it is moved onto the destination instead of
    producing two near-duplicate checkpoints.
    """
    marks = [0.0]
    m = interval_mi
    while m < total_mi - 1e-9:
        marks.append(m)
        m += interval_mi
    if len(marks) > 1 and total_mi - marks[-1] < 1.0:
        marks[-1] = total_mi
    elif total_mi > 0:
        marks.append(total_mi)
    return marks


def sample_checkpoints(
    tl: TruckTimeline,
    departure: datetime,
    interval_mi: float,
    hos_enabled: bool = True,
) -> list[dict]:
    """
    Checkpoints every `interval_mi` miles with exact ETAs.

    `segment_miles` is the stretch of road each checkpoint represents: from the
    midpoint with its previous neighbour to the midpoint with its next one. The
    sum over a route therefore equals the route length exactly, which makes
    "Severe miles" and the mile-weighted average risk well defined.
    """
    dep = to_utc(departure)
    marks = checkpoint_miles(tl.distance_mi, float(interval_mi))
    out: list[dict] = []
    for idx, mile in enumerate(marks):
        lon, lat, drive_s = interpolate_along(tl.coords, tl.cum_miles, tl.cum_drive_s, mile)
        elapsed = hos.wall_clock_seconds(drive_s, hos_enabled)
        out.append(
            {
                "index": idx,
                "mile": round(mile, 1),
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "drive_seconds": int(round(drive_s)),
                "elapsed_seconds": int(round(elapsed)),
                "eta_iso": iso(dep + timedelta(seconds=elapsed)),
            }
        )
    n = len(marks)
    for i in range(n):
        lo = 0.0 if i == 0 else (marks[i - 1] + marks[i]) / 2
        hi = tl.distance_mi if i == n - 1 else (marks[i] + marks[i + 1]) / 2
        out[i]["segment_miles"] = round(max(0.0, hi - lo), 3)
    return out


def locate_rest_stops(tl: TruckTimeline, departure: datetime, hos_enabled: bool) -> list[dict]:
    dep = to_utc(departure)
    stops = []
    for s in hos.rest_stops(tl.drive_s, hos_enabled):
        mile = value_to_mile(tl.cum_miles, tl.cum_drive_s, s.drive_seconds)
        lon, lat, _ = interpolate_along(tl.coords, tl.cum_miles, tl.cum_drive_s, mile)
        start = dep + timedelta(seconds=s.start_offset_seconds)
        stops.append(
            {
                "kind": s.kind,
                "mile": round(mile, 1),
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "start_iso": iso(start),
                "end_iso": iso(start + timedelta(seconds=s.duration_seconds)),
                "duration_seconds": int(s.duration_seconds),
            }
        )
    return stops


def downsample(coords: Sequence[Sequence[float]], cum: Sequence[float], step_mi: float) -> list[tuple[float, float]]:
    """(lat, lon) points roughly every `step_mi` miles, always including both ends."""
    pts: list[tuple[float, float]] = []
    target = 0.0
    for c, m in zip(coords, cum):
        if m >= target:
            pts.append((c[1], c[0]))
            target = m + step_mi
    if pts and (pts[-1][0], pts[-1][1]) != (coords[-1][1], coords[-1][0]):
        pts.append((coords[-1][1], coords[-1][0]))
    return pts
