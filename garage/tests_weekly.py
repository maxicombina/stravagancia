"""garage-051 B4: the weekly series of rides already loaded (spec D19, §6.4, §7).

Rides are plain objects, except in the query test, which loads them from the database.
"""
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from .models import Ride
from .services.ownership import InventoryWriteError
from .services.rides import create_manual_ride
from .services.weekly import weekly_buckets
from .tests_maintenance import data  # noqa: F401 (fixture)

MADRID = ZoneInfo("Europe/Madrid")
BUENOS_AIRES = ZoneInfo("America/Argentina/Buenos_Aires")
UTC = dt_timezone.utc
# Wednesday 18 November 2026 at noon in Madrid: the week in progress is the one of Monday 16.
AT = datetime(2026, 11, 18, 12, tzinfo=MADRID)


def local(day, hour=0, minute=0, second=0, *, zone=MADRID):
    """An instant given by its local wall clock on a date."""
    return datetime.combine(day, time(hour, minute, second), tzinfo=zone)


def ride(started_at, km=None, climb=None):
    """A ride as weekly_buckets() reads it: its start, km and metres of climb, None when unknown."""
    return SimpleNamespace(started_at=started_at, distance_m=None if km is None else Decimal(str(km)) * 1000,
                           elevation_gain_m=None if climb is None else Decimal(str(climb)))


def by_monday(series):
    return {bucket.monday: bucket for bucket in series.buckets}


def hours(bucket):
    # Subtracting two datetimes of one zone compares wall clocks: go through UTC to count real hours.
    return (bucket.end.astimezone(UTC) - bucket.start.astimezone(UTC)) / timedelta(hours=1)


# --- Where a week starts and ends (D19) ---

def test_weeks_start_on_local_monday_midnight():
    rides = [ride(local(date(2026, 11, 15), 23, 59, 59), 1), ride(local(date(2026, 11, 16)), 2)]
    weeks = by_monday(weekly_buckets(rides, tz=MADRID, at=AT))
    previous, current = weeks[date(2026, 11, 9)], weeks[date(2026, 11, 16)]
    # Sunday at 23:59:59 is still its week; Monday at 00:00:00 is already the next one, and only that one.
    assert previous.value == Decimal(1000) and current.value == Decimal(2000)
    assert previous.start == local(date(2026, 11, 9)) and previous.end == local(date(2026, 11, 16)) == current.start


def test_half_past_midnight_on_a_monday_in_madrid_is_already_the_new_week():
    # 00:30 on Monday in Madrid is still Sunday in UTC (spec B4, risks): the week comes from the local date.
    at = local(date(2026, 11, 16), 0, 30)
    assert at.astimezone(UTC).weekday() == 6
    series = weekly_buckets([ride(local(date(2026, 11, 16), 0, 10), 5)], tz=MADRID, at=at)
    current, previous = series.buckets[-1], series.buckets[-2]
    assert current.monday == date(2026, 11, 16) and current.start == local(date(2026, 11, 16))
    assert current.value == Decimal(5000)
    assert previous.monday == date(2026, 11, 9) and previous.value == 0


@pytest.mark.parametrize("monday, length", [(date(2026, 10, 19), 169), (date(2026, 3, 23), 167)])
def test_weeks_with_a_clock_change_keep_exact_bounds(monday, length):
    sunday, next_monday = monday + timedelta(days=6), monday + timedelta(days=7)
    rides = [ride(local(sunday, 23, 30), 1), ride(local(next_monday, 0, 30), 2)]
    weeks = by_monday(weekly_buckets(rides, tz=MADRID, at=local(next_monday + timedelta(days=2), 12)))
    assert hours(weeks[monday]) == length
    assert weeks[monday].start == local(monday) and weeks[monday].end == local(next_monday)
    # Sunday at 23:30 is still that week, Monday at 00:30 the next one, on both sides of the change.
    assert weeks[monday].value == Decimal(1000) and weeks[next_monday].value == Decimal(2000)


def test_the_viewers_zone_decides_the_week():
    # Monday 16 November 2026 at 02:00 UTC: Monday at 03:00 in Madrid, Sunday at 23:00 in Buenos Aires.
    rides = [ride(datetime(2026, 11, 16, 2, tzinfo=UTC), 7)]
    at = datetime(2026, 11, 18, 15, tzinfo=UTC)
    madrid = by_monday(weekly_buckets(rides, tz=MADRID, at=at))
    buenos_aires = by_monday(weekly_buckets(rides, tz="America/Argentina/Buenos_Aires", at=at))
    assert madrid[date(2026, 11, 16)].value == Decimal(7000) and madrid[date(2026, 11, 9)].value == 0
    assert buenos_aires[date(2026, 11, 9)].value == Decimal(7000) and buenos_aires[date(2026, 11, 16)].value == 0
    assert buenos_aires[date(2026, 11, 16)].start == local(date(2026, 11, 16), zone=BUENOS_AIRES)


