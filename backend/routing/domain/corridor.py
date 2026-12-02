"""
Regular weather grid covering the corridor around all candidate routes.

The heatmap needs forecasts on a *regular* grid so that every rendered cell
represents the same area. We:

1. choose a cell size so the corridor fits in `max_cells` cells,
2. walk every route in steps of half a cell,
3. mark every grid cell whose centre lies within `buffer_mi` of the route,
4. return the deduplicated cell centres.

Cost is O(total route miles / step * cells per step), bounded by `max_cells`.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from .geo import MILES_PER_DEG_LAT, haversine_mi


@dataclass
class CorridorGrid:
    points: list[tuple[float, float]]  # (lat, lon) cell centres
    cell_lat_deg: float
    cell_lon_deg: float
    cell_mi: float


def build_corridor_grid(
    routes: Sequence[Sequence[tuple[float, float]]],
    route_lengths_mi: Sequence[float],
    buffer_mi: float = 30.0,
    max_cells: int = 260,
    min_cell_mi: float = 8.0,
) -> CorridorGrid:
    """`routes` are lists of (lat, lon) points (densely sampled is fine)."""
    pts = [p for r in routes for p in r]
    if not pts:
        return CorridorGrid([], 0.0, 0.0, 0.0)

    mean_lat = sum(p[0] for p in pts) / len(pts)
    coslat = max(0.2, math.cos(math.radians(mean_lat)))

    # Corridor area estimate: the longest route * full corridor width, plus some slack for
    # alternatives that diverge from it. Cell size follows from area / cell budget.
    longest = max(route_lengths_mi) if route_lengths_mi else 0.0
    area = max(1.0, longest * 2 * buffer_mi * 1.6)
    cell_mi = max(min_cell_mi, math.sqrt(area / max_cells))

    for _ in range(8):
        grid = _mark_cells(routes, cell_mi, buffer_mi, coslat)
        if len(grid) <= max_cells:
            break
        cell_mi *= math.sqrt(len(grid) / max_cells) * 1.05

    cell_lat = cell_mi / MILES_PER_DEG_LAT
    cell_lon = cell_mi / (MILES_PER_DEG_LAT * coslat)
    centres = sorted(
        (round((iy + 0.5) * cell_lat, 4), round((ix + 0.5) * cell_lon, 4)) for iy, ix in grid
    )
    return CorridorGrid(centres, cell_lat, cell_lon, cell_mi)


def _mark_cells(routes, cell_mi: float, buffer_mi: float, coslat: float) -> set[tuple[int, int]]:
    cell_lat = cell_mi / MILES_PER_DEG_LAT
    cell_lon = cell_mi / (MILES_PER_DEG_LAT * coslat)
    reach = int(math.ceil(buffer_mi / cell_mi)) + 1
    step = cell_mi / 2
    marked: set[tuple[int, int]] = set()
    for route in routes:
        for lat, lon in _resample(route, step):
            cy = int(math.floor(lat / cell_lat))
            cx = int(math.floor(lon / cell_lon))
            for dy in range(-reach, reach + 1):
                for dx in range(-reach, reach + 1):
                    key = (cy + dy, cx + dx)
                    if key in marked:
                        continue
                    clat = (key[0] + 0.5) * cell_lat
                    clon = (key[1] + 0.5) * cell_lon
                    if haversine_mi(lat, lon, clat, clon) <= buffer_mi:
                        marked.add(key)
    return marked


def _resample(route: Sequence[tuple[float, float]], step_mi: float) -> list[tuple[float, float]]:
    """Points along the polyline no more than `step_mi` apart."""
    if not route:
        return []
    out = [route[0]]
    for (la1, lo1), (la2, lo2) in zip(route, route[1:]):
        d = haversine_mi(la1, lo1, la2, lo2)
        n = int(d // step_mi)
        for k in range(1, n + 1):
            f = k * step_mi / d
            out.append((la1 + (la2 - la1) * f, lo1 + (lo2 - lo1) * f))
        out.append((la2, lo2))
    return out
