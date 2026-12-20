"""The two rules that decide what a temperature series means. No database access here.

1. forecast(): a steady rise (or fall) that will cross the limit soon gives an early warning.
2. is_breach(): a reading outside the limits is a breach, unless it is the short bump that
   follows an opened door.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

WINDOWS = [timedelta(minutes=m) for m in (5, 7, 10)]  # how far back the trend looks
MIN_READINGS = 6
MIN_FIT = 0.7                        # how straight the line must be (R squared, 0 to 1)
MIN_CHANGE = 0.5                     # C within the window; smaller changes may be sensor noise
WARN_WITHIN = 45                     # minutes until the limit
DOOR_GRACE = timedelta(minutes=10)   # time the air needs to recover after the door closes
DOOR_LIMIT = timedelta(minutes=15)   # longer than this outside the limits is a breach, door or not
CONTEXT = timedelta(minutes=30)      # how much history the rules need


@dataclass(frozen=True, slots=True)
class Point:
    at: datetime
    temp: float
    door_open: bool


@dataclass(frozen=True)
class Forecast:
    change_per_minute: float
    limit: float
    minutes_left: float


def fit_line(points: list[Point], now: Point, low: float, high: float) -> Forecast | None:
    """The least-squares line through the points, if it is straight and steep enough to trust."""
    if max(p.temp for p in points) - min(p.temp for p in points) < MIN_CHANGE:
        return None
    minutes = [(p.at - now.at).total_seconds() / 60 for p in points]
    mean_x = sum(minutes) / len(points)
    mean_y = sum(p.temp for p in points) / len(points)
    spread_x = sum((x - mean_x) ** 2 for x in minutes)
    spread_y = sum((p.temp - mean_y) ** 2 for p in points)
    if not spread_x or not spread_y:
        return None
    shared = sum((x - mean_x) * (p.temp - mean_y) for x, p in zip(minutes, points))
    change = shared / spread_x
    if shared * shared / (spread_x * spread_y) < MIN_FIT or abs(change) * (minutes[-1] - minutes[0]) < MIN_CHANGE:
        return None
    limit = high if change > 0 else low
    level_now = mean_y - change * mean_x  # the line at this moment, without the noise of one reading
    return Forecast(change, limit, max((limit - level_now) / change, 0))


def forecast(series: list[Point], low: float, high: float) -> Forecast | None:
    """Judges the last reading of the series, which is in time order.

    Just after a fault, a long window still holds good readings and promises too much time.
    So several windows are tried, and the one that leaves the least time counts.
    """
    now = series[-1]
    if not low <= now.temp <= high:
        return None  # too late for a warning
    doors = [p.at for p in series if p.door_open]
    results = []
    for window in WINDOWS:
        start = now.at - window
        if doors:
            start = max(start, doors[-1] + DOOR_GRACE)
        points = [p for p in series if p.at >= start]
        if len(points) >= MIN_READINGS:
            results.append(fit_line(points, now, low, high))
    soonest = min((r for r in results if r), key=lambda r: r.minutes_left, default=None)
    return soonest if soonest and soonest.minutes_left <= WARN_WITHIN else None


def is_breach(series: list[Point], low: float, high: float) -> bool:
    """Judges the last reading of the series."""
    now = series[-1]
    if low <= now.temp <= high:
        return False
    began = now.at
    for point in reversed(series):
        if low <= point.temp <= high:
            break
        began = point.at
    door_involved = any(p.door_open and p.at >= began - DOOR_GRACE for p in series)
    return not door_involved or now.at - began >= DOOR_LIMIT
