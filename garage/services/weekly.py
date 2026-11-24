"""Weekly series of rides already loaded (garage-051, spec D19 and §6.4); pure, no queries.

A ride is any object with `started_at` and the summed field (`distance_m` or
`elevation_gain_m`); statistics() hands over the owner's rides it already loaded (D28).
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone as datetime_timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from .baselines import _instant
from .monthly import SHORT_MONTHS
from .ownership import InventoryWriteError

METRICS = ("distance_m", "elevation_gain_m")


@dataclass(frozen=True)
class WeeklySeries:
    buckets: tuple
    trusted: bool  # always True: rides need no materialization, unlike an item's usage


@dataclass(frozen=True)
class WeekBucket:
    start: datetime
    end: datetime  # the next Monday's midnight; `at` for the week in progress
    monday: date
    label: str
    name: str
    value: Decimal | None
    missing: int
    partial: bool


def _label(monday):
    # The first Monday of a month names the month («nov»); the others, their day («16»).
    return SHORT_MONTHS[monday.month - 1] if monday.day <= 7 else str(monday.day)


def _name(monday):
    sunday = monday + timedelta(days=6)
    first, last = SHORT_MONTHS[monday.month - 1], SHORT_MONTHS[sunday.month - 1]
    if monday.year != sunday.year:
        return f"{monday.day} {first} {monday.year} – {sunday.day} {last} {sunday.year}"
    if monday.month != sunday.month:
        return f"{monday.day} {first} – {sunday.day} {last} {sunday.year}"
    return f"{monday.day}–{sunday.day} {last} {sunday.year}"


def current_monday(at, zone):
    """The local date of the Monday of the week in progress at the aware instant `at`, in `zone` (D19)."""
    today = at.astimezone(zone).date()
    return today - timedelta(days=today.weekday())


def weekly_buckets(rides, *, metric="distance_m", weeks=12, tz, at):
    """Sum one metric per local ISO week (Monday 00:00 to the next Monday 00:00), oldest first.

    The last week is the one in progress at `at` (partial) and ends at `at`. Week
    bounds are local midnights converted to instants, so a clock change gives a week
    of 167 or 169 hours. A week without rides is zero; one whose rides all lack the
    value is None; `missing` counts its rides without it. Rides without a start are
    left out.
    """
    if metric not in METRICS:
        raise InventoryWriteError({"metric": "Elige distancia o desnivel."})
    if isinstance(weeks, bool) or not isinstance(weeks, int) or not 1 <= weeks <= 60:
        raise InventoryWriteError({"weeks": "Elige entre 1 y 60 semanas."})
    zone = tz if isinstance(tz, ZoneInfo) else ZoneInfo(tz)
    at = _instant(at, "at")
    current = current_monday(at, zone)
    mondays = [current - timedelta(weeks=back) for back in range(weeks - 1, -1, -1)]
    # In UTC, so that comparing with a start in the same zone never falls back to wall clocks.
    bounds = [datetime.combine(monday, time(), tzinfo=zone).astimezone(datetime_timezone.utc)
              for monday in mondays + [current + timedelta(weeks=1)]]
    facts = [(ride.started_at, getattr(ride, metric)) for ride in rides if ride.started_at is not None]
    buckets = []
    for index, monday in enumerate(mondays):
        start, end = bounds[index], min(bounds[index + 1], at)
        values = [value for started, value in facts if start <= started < end]
        missing = sum(value is None for value in values)
        value = None if values and missing == len(values) else sum((v for v in values if v is not None), Decimal(0))
        buckets.append(WeekBucket(start, end, monday, _label(monday), _name(monday), value, missing, monday == current))
    return WeeklySeries(tuple(buckets), trusted=True)