# --- What a week is worth ---

def test_empty_week_is_zero_unknown_week_is_unknown_and_missing_counts():
    rides = [
        ride(local(date(2026, 11, 3), 9)), ride(local(date(2026, 11, 5), 9)),  # week of 2 Nov: no distance at all
        ride(local(date(2026, 11, 10), 9), 10), ride(local(date(2026, 11, 11), 9)),  # week of 9 Nov: one unknown
        ride(local(date(2026, 11, 11), 9), "0.001"),
    ]
    weeks = by_monday(weekly_buckets(rides, tz=MADRID, at=AT))
    empty, unknown, partly = weeks[date(2026, 10, 26)], weeks[date(2026, 11, 2)], weeks[date(2026, 11, 9)]
    assert empty.value == Decimal(0) and empty.value is not None and empty.missing == 0
    assert unknown.value is None and unknown.missing == 2
    # Known values are summed exactly (10 km and 1 m); the unknown one is counted apart.
    assert partly.value == Decimal(10001) and isinstance(partly.value, Decimal) and partly.missing == 1


def test_two_rides_at_the_same_instant_both_count():
    # §7: duplicates count twice, as in the totals.
    rides = [ride(local(date(2026, 11, 10), 9), 3), ride(local(date(2026, 11, 10), 9), 3)]
    assert by_monday(weekly_buckets(rides, tz=MADRID, at=AT))[date(2026, 11, 9)].value == Decimal(6000)


def test_the_elevation_series_sums_metres_and_a_known_flat_week_is_zero():
    rides = [
        ride(local(date(2026, 11, 10), 9), 30, 0),  # week of 9 Nov: flat, and known
        ride(local(date(2026, 11, 3), 9), 40, 250), ride(local(date(2026, 11, 4), 9), 40),  # week of 2 Nov
        ride(local(date(2026, 10, 27), 9), 20),  # week of 26 Oct: distance, no elevation
    ]
    climb = by_monday(weekly_buckets(rides, metric="elevation_gain_m", tz=MADRID, at=AT))
    assert climb[date(2026, 11, 9)].value == Decimal(0) and climb[date(2026, 11, 9)].missing == 0
    assert climb[date(2026, 11, 2)].value == Decimal(250) and climb[date(2026, 11, 2)].missing == 1
    assert climb[date(2026, 10, 26)].value is None and climb[date(2026, 10, 26)].missing == 1
    distance = by_monday(weekly_buckets(rides, tz=MADRID, at=AT))
    assert distance[date(2026, 11, 9)].value == Decimal(30000) and distance[date(2026, 10, 26)].value == Decimal(20000)


def test_the_current_week_is_partial_and_last():
    rides = [ride(local(date(2026, 11, 18), 11, 59), 1), ride(AT, 2), ride(local(date(2026, 11, 20), 9), 4)]
    series = weekly_buckets(rides, tz=MADRID, at=AT)
    *complete, current = series.buckets
    assert len(series.buckets) == 12 and series.trusted is True
    assert current.monday == date(2026, 11, 16) and current.partial
    # The week in progress ends at `at`: a ride at that instant or later is not counted yet.
    assert current.start == local(date(2026, 11, 16)) and current.end == AT
    assert current.value == Decimal(1000)
    assert not any(bucket.partial for bucket in complete)
    # Oldest first, twelve consecutive Mondays, each week ending where the next one starts.
    assert [bucket.monday for bucket in series.buckets] == [date(2026, 8, 31) + timedelta(weeks=k) for k in range(12)]
    assert all(earlier.end == later.start for earlier, later in zip(series.buckets, series.buckets[1:]))


@pytest.mark.parametrize("sunday, last_ride, now", [
    # An ordinary Sunday afternoon: that Sunday's rides up to `at` are the week in progress.
    (date(2026, 11, 22), (17, 59), (18, 0)),
    # Sunday 25 October 2026 closes the 169-hour week: its last hour, 23:00 to 24:00, is still that week.
    (date(2026, 10, 25), (23, 10), (23, 59, 59)),
], ids=["ordinary-sunday", "169-hour-week"])
def test_on_sunday_the_week_in_progress_counts_that_sundays_rides(sunday, last_ride, now):
    at, monday = local(sunday, *now), sunday - timedelta(days=6)
    rides = [ride(local(sunday, 9), 40), ride(local(sunday, *last_ride), 2)]
    current = weekly_buckets(rides, tz=MADRID, at=at).buckets[-1]
    assert current.monday == monday and current.partial
    assert current.start == local(monday) and current.end == at
    assert current.value == Decimal(42000)


