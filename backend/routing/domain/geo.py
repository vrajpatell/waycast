"""
Geometry helpers. Coordinates follow GeoJSON order: [lon, lat].
"""
from __future__ import annotations

import bisect
import math
from collections.abc import Sequence

EARTH_RADIUS_MI = 3958.7613
METERS_PER_MILE = 1609.344
MILES_PER_DEG_LAT = 69.0

Coord = Sequence[float]  # [lon, lat]


def haversine_mi(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_MI * math.asin(min(1.0, math.sqrt(a)))


def cumulative_miles(coords: Sequence[Coord]) -> list[float]:
    """Running distance (miles) at each vertex; first entry is 0."""
    out = [0.0]
    for i in range(1, len(coords)):
        (lo1, la1), (lo2, la2) = coords[i - 1][:2], coords[i][:2]
        out.append(out[-1] + haversine_mi(la1, lo1, la2, lo2))
    return out


def interpolate_along(
    coords: Sequence[Coord], cum: Sequence[float], values: Sequence[float], at_mile: float
) -> tuple[float, float, float]:
    """
    Position (lon, lat) and interpolated `values` at distance `at_mile` along the line.
    `cum` must be non-decreasing. O(log n) via bisection.
    """
    if at_mile <= cum[0]:
        return coords[0][0], coords[0][1], values[0]
    if at_mile >= cum[-1]:
        return coords[-1][0], coords[-1][1], values[-1]
    j = bisect.bisect_right(cum, at_mile)  # cum[j-1] <= at_mile < cum[j]
    i = j - 1
    span = cum[j] - cum[i]
    f = 0.0 if span <= 0 else (at_mile - cum[i]) / span
    lon = coords[i][0] + (coords[j][0] - coords[i][0]) * f
    lat = coords[i][1] + (coords[j][1] - coords[i][1]) * f
    val = values[i] + (values[j] - values[i]) * f
    return lon, lat, val


def value_to_mile(cum: Sequence[float], values: Sequence[float], target: float) -> float:
    """Inverse of `interpolate_along` for a non-decreasing `values` series (e.g. time -> mile)."""
    if target <= values[0]:
        return cum[0]
    if target >= values[-1]:
        return cum[-1]
    j = bisect.bisect_right(values, target)
    i = j - 1
    span = values[j] - values[i]
    f = 0.0 if span <= 0 else (target - values[i]) / span
    return cum[i] + (cum[j] - cum[i]) * f


def simplify_indices(
    coords: Sequence[Coord],
    tolerance_deg: float,
    measure: Sequence[float] | None = None,
    values: Sequence[float] | None = None,
    value_tolerance: float = 0.0,
) -> list[int]:
    """
    Iterative Ramer-Douglas-Peucker. Returns the indices of vertices to keep so
    callers can carry per-vertex attributes (distance, time) through unchanged.

    If `measure` (e.g. cumulative miles) and `values` (e.g. cumulative seconds)
    are given, a vertex is also kept when dropping it would make the linearly
    interpolated value drift by more than `value_tolerance`. Without this, a
    straight road whose speed changes (city -> interstate) would lose its timing.
    """
    n = len(coords)
    if n <= 2:
        return list(range(n))
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    tol2 = tolerance_deg * tolerance_deg
    while stack:
        a, b = stack.pop()
        ax, ay = coords[a][0], coords[a][1]
        bx, by = coords[b][0], coords[b][1]
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        use_vals = measure is not None and values is not None and value_tolerance > 0
        if use_vals:
            ma, mb, va, vb = measure[a], measure[b], values[a], values[b]
            vt2 = value_tolerance * value_tolerance
        best_d, best_i = -1.0, -1
        for i in range(a + 1, b):
            px, py = coords[i][0], coords[i][1]
            if seg2 == 0:
                d = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
                d = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
            d /= tol2  # normalised: > 1 means "must keep"
            if use_vals:
                f = (measure[i] - ma) / (mb - ma) if mb > ma else 0.0
                dv = values[i] - (va + (vb - va) * f)
                d = max(d, dv * dv / vt2)
            if d > best_d:
                best_d, best_i = d, i
        if best_d > 1.0:
            keep[best_i] = True
            stack.append((a, best_i))
            stack.append((best_i, b))
    return [i for i, k in enumerate(keep) if k]


def offset_point(lat: float, lon: float, bearing_rad: float, miles: float) -> tuple[float, float]:
    """Move `miles` from (lat, lon) along a bearing (radians, 0 = north). Small-distance approximation."""
    dlat = miles * math.cos(bearing_rad) / MILES_PER_DEG_LAT
    coslat = max(0.2, math.cos(math.radians(lat)))
    dlon = miles * math.sin(bearing_rad) / (MILES_PER_DEG_LAT * coslat)
    return lat + dlat, lon + dlon


def bearing_rad(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Approximate planar bearing (radians, 0 = north, clockwise)."""
    coslat = math.cos(math.radians((lat1 + lat2) / 2))
    return math.atan2((lon2 - lon1) * coslat, lat2 - lat1)


class PointIndex:
    """Uniform-grid spatial hash for 'is anything within r miles?' queries."""

    def __init__(self, cell_mi: float, ref_lat: float):
        self.cell_lat = cell_mi / MILES_PER_DEG_LAT
        self.cell_lon = cell_mi / (MILES_PER_DEG_LAT * max(0.2, math.cos(math.radians(ref_lat))))
        self.cells: dict[tuple[int, int], list[tuple[float, float, float]]] = {}

    def _key(self, lat: float, lon: float) -> tuple[int, int]:
        return int(math.floor(lat / self.cell_lat)), int(math.floor(lon / self.cell_lon))

    def add(self, lat: float, lon: float, tag: float = 0.0) -> None:
        self.cells.setdefault(self._key(lat, lon), []).append((lat, lon, tag))

    def near(self, lat: float, lon: float, radius_mi: float):
        ky, kx = self._key(lat, lon)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for plat, plon, tag in self.cells.get((ky + dy, kx + dx), ()):
                    if haversine_mi(lat, lon, plat, plon) <= radius_mi:
                        yield plat, plon, tag
