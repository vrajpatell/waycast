import pytest

from routing.domain.risk import RiskLevel as R
from routing.domain.risk import assess, classify_rain, classify_snow, classify_wind, rules_payload


@pytest.mark.parametrize(
    "mph,level",
    [
        (0, R.LOW), (24.99, R.LOW), (25, R.MODERATE), (34.99, R.MODERATE), (35, R.HIGH),
        (44.99, R.HIGH), (45, R.SEVERE), (54.99, R.SEVERE), (55, R.NO_TRAVEL), (80, R.NO_TRAVEL),
    ],
)
def test_wind_thresholds(mph, level):
    assert classify_wind(mph) == level


@pytest.mark.parametrize(
    "inches,level",
    [
        (0, R.LOW), (0.099, R.LOW), (0.10, R.MODERATE), (0.249, R.MODERATE), (0.25, R.HIGH),
        (0.499, R.HIGH), (0.50, R.SEVERE), (1.00, R.SEVERE), (1.001, R.NO_TRAVEL),
    ],
)
def test_rain_thresholds(inches, level):
    assert classify_rain(inches) == level


@pytest.mark.parametrize(
    "inches,level",
    [
        (0, R.LOW), (0.49, R.LOW), (0.5, R.MODERATE), (0.99, R.MODERATE), (1.0, R.HIGH),
        (1.99, R.HIGH), (2.0, R.SEVERE), (3.0, R.SEVERE), (3.01, R.NO_TRAVEL),
    ],
)
def test_snow_thresholds(inches, level):
    assert classify_snow(inches) == level


def test_missing_values_cannot_be_classified():
    with pytest.raises(ValueError):
        classify_wind(None)
    assert classify_rain(-0.2) == R.LOW
    with pytest.raises(ValueError):
        assess(None, None, None, 80_000)


def test_worst_condition_wins_and_drivers_are_reported():
    a = assess(wind_mph=30, rain_in_hr=0.6, snow_in_hr=0.0, load_weight_lb=0)
    assert a.level == R.SEVERE and a.drivers == ("rain",)
    b = assess(wind_mph=40, rain_in_hr=0.3, snow_in_hr=1.5, load_weight_lb=0)
    assert b.level == R.HIGH and set(b.drivers) == {"wind", "rain", "snow"}
    assert assess(5, 0, 0, 0).drivers == ()


class TestLoadRules:
    def test_55_mph_is_no_travel_for_any_load(self):
        for load in (0, 10_000, 80_000):
            a = assess(55, 0, 0, load)
            assert a.level == R.NO_TRAVEL and not a.load_override

    @pytest.mark.parametrize("wind", [45, 50, 54.99])
    def test_45_54_mph_over_30k_is_no_travel(self, wind):
        heavy = assess(wind, 0, 0, 30_001)
        assert heavy.level == R.NO_TRAVEL and heavy.load_override
        assert heavy.drivers == ("wind+load",) and "30,000" in heavy.load_reason

    def test_45_54_mph_at_exactly_30k_stays_severe(self):
        a = assess(48, 0, 0, 30_000)
        assert a.level == R.SEVERE and not a.load_override

    @pytest.mark.parametrize("wind", [35, 40, 44.99])
    def test_35_44_mph_over_40k_is_severe(self, wind):
        a = assess(wind, 0, 0, 40_001)
        assert a.level == R.SEVERE and a.load_override

    def test_35_44_mph_at_exactly_40k_stays_high(self):
        assert assess(40, 0, 0, 40_000).level == R.HIGH

    def test_35_44_mph_between_30k_and_40k_is_not_escalated(self):
        assert assess(40, 0, 0, 35_000).level == R.HIGH

    def test_below_35_mph_heavy_load_is_not_escalated(self):
        assert assess(34.9, 0, 0, 80_000).level == R.MODERATE

    def test_load_rules_never_lower_risk(self):
        a = assess(40, 1.5, 0, 50_000)  # rain alone is No Travel
        assert a.level == R.NO_TRAVEL and not a.load_override and a.drivers == ("rain",)


def test_rules_payload_is_sorted_and_complete():
    rules = rules_payload()
    assert [b["threshold"] for b in rules["wind_mph"]] == [25, 35, 45, 55]
    assert rules["rain_in_hr"][-1] == {"threshold": 1.0, "level": 5, "strict": True}
    assert len(rules["levels"]) == 5 and len(rules["load_rules"]) == 2