def test_at_monday_midnight_the_new_week_is_in_progress_and_empty():
    at = local(date(2026, 11, 16))
    series = weekly_buckets([ride(local(date(2026, 11, 15), 23), 3)], tz=MADRID, at=at)
    previous, current = series.buckets[-2], series.buckets[-1]
    assert current.monday == date(2026, 11, 16) and current.partial and current.value == 0
    assert current.start == current.end == at
    assert not previous.partial and previous.end == at and previous.value == Decimal(3000)


def test_only_the_weeks_of_the_series_count():
    first = local(date(2026, 8, 31))  # the Monday of the oldest of twelve weeks
    rides = [ride(first - timedelta(seconds=1), 1), ride(first, 2), ride(local(date(2026, 11, 25), 9), 4)]
    series = weekly_buckets(rides, tz=MADRID, at=AT)
    assert series.buckets[0].value == Decimal(2000)
    assert sum(bucket.value for bucket in series.buckets) == Decimal(2000)


# --- Labels and names (D20, §6.4) ---

def test_labels_and_names():
    # Twelve weeks up to the one of Monday 4 January 2027: from Monday 19 October 2026.
    weeks = by_monday(weekly_buckets([], tz=MADRID, at=local(date(2027, 1, 6), 12)))
    labels = {monday.isoformat(): weeks[monday].label for monday in weeks}
    assert labels["2026-11-09"] == "9" and labels["2026-11-16"] == "16" and labels["2026-11-30"] == "30"
    # A Monday from the 1st to the 7th names its month instead.
    assert labels["2026-11-02"] == "nov" and labels["2026-12-07"] == "dic" and labels["2027-01-04"] == "ene"
    assert weeks[date(2026, 11, 16)].name == "16–22 nov 2026"
    assert weeks[date(2026, 10, 26)].name == "26 oct – 1 nov 2026"
    assert weeks[date(2026, 11, 30)].name == "30 nov – 6 dic 2026"
    assert weeks[date(2026, 12, 28)].name == "28 dic 2026 – 3 ene 2027"
    # The 8th is a day again.
    february = by_monday(weekly_buckets([], tz=MADRID, at=local(date(2027, 2, 10), 12)))
    assert february[date(2027, 2, 8)].label == "8" and february[date(2027, 2, 1)].label == "feb"


def test_rides_without_start_are_left_out():
    with_start = weekly_buckets([ride(local(date(2026, 11, 17), 9), 5)], tz=MADRID, at=AT)
    without_start = weekly_buckets([ride(None, 5)], tz=MADRID, at=AT)
    assert with_start.buckets[-1].value == Decimal(5000)
    assert all(bucket.value == 0 and bucket.missing == 0 for bucket in without_start.buckets)


# --- Arguments ---

@pytest.mark.parametrize("weeks", [0, 61, True, "12", 12.0])
def test_weeks_argument(weeks):
    with pytest.raises(InventoryWriteError):
        weekly_buckets([], weeks=weeks, tz=MADRID, at=AT)


def test_one_to_sixty_weeks():
    assert [bucket.monday for bucket in weekly_buckets([], weeks=1, tz=MADRID, at=AT).buckets] == [date(2026, 11, 16)]
    sixty = weekly_buckets([], weeks=60, tz=MADRID, at=AT).buckets
    assert len(sixty) == 60 and sixty[0].monday == date(2026, 11, 16) - timedelta(weeks=59)


@pytest.mark.parametrize("metric", ["moving_time_s", "ride_count", "average_power_w", ""])
def test_the_metric_is_distance_or_elevation(metric):
    with pytest.raises(InventoryWriteError):
        weekly_buckets([], metric=metric, tz=MADRID, at=AT)


def test_at_needs_a_time_zone():
    with pytest.raises(InventoryWriteError):
        weekly_buckets([], tz=MADRID, at=datetime(2026, 11, 18, 12))


# --- No queries (D28) ---

def test_no_queries(data):
    at = datetime(2026, 1, 21, 12, tzinfo=UTC)
    for day, km, climb in ((5, 10, 100), (13, 20, None), (20, 40, 300)):
        create_manual_ride(data.owner, started_at=datetime(2026, 1, day, 9, tzinfo=UTC), bike=data.bike,
                           distance_m=Decimal(km * 1000), elevation_gain_m=None if climb is None else Decimal(climb))
    # Only what the series reads by definition: the start and the summed field.
    rides = list(Ride.objects.filter(owner=data.owner).only("started_at", "distance_m", "elevation_gain_m"))
    with CaptureQueriesContext(connection) as queries:
        distance = weekly_buckets(rides, tz=MADRID, at=at)
        climb = weekly_buckets(rides, metric="elevation_gain_m", tz="Europe/Madrid", at=at)
    assert len(queries) == 0
    assert [bucket.value for bucket in distance.buckets[-3:]] == [Decimal(10000), Decimal(20000), Decimal(40000)]
    assert [bucket.value for bucket in climb.buckets[-3:]] == [Decimal(100), None, Decimal(300)]
