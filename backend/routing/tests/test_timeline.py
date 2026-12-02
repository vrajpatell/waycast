from datetime import timedelta

import pytest

from routing.domain import hos
from routing.domain.timeline import (
    ProviderRoute,
    build_timeline,
    checkpoint_miles,
    locate_rest_stops,
    sample_checkpoints,
)

from .fakes import utc

H = 3600


class TestHoursOfService:
    @pytest.mark.parametrize(
        "drive_h,wall_h",
        [
            (0, 0),
            (8, 8),  # break needed only *before* exceeding 8 h
            (8.5, 9.0),
            (11, 11.5),  # arriving at exactly 11 h needs no off-duty
            (12, 12 + 10.5),
            (19, 19 + 10.5),
            (20, 20 + 11),  # second shift's break
            (22, 22 + 11),
            (23, 23 + 21),  # third shift, 1 h in: two off-duty periods, no new break
        ],
    )
    def test_wall_clock(self, drive_h, wall_h):
        assert hos.wall_clock_seconds(drive_h * H) == pytest.approx(wall_h * H)

    def test_disabled_is_identity(self):
        assert hos.wall_clock_seconds(30 * H, enabled=False) == 30 * H
        assert hos.rest_stops(30 * H, enabled=False) == []

    def test_rest_stop_schedule(self):
        stops = hos.rest_stops(20 * H)
        assert [(s.kind, s.drive_seconds / H, s.start_offset_seconds / H) for s in stops] == [
            ("break", 8, 8),
            ("off_duty", 11, 11.5),
            ("break", 19, 29.5),
        ]

    def test_short_trip_has_no_stops(self):
        assert hos.rest_stops(8 * H) == []


def straight(n_pts=101, miles_per_deg=69.0, total_deg=100 / 69.0):
    """Due-north line ~100 miles long."""
    return [[-100.0, 40.0 + total_deg * i / (n_pts - 1)] for i in range(n_pts)]


class TestTimeline:
    def test_speed_cap_slows_fast_segments(self):
        coords = straight()
        tl_raw = build_timeline(ProviderRoute(coords, 100 * 1609.344, 100 / 80 * H), speed_cap_mph=0)
        tl_cap = build_timeline(ProviderRoute(coords, 100 * 1609.344, 100 / 80 * H), speed_cap_mph=65)
        assert tl_raw.drive_s == pytest.approx(100 / 80 * H, rel=1e-6)
        assert tl_cap.drive_s == pytest.approx(100 / 65 * H, rel=1e-3)

    def test_distance_scaled_to_provider(self):
        tl = build_timeline(ProviderRoute(straight(), 103 * 1609.344, 2 * H))
        assert tl.distance_mi == pytest.approx(103, rel=1e-6)

    def test_eta_follows_per_segment_speed_not_average(self):
        coords = straight()
        n = len(coords) - 1
        # First half at 30 mph, second half at 60 mph.
        seg_mi = 100 / n
        segs = [seg_mi / (30 if i < n // 2 else 60) * H for i in range(n)]
        tl = build_timeline(ProviderRoute(coords, 100 * 1609.344, sum(segs), segs), speed_cap_mph=65)
        dep = utc(2026, 12, 3, 8)
        cps = sample_checkpoints(tl, dep, 25, hos_enabled=False)
        assert [c["mile"] for c in cps] == [0, 25, 50, 75, 100]
        # mile 50 is reached after 50 mi @ 30 mph = 1h40m (a linear model would say 1h20m).
        assert cps[2]["eta_iso"] == "2026-12-03T09:40:00Z"
        assert cps[-1]["eta_iso"] == "2026-12-03T10:30:00Z"
        assert sum(c["segment_miles"] for c in cps) == pytest.approx(100, abs=0.01)
        assert cps[0]["segment_miles"] == pytest.approx(12.5, abs=0.01)

    def test_hos_shifts_late_checkpoints(self):
        coords = straight()
        # 100 miles in 10 hours of driving -> crosses the 8 h break.
        tl = build_timeline(ProviderRoute(coords, 100 * 1609.344, 10 * H), speed_cap_mph=65)
        dep = utc(2026, 12, 3, 0)
        cps = sample_checkpoints(tl, dep, 50, hos_enabled=True)
        assert cps[-1]["eta_iso"] == (dep + timedelta(hours=10.5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        stops = locate_rest_stops(tl, dep, True)
        assert len(stops) == 1 and stops[0]["kind"] == "break" and stops[0]["mile"] == pytest.approx(80, abs=0.5)

    @pytest.mark.parametrize(
        "total,interval,expected",
        [
            (100, 25, [0, 25, 50, 75, 100]),
            (100.4, 25, [0, 25, 50, 75, 100.4]),  # last mark merged into destination
            (110, 50, [0, 50, 100, 110]),
            (8, 10, [0, 8]),
            (0.5, 10, [0, 0.5]),
        ],
    )
    def test_checkpoint_marks(self, total, interval, expected):
        assert checkpoint_miles(total, interval) == pytest.approx(expected)

    def test_geometry_is_simplified_but_keeps_endpoints(self):
        coords = straight(n_pts=2001)
        tl = build_timeline(ProviderRoute(coords, 100 * 1609.344, 2 * H))
        assert len(tl.coords) < 50
        assert tl.coords[0] == [-100.0, 40.0] and tl.cum_miles[-1] == pytest.approx(100)

    def test_rejects_degenerate_geometry(self):
        with pytest.raises(ValueError):
            build_timeline(ProviderRoute([[0, 0]], 0, 0))
