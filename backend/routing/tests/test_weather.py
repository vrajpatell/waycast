from datetime import timedelta

import pytest

from routing.domain.forecast import HourlySeries
from routing.providers.http import UpstreamError
from routing.providers.weather import parse_record

from .fakes import utc


def series():
    return HourlySeries(
        start=utc(2026, 12, 3, 12),
        wind_mph=[10.0, 30.0, 50.0, 20.0],
        gust_mph=[15.0, 40.0, 60.0, 25.0],
        rain_in=[0.0, 0.05, 0.40, 0.0],
        snow_in=[0.0, 0.0, 0.0, 1.2],
    )


class TestSeriesLookup:
    def test_wind_is_interpolated_and_accumulations_use_containing_hour(self):
        wx = series().at(utc(2026, 12, 3, 13, 15))
        assert wx["wind_mph"] == 35.0  # 30 -> 50, a quarter of the way
        assert wx["rain_in_hr"] == 0.40  # the 14:00 slot covers 13:00-14:00
        assert wx["gust_mph"] == 60.0
        assert wx["forecast_hour_iso"] == "2026-12-03T14:00:00Z"

    def test_exactly_on_the_hour_uses_the_following_hour_for_precip(self):
        wx = series().at(utc(2026, 12, 3, 12))
        assert wx["wind_mph"] == 10.0 and wx["rain_in_hr"] == 0.05

    def test_out_of_range_is_none(self):
        s = series()
        assert s.at(s.start - timedelta(minutes=1)) is None
        assert s.at(s.end) is None  # no slot after the last hour

    def test_frame(self):
        assert series().frame(2) == (50.0, 0.0, 1.2)
        assert series().frame(3) is None


def record(units, hourly):
    return {"hourly_units": units, "hourly": {"time": ["2026-12-03T12:00", "2026-12-03T13:00"], **hourly}}


class TestParse:
    def test_inch_units_are_not_converted_twice(self):
        rec = record(
            {"wind_speed_10m": "mp/h", "wind_gusts_10m": "mp/h", "rain": "inch", "showers": "inch", "snowfall": "inch"},
            {"wind_speed_10m": [10, 20], "wind_gusts_10m": [12, 25], "rain": [0.1, 0.2], "showers": [0.05, None], "snowfall": [1.0, 2.0]},
        )
        s = parse_record(rec)
        assert s.snow_in == [1.0, 2.0]
        assert s.rain_in[0] == pytest.approx(0.15)
        assert s.rain_in[1] is None
        assert s.start == utc(2026, 12, 3, 12)

    def test_metric_units_are_converted(self):
        rec = record(
            {"wind_speed_10m": "km/h", "rain": "mm", "showers": "mm", "snowfall": "cm"},
            {"wind_speed_10m": [100, 0], "rain": [25.4, 0], "showers": [0, 0], "snowfall": [2.54, 5.08]},
        )
        s = parse_record(rec)
        assert s.wind_mph[0] == pytest.approx(62.137, rel=1e-3)
        assert s.rain_in[0] == pytest.approx(1.0)
        assert s.snow_in == pytest.approx([1.0, 2.0])

    def test_unknown_unit_is_rejected(self):
        rec = record({"wind_speed_10m": "furlongs", "rain": "inch", "snowfall": "inch"}, {"wind_speed_10m": [1, 2], "rain": [0, 0], "snowfall": [0, 0]})
        with pytest.raises(UpstreamError):
            parse_record(rec)


def test_precision_and_missing_gust():
    s = series()
    s.wind_mph[0] = 34.99
    s.rain_in[1] = 1.0001
    s.gust_mph = []
    wx = s.at(s.start)
    assert wx["wind_mph"] == 34.99 and wx["rain_in_hr"] > 1 and wx["gust_mph"] is None
    s.wind_mph[1] = None
    assert s.at(s.start + timedelta(minutes=1)) is None


def test_provider_gap_cannot_shift_forecasts():
    with pytest.raises(UpstreamError, match="nonconsecutive"):
        parse_record({"hourly": {"time": ["2026-12-03T12:00", "2026-12-03T14:00"]}})


def test_location_cache_reuses_points_when_interval_changes(monkeypatch):
    from django.core.cache import cache

    from routing.providers import weather

    cache.clear()
    calls = []

    def reply(*args, params):
        calls.append(params["latitude"])
        return [
            record(
                {"wind_speed_10m": "mph", "rain": "inch", "showers": "inch", "snowfall": "inch"},
                {"wind_speed_10m": [float(lat), 10], "rain": [0, 0], "showers": [0, 0], "snowfall": [0, 0]},
            )
            for lat in params["latitude"].split(",")
        ]

    monkeypatch.setattr(weather, "request_json", reply)
    start = utc(2026, 12, 3, 12)
    a, b, c = (40, -100), (41, -100), (42, -100)
    weather.fetch_series([a, b], start, start + timedelta(hours=1), base_url="test")
    rows = weather.fetch_series([b, c, a, b], start, start + timedelta(hours=1), base_url="test")
    assert calls == ["40.00,41.00", "42.00"]
    assert [row.wind_mph[0] for row in rows] == [41, 42, 40, 41]
