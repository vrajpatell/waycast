"""
FMCSA Hours-of-Service model for converting *driving* time into *wall-clock* time.

A routing API tells us how long the wheels are turning. A property-carrying
truck driver must also stop:

* a 30-minute break before driving more than 8 cumulative hours, and
* a 10-hour off-duty period after 11 hours of driving.

Ignoring these makes every ETA past hour 8 of a long trip wrong, which in turn
samples the wrong forecast hour at each checkpoint. The model is deliberately
simple (it assumes a fresh driver at departure and ignores the 14-hour window
and 60/70-hour weekly limits, which an 11 h + 0.5 h shift never reaches) and
can be switched off per request.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

HOUR = 3600.0
MAX_DRIVE_PER_SHIFT_S = 11 * HOUR
BREAK_AFTER_DRIVE_S = 8 * HOUR
BREAK_S = 0.5 * HOUR
OFF_DUTY_S = 10 * HOUR


@dataclass(frozen=True)
class RestStop:
    kind: str  # "break" (30 min) or "off_duty" (10 h)
    drive_seconds: float  # cumulative driving time when the stop starts
    duration_seconds: float
    start_offset_seconds: float  # wall-clock offset from departure


def _completed_shifts(drive_s: float) -> int:
    """Shifts fully driven *before* this moment (arriving at exactly 11 h needs no rest)."""
    if drive_s <= 0:
        return 0
    return max(0, math.ceil(drive_s / MAX_DRIVE_PER_SHIFT_S) - 1)


def rest_seconds_before(drive_s: float, enabled: bool = True) -> float:
    """Total rest time a driver has taken by the time they've driven `drive_s` seconds."""
    if not enabled or drive_s <= 0:
        return 0.0
    k = _completed_shifts(drive_s)
    in_shift = drive_s - k * MAX_DRIVE_PER_SHIFT_S
    rest = k * (BREAK_S + OFF_DUTY_S)
    if in_shift > BREAK_AFTER_DRIVE_S:
        rest += BREAK_S
    return rest


def wall_clock_seconds(drive_s: float, enabled: bool = True) -> float:
    """Elapsed real time since departure after `drive_s` seconds of driving."""
    return max(0.0, drive_s) + rest_seconds_before(drive_s, enabled)


def rest_stops(total_drive_s: float, enabled: bool = True) -> list[RestStop]:
    """Every mandatory stop strictly before arrival, in order."""
    if not enabled or total_drive_s <= BREAK_AFTER_DRIVE_S:
        return []
    stops: list[RestStop] = []
    shift_start = 0.0
    while True:
        brk = shift_start + BREAK_AFTER_DRIVE_S
        if brk >= total_drive_s:
            break
        stops.append(RestStop("break", brk, BREAK_S, wall_clock_seconds(brk)))
        end = shift_start + MAX_DRIVE_PER_SHIFT_S
        if end >= total_drive_s:
            break
        stops.append(RestStop("off_duty", end, OFF_DUTY_S, wall_clock_seconds(end)))
        shift_start = end
    return stops
