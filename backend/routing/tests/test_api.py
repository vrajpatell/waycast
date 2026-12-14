"""End-to-end API tests with every external service replaced by deterministic fakes."""
from datetime import datetime, timedelta, timezone

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from routing.providers import geocoding, routing, weather
from routing.providers.http import UpstreamError

from . import fakes

URL = "/api/analyze/"


@pytest.fixture(autouse=True)
def fake_upstreams(monkeypatch):
    cache.clear()
    monkeypatch.setattr(geocoding, "geocode", fakes.fake_geocode)
    monkeypatch.setattr(routing, "osrm_routes", lambda base, pts, alts: fakes.fake_fetch_routes(pts, alts))
    monkeypatch.setattr(weather, "fetch_series", fakes.fake_fetch_series)
    yield


def body(**over):
    dep = (datetime.now(timezone.utc) + timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
    b = {
        "origin": "Denver, CO",
        "destination": "Salt Lake City, UT",
        "departure": dep.isoformat(),
        "load_weight_lb": 42000,
        "interval_miles": 25,
    }
    b.update(over)
    return b


def post(**over):
    return APIClient().post(URL, body(**over), format="json")


def test_full_analysis_contract():
    r = post()
    assert r.status_code == 200, r.content
    data = r.json()
    routes = data["routes"]
    assert len(routes) == 3
    assert [x["rank"] for x in routes] == [1, 2, 3]
    assert routes[0]["recommended"] and data["recommendation"]["route_id"] == routes[0]["id"]
    assert sorted(x["id"] for x in routes) == ["A", "B", "C"]

    for rt in routes:
        cps = rt["checkpoints"]
        assert cps[0]["mile"] == 0 and cps[-1]["mile"] == pytest.approx(rt["distance_miles"], abs=0.1)
        assert all(b["mile"] - a["mile"] <= 25.01 for a, b in zip(cps, cps[1:]))
        etas = [c["eta_iso"] for c in cps]
        assert etas == sorted(etas) and cps[0]["eta_iso"] == rt["departure_iso"]
        assert sum(c["segment_miles"] for c in cps) == pytest.approx(rt["distance_miles"], abs=0.2)
        assert {"wind_mph", "rain_in_hr", "snow_in_hr", "gust_mph"} <= set(cps[0]["weather"])
        assert 1 <= cps[0]["risk"]["level"] <= 5
        s = rt["summary"]
        total = sum(s[k] for k in ("low_miles", "moderate_miles", "high_miles", "severe_miles", "no_travel_miles"))
        assert total == pytest.approx(rt["distance_miles"], abs=0.5)
        assert rt["trip_seconds"] == rt["drive_seconds"] + rt["rest_seconds"]

    hm = data["heatmap"]
    assert hm["frames"] == 49
    assert len(hm["points"]) == len(hm["risk"]) == len(hm["wind_mph"]) > 0
    assert all(len(row) == 49 for row in hm["risk"])
    assert hm["start_iso"] == routes[0]["departure_iso"]


def test_storm_makes_routes_differ_and_heavy_load_escalates():
    light = post(load_weight_lb=10000).json()
    cache.clear()
    heavy = post(load_weight_lb=45000).json()

    def worst(d):
        return max(r["summary"]["max_risk"] for r in d["routes"])

    assert worst(heavy) >= worst(light)
    overrides = [c for r in heavy["routes"] for c in r["checkpoints"] if c["risk"]["load_override"]]
    assert overrides, "the fake storm's 35-55 mph winds should trigger load rules at 45,000 lb"
    levels = {tuple(r["summary"][k] for k in ("severe_miles", "high_miles")) for r in heavy["routes"]}
    assert len(levels) > 1


@pytest.mark.parametrize("interval", [10, 25, 50])
def test_intervals(interval):
    data = post(interval_miles=interval).json()
    cps = data["routes"][0]["checkpoints"]
    assert cps[1]["mile"] == interval


def test_lat_lon_inputs_work():
    assert post(origin="39.74,-104.99", destination="40.76, -111.89").status_code == 200


@pytest.mark.parametrize(
    "over,fragment",
    [
        ({"interval_miles": 30}, "Interval miles"),
        ({"load_weight_lb": -5}, "Load weight lb"),
        ({"origin": ""}, "Origin"),
        ({"destination": "denver, co"}, "different"),
        ({"departure": "not-a-date"}, "Departure"),
    ],
)
def test_validation_errors(over, fragment):
    r = post(**over)
    assert r.status_code == 400
    assert fragment in r.json()["error"]


def test_past_and_far_future_departures_are_rejected():
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    assert post(departure=past).status_code == 422
    future = (datetime.now(timezone.utc) + timedelta(days=9)).isoformat()
    r = post(departure=future)
    assert r.status_code == 422 and "7 days" in r.json()["error"]


def test_unknown_place_is_422():
    r = post(origin="Atlantis")
    assert r.status_code == 422 and "Atlantis" in r.json()["error"]


def test_upstream_failures_map_to_502_and_503(monkeypatch):
    def boom(*a, **k):
        raise UpstreamError("Weather (Open-Meteo)", "HTTP 500", 500)

    monkeypatch.setattr(weather, "fetch_series", boom)
    r = post()
    assert r.status_code == 502 and "Open-Meteo" in r.json()["error"]

    def limited(*a, **k):
        raise UpstreamError("Weather (Open-Meteo)", "rate limit reached", 429)

    monkeypatch.setattr(weather, "fetch_series", limited)
    assert post().status_code == 503


def test_identical_requests_are_cached(monkeypatch):
    b = body()
    assert APIClient().post(URL, b, format="json").status_code == 200
    monkeypatch.setattr(weather, "fetch_series", lambda *a, **k: (_ for _ in ()).throw(AssertionError("not cached")))
    assert APIClient().post(URL, b, format="json").status_code == 200


def test_health_and_rules():
    c = APIClient()
    assert c.get("/api/health/").json() == {"status": "ok"}
    assert c.get("/api/rules/").json()["wind_mph"][0]["threshold"] == 25


def test_demo_reuses_real_geometry_without_calling_providers(monkeypatch):
    def offline(*args, **kwargs):
        pytest.fail("demo made an external call")

    monkeypatch.setattr(geocoding, "geocode", offline)
    monkeypatch.setattr(routing, "osrm_routes", offline)
    monkeypatch.setattr(weather, "fetch_series", offline)
    data = post(demo=True).json()
    assert data["request"]["demo"] and data["meta"]["weather_provider"] == "simulated"
    assert data["recommendation"]["route_id"] == "B"
    routes = {r["id"]: r for r in data["routes"]}
    assert routes["A"]["summary"]["no_travel_miles"] > 0
    assert routes["A"]["trip_seconds"] < routes["B"]["trip_seconds"]
    for r in routes.values():
        assert len(r["geometry"]["coordinates"]) == len(r["vertex_miles"])
        assert r["vertex_miles"][-1] == r["distance_miles"]
    assert [o["delay_hours"] for o in data["departure_options"]] == [3, 6, 12, 24]
    assert data["departure_options"][-1]["route_id"] == "A"
    assert post(demo=True, destination="Chicago, IL").status_code == 400


def test_forecast_tracks_exact_departure_and_delays(monkeypatch):
    def changes(points, start, end, **kwargs):
        rows = fakes.fake_fetch_series(points, start, end)
        for row in rows:
            row.wind_mph = [60, 50] + [10] * (len(row) - 2)
            row.rain_in = row.snow_in = [0] * len(row)
        rows[-1].snow_in[-1] = None
        return rows

    monkeypatch.setattr(weather, "fetch_series", changes)
    departure = datetime.fromisoformat(body()["departure"]).replace(minute=30)
    data = post(departure=departure.isoformat()).json()
    heat = data["heatmap"]
    assert heat["start_iso"] == departure.isoformat().replace("+00:00", "Z")
    assert heat["wind_mph"][0][0] == 55 and heat["risk"][0][0] == 5
    assert heat["risk"][-1][-1] is None
    assert heat["wind_mph"][0][48] == 10
    assert not any(r["recommended"] for r in data["routes"])
    assert data["recommendation"]["route_id"] is None
    assert data["departure_options"][0]["summary"]["max_risk"] == 1


def test_missing_checkpoint_forecast_cannot_recommend_clear_route(monkeypatch):
    def missing(*args, **kwargs):
        rows = fakes.fake_fetch_series(*args, **kwargs)
        rows[0].rain_in[1] = None
        return rows

    monkeypatch.setattr(weather, "fetch_series", missing)
    response = post()
    assert response.status_code == 502 and "checkpoint" in response.json()["error"]


def test_nan_load_is_rejected():
    assert post(load_weight_lb="NaN").status_code == 400


def test_public_forecast_round_trip_is_validated_and_isolated():
    params = body(browser_weather=True)
    plan = post(**params).json()
    records = []
    for query in plan["forecast_queries"]:
        assert "apikey" not in query
        start = datetime.fromisoformat(query["start_hour"])
        end = datetime.fromisoformat(query["end_hour"])
        n = (end - start) // timedelta(hours=1) + 1
        times = [(start + timedelta(hours=h)).isoformat() for h in range(n)]
        for lat, lon in zip(query["latitude"].split(","), query["longitude"].split(","), strict=True):
            records.append({
                "latitude": float(lat), "longitude": float(lon), "utc_offset_seconds": 0,
                "hourly_units": {"wind_speed_10m": "mph", "rain": "inch", "showers": "inch", "snowfall": "inch"},
                "hourly": {"time": times, "wind_speed_10m": [55] * n, "rain": [0] * n, "showers": [0] * n, "snowfall": [0] * n},
            })
    data = post(**params, records=records).json()
    assert data["meta"]["browser_weather"] and data["recommendation"]["route_id"] is None
    assert post(**params).json() == plan
    assert post(**{**params, "browser_weather": False}).json()["recommendation"]["route_id"] is not None
    assert post(**params, records=records[:-1]).status_code == 422
    records[0]["latitude"] = -40
    assert post(**params, records=records).status_code == 422
