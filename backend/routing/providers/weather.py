"""
Open-Meteo hourly forecasts for many points at once.

* Many coordinates per request (comma-separated), chunked and fetched in parallel.
* Only the needed hours are requested (`start_hour`/`end_hour`), not whole days.
* Units are read from each response's `hourly_units` and converted to mph and
  inches, so a provider-side unit change can't silently skew risk. (With
  `precipitation_unit=inch` Open-Meteo already returns snowfall in inches;
  converting it from cm a second time would under-report snow by 2.54x.)
* Rain rate = `rain` + `showers` (large-scale + convective), both in the hour.
"""
from __future__ import annotations

import hashlib
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from django.core.cache import cache

from ..domain.forecast import HOUR, HourlySeries
from ..domain.geo import haversine_mi
from .http import UpstreamError, request_json

HOURLY_VARS = "wind_speed_10m,wind_gusts_10m,rain,showers,snowfall"
CHUNK = 100

_SPEED_TO_MPH = {"mp/h": 1.0, "mph": 1.0, "km/h": 1 / 1.609344, "m/s": 2.2369363, "kn": 1.1507794}
_DEPTH_TO_IN = {"inch": 1.0, "in": 1.0, "mm": 1 / 25.4, "cm": 1 / 2.54}


def _convert(values: list | None, unit: str | None, table: dict[str, float], field: str) -> list[float | None]:
    if values is None:
        return []
    if unit not in table:
        raise UpstreamError("Weather (Open-Meteo)", f"unexpected unit '{unit}' for {field}")
    f = table[unit]
    return [None if v is None else float(v) * f for v in values]


def parse_record(rec: dict) -> HourlySeries:
    hourly = rec.get("hourly") or {}
    units = rec.get("hourly_units") or {}
    times = hourly.get("time") or []
    if not times:
        raise UpstreamError("Weather (Open-Meteo)", "response had no hourly data")
    try:
        hours = [datetime.fromisoformat(t).replace(tzinfo=timezone.utc) for t in times]
    except (TypeError, ValueError) as exc:
        raise UpstreamError("Weather (Open-Meteo)", "invalid forecast timestamp") from exc
    start = hours[0]
    if any(t != start + i * HOUR for i, t in enumerate(hours)):
        raise UpstreamError("Weather (Open-Meteo)", "nonconsecutive forecast hours")
    for key in ("wind_speed_10m", "rain", "snowfall", "showers"):
        if len(hourly.get(key) or []) != len(times):
            raise UpstreamError("Weather (Open-Meteo)", f"incomplete {key} series")

    rain = _convert(hourly.get("rain"), units.get("rain"), _DEPTH_TO_IN, "rain")
    showers = _convert(hourly.get("showers"), units.get("showers", units.get("rain")), _DEPTH_TO_IN, "showers")
    if showers:
        rain = [None if r is None or s is None else r + s for r, s in zip(rain, showers)]
    return HourlySeries(
        start=start,
        wind_mph=_convert(hourly.get("wind_speed_10m"), units.get("wind_speed_10m"), _SPEED_TO_MPH, "wind"),
        gust_mph=_convert(hourly.get("wind_gusts_10m"), units.get("wind_gusts_10m", "mp/h"), _SPEED_TO_MPH, "gusts"),
        rain_in=rain,
        snow_in=_convert(hourly.get("snowfall"), units.get("snowfall"), _DEPTH_TO_IN, "snowfall"),
    )


def _hour_str(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:00")


def query_params(chunk, s_str, e_str):
    return {
        "latitude": ",".join(f"{a:.2f}" for a, _ in chunk),
        "longitude": ",".join(f"{b:.2f}" for _, b in chunk),
        "hourly": HOURLY_VARS,
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timezone": "GMT",
        "start_hour": s_str,
        "end_hour": e_str,
    }


def browser_forecast(points, start, end, records):
    """Plan public browser requests or validate results. Never write supplied data to shared caches."""
    keys = [(round(lat, 2), round(lon, 2)) for lat, lon in points]
    unique = list(dict.fromkeys(keys))
    if records is None:
        return {
            "forecast_queries": [
                query_params(unique[i:i + CHUNK], _hour_str(start), _hour_str(end))
                for i in range(0, len(unique), CHUNK)
            ]
        }
    if len(records) != len(unique):
        raise ValueError("Unexpected location count")
    rows = {}
    for (lat, lon), rec in zip(unique, records, strict=True):
        # Open-Meteo returns the model grid centre, which can differ from the requested point.
        if not haversine_mi(lat, lon, float(rec["latitude"]), float(rec["longitude"])) <= 25:
            raise ValueError("Location mismatch")
        if rec.get("utc_offset_seconds") != 0 or len(rec["hourly"]["time"]) != (end - start) // HOUR + 1:
            raise ValueError("Forecast window mismatch")
        row = parse_record(rec)
        if row.start != start or row.end != end:
            raise ValueError("Forecast start mismatch")
        rows[lat, lon] = row
    return [rows[point] for point in keys]


def fetch_series(
    points: Sequence[tuple[float, float]],
    start: datetime,
    end: datetime,
    *,
    base_url: str,
    api_key: str = "",
    ttl_s: int = 1200,
    workers: int = 3,
) -> list[HourlySeries]:
    """One HourlySeries per input (lat, lon), covering [start, end] on the hour (UTC)."""
    if not points:
        return []
    # Snap to ~0.7 mi so near-duplicate checkpoints across routes share one fetch.
    keys = [(round(lat, 2), round(lon, 2)) for lat, lon in points]
    unique = list(dict.fromkeys(keys))
    s_str, e_str = _hour_str(start), _hour_str(end)

    # Cache by location so switching checkpoint intervals reuses the whole corridor.
    prefix = hashlib.sha256(f"{base_url}|{s_str}|{e_str}".encode()).hexdigest()
    ids = {point: f"wx:v4:{prefix}:{point[0]}:{point[1]}" for point in unique}
    cached = cache.get_many(list(ids.values()))
    missing = [point for point in unique if ids[point] not in cached]
    chunks = [missing[i : i + CHUNK] for i in range(0, len(missing), CHUNK)]

    def fetch_chunk(chunk: list[tuple[float, float]]) -> dict[str, HourlySeries]:
        params = query_params(chunk, s_str, e_str)
        if api_key:
            params["apikey"] = api_key
        data = request_json("Weather (Open-Meteo)", "GET", base_url, params=params)
        records = data if isinstance(data, list) else [data]
        if len(records) != len(chunk):
            raise UpstreamError("Weather (Open-Meteo)", "returned a different number of locations than requested")
        series = {ids[point]: parse_record(rec) for point, rec in zip(chunk, records, strict=True)}
        cache.set_many(series, ttl_s)
        return series

    if chunks:
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(chunks)))) as pool:
            for fetched in pool.map(fetch_chunk, chunks):
                cached.update(fetched)
    return [cached[ids[point]] for point in keys]
