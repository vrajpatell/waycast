"""
Hourly forecast series and time lookup.

Open-Meteo's hourly variables come in two kinds and must be read differently:

* `wind_speed_10m` is an *instantaneous* value at the timestamp -> we linearly
  interpolate between the two hours around the ETA.
* `rain`, `showers`, `snowfall` (and `wind_gusts_10m`, a maximum) describe the
  *preceding hour* -> the value stamped HH:00 covers (HH-1:00, HH:00]. A truck
  passing at 13:20 is inside the hour stamped 14:00, so we read that slot.

Because these accumulations are per one hour, the amount *is* the rate in
inches per hour, which is the unit the risk table uses.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

HOUR = timedelta(hours=1)


def floor_hour(dt: datetime) -> datetime:
    dt = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return dt.replace(minute=0, second=0, microsecond=0)


@dataclass
class HourlySeries:
    start: datetime  # UTC, on the hour; index 0
    wind_mph: list[float | None]
    gust_mph: list[float | None]
    rain_in: list[float | None]  # rain + showers over the preceding hour
    snow_in: list[float | None]  # snowfall over the preceding hour

    def __len__(self) -> int:
        return len(self.wind_mph)

    @property
    def end(self) -> datetime:
        return self.start + HOUR * (len(self) - 1)

    @staticmethod
    def _get(arr: list, i: int) -> float | None:
        if 0 <= i < len(arr):
            v = arr[i]
            return None if v is None else float(v)
        return None

    def at(self, t: datetime) -> dict | None:
        """Conditions a vehicle experiences at instant `t`, or None outside the series."""
        t = t.astimezone(timezone.utc)
        x = (t - self.start).total_seconds() / 3600.0
        i0 = math.floor(x)
        if i0 < 0 or i0 + 1 >= len(self):
            return None
        f = x - i0
        w0, w1 = self._get(self.wind_mph, i0), self._get(self.wind_mph, i0 + 1)
        if w0 is None or w1 is None:
            wind = w0 if w1 is None else w1
        else:
            wind = w0 + (w1 - w0) * f
        slot = i0 + 1  # the hour containing t
        return {
            "wind_mph": _r(wind, 1),
            "gust_mph": _r(self._get(self.gust_mph, slot), 1),
            "rain_in_hr": _r(self._get(self.rain_in, slot), 3),
            "snow_in_hr": _r(self._get(self.snow_in, slot), 3),
            "forecast_hour_iso": (self.start + HOUR * slot).isoformat().replace("+00:00", "Z"),
        }

    def frame(self, offset_h: int) -> tuple[float, float, float] | None:
        """(wind, rain, snow) for the hour beginning `offset_h` hours after `start`."""
        if offset_h < 0 or offset_h + 1 >= len(self):
            return None
        w = self._get(self.wind_mph, offset_h)
        r = self._get(self.rain_in, offset_h + 1)
        s = self._get(self.snow_in, offset_h + 1)
        return (w or 0.0, r or 0.0, s or 0.0)


def _r(v: float | None, nd: int) -> float:
    return 0.0 if v is None else round(max(0.0, v), nd)
