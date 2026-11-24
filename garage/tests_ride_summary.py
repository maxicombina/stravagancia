"""garage-051 B1 and B12: pace, per-ride figures, sensors, power and energy of a set of rides (spec D1–D7, D10, D28, D33, §6.1).

Pure rows are plain objects; the integration cases go through statistics() and the bike and piece screens.
"""
from dataclasses import fields
from datetime import timedelta
from decimal import Decimal, localcontext
from itertools import count
from types import SimpleNamespace

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .models import Bike, Item, Ride
from .presentation import number, ride_speed
from .services.installations import create_installation
from .services.ownership import create_inventory
from .services.ride_summary import PACE_LEFT_OUT, Figure, summarize
from .services.rides import create_manual_ride
from .services.statistics import statistics
from .services.usage import rebuild_usage
from .services.usage_profiles import set_usage_override
from .sports import CYCLING_KEYS
from .tests_maintenance import at, data  # noqa: F401 (fixture)
from .tests_maintenance_due import facts, initialized
from .tests_usage_materialization import instant, profile, usage  # noqa: F401 (fixture)

_ids = count(1)

# The other figures a ride has (garage-030 phase 3 and spec §6.2), in their units; None when unknown.
SENSOR_FIELDS = ("max_speed_mps", "average_heart_rate_bpm", "max_heart_rate_bpm", "average_cadence_rpm", "average_temperature_c",
                 "average_power_w", "max_power_w", "weighted_power_w", "energy_kj", "estimated_average_power_w", "estimated_energy_kj")


def row(km=None, seconds=None, climb=None, *, sport="cycling", day=1, pk=None, **sensors):
    """A ride as summarize() reads it: km, moving seconds and metres of climb, None when unknown (also day).

    Its sensors, power and energy are unknown unless given by their field name.
    """
    assert set(sensors) <= set(SENSOR_FIELDS), sensors
    return SimpleNamespace(pk=next(_ids) if pk is None else pk, started_at=None if day is None else at(day),
                           sport_type=sport,
                           distance_m=None if km is None else Decimal(str(km)) * 1000,
                           moving_time_s=None if seconds is None else Decimal(str(seconds)),
                           elevation_gain_m=None if climb is None else Decimal(str(climb)),
                           **{field: None if sensors.get(field) is None else Decimal(str(sensors[field])) for field in SENSOR_FIELDS})


def example():
    """The set of spec §6.1: 100 km in 3.5 h with 1,400 m."""
    return [row(10, 1800, 500), row(90, 10800, 900)]


def approx(value, places="0.000000001"):
    return value.quantize(Decimal(places))


# --- «Ritmo»: speed, climb percent and climb per hour (D2–D4) ---

def test_speed_is_total_distance_over_total_moving_time():
    summary = summarize(example())
    # 100 km / 3.5 h, not 25 (the mean of 20 and 30 km/h).
    assert approx(summary.speed.value) == approx(Decimal(100) / Decimal("3.5"))
    assert summary.speed.rides == 2


def test_speed_leaves_out_rides_without_both_figures_or_with_zero():
    rides = example() + [row(0, 3600), row(None, 3600), row(20, None), row(20, 0)]
    summary = summarize(rides)
    assert approx(summary.speed.value) == approx(Decimal(100) / Decimal("3.5"))
    assert summary.speed.rides == 2
    assert summary.rides == 6


def test_nothing_to_compute_is_unknown_not_zero():
    for rides in ([], [row(0, 3600)], [row(20, 0)], [row(None, None, None)], [row(0, 0, 0)],
                  [row(20, 3600, 300, sport="virtual_ride"), row(40, 3600, 100, sport="e_bike_ride")]):
        summary = summarize(rides)
        for figure in (summary.speed, summary.climb_percent, summary.climb_per_km, summary.climb_per_hour):
            assert figure.value is None and figure.rides == 0, rides
        assert summary.rides == len(rides)


def test_zero_time_alone_and_zero_distance_alone_divide_by_nothing():
    # §7: every denominator demands more than zero, so these never divide by zero.
    assert summarize([row(20, 0, 300)]).climb_per_hour.value is None
    assert summarize([row(0, 3600, 300)]).climb_percent.value is None
    alone = summarize([row(20, 0, 300)])
    assert alone.climb_percent.value == Decimal("1.5") and alone.speed.value is None


def test_climb_percent_and_per_km_are_ratios_of_sums():
    summary = summarize(example())
    # 1,400 m over 100 km; the mean of the ratios (5 % and 1 %) would be 3 %.
    assert summary.climb_percent.value == Decimal("1.4")
    assert summary.climb_per_km.value == Decimal(14)
    assert summary.climb_percent.rides == summary.climb_per_km.rides == 2


def test_climb_percent_ignores_rides_without_distance_but_needs_no_time():
    summary = summarize(example() + [row(0, 3600, 700), row(None, 3600, 700), row(100, None, 600)])
    assert summary.climb_percent.value == Decimal(1)  # 2,000 m over 200 km
    assert summary.climb_percent.rides == 3


def test_known_flat_ride_counts_unknown_elevation_does_not():
    flat = summarize(example() + [row(50, 3600, 0)])
    assert approx(flat.climb_percent.value) == approx(Decimal(1400) * 100 / Decimal(150000))
    assert flat.climb_percent.rides == 3
    unknown = summarize(example() + [row(50, 3600, None)])
    assert unknown.climb_percent.value == Decimal("1.4") and unknown.climb_percent.rides == 2
    assert unknown.climb_per_hour.value == Decimal(400) and unknown.climb_per_hour.rides == 2


def test_known_zero_climb_is_zero_not_unknown():
    summary = summarize([row(30, 3600, 0)])
    assert summary.climb_percent.value == 0 and summary.climb_per_hour.value == 0
    assert summary.climb_percent.rides == summary.climb_per_hour.rides == 1


def test_climb_per_hour_is_a_ratio_of_sums():
    summary = summarize(example())
    # 1,400 m in 3.5 h; the mean of the ratios (1,000 and 300 m/h) would be 650.
    assert summary.climb_per_hour.value == Decimal(400)
    assert summary.climb_per_hour.rides == 2


def test_climb_per_hour_ignores_rides_without_time_but_needs_no_distance():
    summary = summarize(example() + [row(None, 3600, 600), row(0, 1800, 100), row(30, 0, 900), row(30, None, 900)])
    assert summary.climb_per_hour.value == Decimal(420)  # 2,100 m in 5 h
    assert summary.climb_per_hour.rides == 4


# --- Per ride: average and maximum (D5) ---

def test_per_ride_average_divides_by_rides_with_the_value():
    summary = summarize([row(10, 1800, 500), row(90, 10800, None), row(None, None, 100)])
    assert summary.distance.average == Decimal(50000) and summary.distance.rides == 2
    assert summary.moving_time.average == Decimal(6300) and summary.moving_time.rides == 2
    assert summary.elevation.average == Decimal(300) and summary.elevation.rides == 2
    with_zero = summarize([row(10), row(90), row(0), row(None)])
    assert approx(with_zero.distance.average) == approx(Decimal(100000) / 3) and with_zero.distance.rides == 3


def test_per_ride_without_any_value_is_unknown():
    for rides in ([], [row(None, None, None)]):
        summary = summarize(rides)
        for figure in (summary.distance, summary.moving_time, summary.elevation):
            assert (figure.average, figure.maximum, figure.ride, figure.rides) == (None, None, None, 0)


def test_per_ride_maximum_names_its_ride_and_ties_go_to_the_earliest():
    short, longest, other = row(10, 1800, 900, day=3), row(90, 7200, 100, day=4), row(40, 10800, 300, day=5)
    summary = summarize([short, longest, other])
    assert (summary.distance.maximum, summary.distance.ride) == (Decimal(90000), longest)
    assert (summary.moving_time.maximum, summary.moving_time.ride) == (Decimal(10800), other)
    assert (summary.elevation.maximum, summary.elevation.ride) == (Decimal(900), short)
    later, earlier = row(50, day=9, pk=1), row(50, day=8, pk=2)
    assert summarize([later, earlier]).distance.ride is earlier
    assert summarize([earlier, later]).distance.ride is earlier
    second, first = row(50, day=8, pk=7), row(50, day=8, pk=3)
    assert summarize([second, first]).distance.ride is first
    assert summarize([first, second]).distance.ride is first
    zero = row(0)
    assert summarize([zero, row(None)]).distance.ride is zero  # a known 0 is a maximum, unknown is not


def test_per_ride_tie_puts_an_unknown_start_last():
    # summarize() takes any row (choosing the period is its caller's job). A row with an unknown start can be the
    # maximum, but on a tie it is never «the earliest» (D5): a known start wins, and two unknown starts go by id.
    known, unknown, other = row(50, day=5, pk=9), row(50, day=None, pk=4), row(50, day=None, pk=6)
    assert summarize([unknown, known]).distance.ride is known
    assert summarize([known, unknown]).distance.ride is known
    assert summarize([other, unknown]).distance.ride is unknown
    assert summarize([unknown, other]).distance.ride is unknown
    longest = row(60, day=None, pk=11)
    summary = summarize([known, longest, unknown])
    assert (summary.distance.maximum, summary.distance.ride, summary.distance.rides) == (Decimal(60000), longest, 3)


def test_exact_decimals():
    summary = summarize([row(1, 3600, 10), row(1, 3600, 10), row(1, 3600, 10)])
    figures = (summary.speed.value, summary.climb_percent.value, summary.climb_per_km.value, summary.climb_per_hour.value,
               summary.distance.average, summary.distance.maximum)
    assert figures == (1, 1, 10, 10, 1000, 1000)
    assert all(isinstance(value, Decimal) for value in figures), figures  # never a float
    third = summarize([row(1), row(1), row(2)]).distance.average
    assert isinstance(third, Decimal) and approx(third) == approx(Decimal(4000) / 3)


def test_figures_keep_fifty_digits():
    # §6.1: Decimal with 50 digits of precision, whatever the caller's context; rounded only when painted.
    with localcontext() as ctx:
        ctx.prec = 50
        expected = Decimal(200) / 7  # 100 km in 3.5 h
    assert summarize(example()).speed.value == expected


def test_one_ride_gives_the_same_speed_as_its_own_page():
    for sport in ("cycling", "gravel_ride", ""):
        for km, seconds in ((12.345, 2345.6), (18.125, 1800), (0, 3600), (20, 0), (None, 3600), (20, None)):
            ride = row(km, seconds, sport=sport)
            own = ride_speed(ride)
            summary = summarize([ride]).speed.value
            assert (own is None) == (summary is None), (sport, km, seconds)
            if own is not None:
                assert approx(summary) == approx(own), (sport, km, seconds)
                # D2 is about the figure people read: both screens paint it with `num:1`.
                assert number(own, decimals=1) == number(summary, decimals=1), (sport, km, seconds)
    virtual = row(30, 3600, sport="virtual_ride")
    assert approx(ride_speed(virtual)) == approx(Decimal(30))
    alone = summarize([virtual])
    assert alone.speed.value is None and alone.pace_left_out == 1


# (metres, moving seconds, painted km/h) of rides at exactly x.x5 km/h. All but the last divide into a repeating
# decimal, so dividing before multiplying lands just under the half and paints a tenth too low; 7,875 m in 30 min
# divides exactly. One decimal, half up (D30).
EXACT_HALVES = ((18125, 1800, "36,3"), (55125, 5400, "36,8"), (97625, 9000, "39,1"), (122250, 10800, "40,8"),
                (2425, 1800, "4,9"), (7875, 1800, "15,8"))


def test_one_ride_at_an_exact_half_paints_the_same_speed_as_its_own_page():
    for metres, seconds, painted in EXACT_HALVES:
        ride = row(Decimal(metres) / 1000, seconds)
        own, summary = ride_speed(ride), summarize([ride]).speed.value
        assert number(own, decimals=1) == number(summary, decimals=1) == painted, (metres, seconds)
        assert own == summary, (metres, seconds)  # an exact half: nothing is left to round before painting


def test_ride_speed_is_unknown_without_a_distance_and_a_moving_time_above_zero():
    for km, seconds in ((0, 3600), (None, 3600), (20, 0), (20, None), (0, 0), (None, None), (0, None), (None, 0)):
        assert ride_speed(row(km, seconds)) is None, (km, seconds)
    stored_zero = SimpleNamespace(distance_m=Decimal("0.000"), moving_time_s=Decimal("1800.000"))
    assert ride_speed(stored_zero) is None
    assert ride_speed(SimpleNamespace(distance_m=Decimal("18125.000"), moving_time_s=Decimal("0.000"))) is None


def test_pace_leaves_out_virtual_and_e_bike_and_says_how_many():
    left_out = [row(60, 3600, 2000, sport="virtual_ride"), row(5, 3600, 3000, sport="indoor_cycling"),
                row(45, 3600, 2500, sport="e_bike_ride"), row(150, 3600, 4000, sport="e_mountain_bike_ride")]
    summary = summarize(example() + left_out)
    assert approx(summary.speed.value) == approx(Decimal(100) / Decimal("3.5"))
    assert summary.climb_percent.value == Decimal("1.4") and summary.climb_per_hour.value == Decimal(400)
    assert summary.speed.rides == summary.climb_percent.rides == summary.climb_per_hour.rides == 2
    assert summary.pace_left_out == 4 and summary.rides == 6
    # They still count in the per-ride figures.
    assert summary.distance.ride is left_out[3] and summary.distance.rides == 6
    assert summary.elevation.maximum == Decimal(4000)
    assert summary.moving_time.average == Decimal(1800 + 10800 + 4 * 3600) / 6
    # One at a time: each of the four is out; any other modality, blank or unknown, is in.
    for ride in left_out:
        assert summarize(example() + [ride]).speed.rides == 2, ride.sport_type
    for sport in ("", "cycling", "gravel_ride", "mountain_bike_ride", "commuting", "paseo"):
        alone = summarize([row(30, 3600, 300, sport=sport)])
        assert (alone.speed.value, alone.pace_left_out) == (Decimal(30), 0), sport
        assert alone.climb_percent.value == Decimal(1) and alone.climb_per_hour.value == Decimal(300), sport
    none = summarize([row(30, 3600, 300, sport=None)])
    assert none.speed.value == Decimal(30) and none.pace_left_out == 0


def test_pace_modality_is_matched_like_a_usage_profile():
    # sports.profile_covers strips and lowercases a stored modality; so does «Ritmo».
    summary = summarize(example() + [row(60, 3600, 2000, sport=" Virtual_Ride "), row(45, 3600, 0, sport="E_BIKE_RIDE")])
    assert summary.pace_left_out == 2 and summary.speed.rides == 2


def test_the_left_out_modalities_are_garage_cycling_keys():
    assert PACE_LEFT_OUT == {"virtual_ride", "indoor_cycling", "e_bike_ride", "e_mountain_bike_ride"}
    assert PACE_LEFT_OUT <= CYCLING_KEYS


# --- statistics(): the period, the piece and who carries a summary (D1, D28) ---

def test_report_summary_covers_its_period_only(data):
    start, end = at(3), at(5)
    for instant, km in ((start - timedelta(seconds=1), 1), (start, 2), (at(4), 4), (end, 8)):
        create_manual_ride(data.owner, started_at=instant, bike=data.bike, distance_m=Decimal(km * 1000))
    Ride.objects.create(owner=data.owner, started_at=None, bike=data.bike, distance_m=Decimal(16000))
    create_manual_ride(data.other, started_at=at(4), distance_m=Decimal(32000))
    summary = statistics(data.owner, started_from=start, started_to=end).summary
    assert summary.rides == 2 and summary.distance.rides == 2
    assert summary.distance.average * 2 == Decimal(6000) and summary.distance.maximum == Decimal(4000)
    everything = statistics(data.owner, started_to=end + timedelta(microseconds=1)).summary
    assert everything.rides == 4 and everything.distance.average * 4 == Decimal(15000)


def test_report_summary_reads_the_modality_of_each_ride(data):
    create_manual_ride(data.owner, started_at=at(2), bike=data.bike, sport_type="cycling", distance_m=Decimal(10000),
                       moving_time_s=Decimal(1800))
    create_manual_ride(data.owner, started_at=at(3), bike=data.bike, sport_type="virtual_ride", distance_m=Decimal(90000),
                       moving_time_s=Decimal(1800))
    summary = statistics(data.owner, started_to=at(4)).summary
    assert summary.speed.value == Decimal(20) and summary.pace_left_out == 1
    assert summary.distance.maximum == Decimal(90000)


def test_one_stored_ride_paints_the_same_speed_in_the_report_as_on_its_own_page(data):
    # D2 with the stored columns (three decimals): 18,125 m in 30 min is exactly 36.25 km/h, «36,3» on both screens.
    created = create_manual_ride(data.owner, started_at=at(2), bike=data.bike, sport_type="cycling",
                                 distance_m=Decimal(18125), moving_time_s=Decimal(1800))
    stored = Ride.objects.get(pk=created.pk)
    summary = statistics(data.owner, started_to=at(3)).summary
    assert summary.speed.rides == 1
    assert number(ride_speed(stored), decimals=1) == number(summary.speed.value, decimals=1) == "36,3"


def test_report_summary_counts_rides_with_or_without_a_bike(data):
    # D1: the period is every ride with a known start, with or without a bike (the set of spec §6.1).
    create_manual_ride(data.owner, started_at=at(2), bike=data.bike, distance_m=Decimal(10000),
                       moving_time_s=Decimal(1800), elevation_gain_m=Decimal(500))
    no_bike = create_manual_ride(data.owner, started_at=at(3), bike=None, distance_m=Decimal(90000),
                                 moving_time_s=Decimal(10800), elevation_gain_m=Decimal(900))
    assert no_bike.bike_id is None
    report = statistics(data.owner, started_to=at(4))
    assert report.unknown_bike_rides == 1
    summary = report.summary
    assert summary.rides == 2 and summary.distance.rides == 2
    assert summary.distance.maximum == Decimal(90000) and summary.distance.ride.pk == no_bike.pk
    assert summary.speed.rides == 2 and approx(summary.speed.value) == approx(Decimal(100) / Decimal("3.5"))
    assert summary.climb_percent.value == Decimal("1.4") and summary.climb_per_hour.value == Decimal(400)


def test_piece_summary_counts_only_rides_while_mounted(data):
    gravel, road = data.bike, create_inventory(data.owner, Bike, name="road")
    create_installation(data.owner, item=data.item, bike=gravel, started_at=at(1), ended_at=at(5), slot="chain")
    create_installation(data.owner, item=data.item, bike=road, started_at=at(5), ended_at=None, slot="chain")

    def ride(day, bike, km, **values):
        return create_manual_ride(data.owner, started_at=at(day), bike=bike, distance_m=Decimal(km * 1000),
                                  moving_time_s=Decimal(3600), **values)
    on_gravel = ride(2, gravel, 20)
    ride(3, road, 400)       # on the road bike before the chain was moved there
    ride(6, gravel, 800)     # on the gravel bike after the chain left it
    on_road = ride(7, road, 50)
    ride(8, road, 20, sport_type="virtual_ride")
    excluded = ride(9, road, 900)
    set_usage_override(data.owner, ride=excluded, item=data.item, action="exclude")
    rebuild_usage(data.owner)
    [target] = statistics(data.owner, item=data.item, started_to=at(10)).rows
    summary = target.summary
    assert summary.rides == 3 and summary.distance.rides == 3
    assert summary.distance.average == Decimal(30000)
    # The ride of the maximum is the Ride itself, joined from its usage row.
    assert summary.distance.ride.pk == on_road.pk and isinstance(summary.distance.ride, Ride)
    assert summary.pace_left_out == 1 and summary.speed.rides == 2  # the modality comes from the ride
    assert summary.speed.value == Decimal(35)  # (20 + 50) km in 2 h
    filtered = statistics(data.owner, item=data.item, bike=gravel, started_to=at(10)).rows[0].summary
    assert filtered.rides == 1 and filtered.distance.ride.pk == on_gravel.pk


def test_only_the_item_filter_carries_a_target_summary(data):
    create_installation(data.owner, item=data.item, bike=data.bike, started_at=at(1), ended_at=None, slot="chain")
    create_manual_ride(data.owner, started_at=at(2), bike=data.bike, distance_m=Decimal(10000), moving_time_s=Decimal(1800))
    rebuild_usage(data.owner)
    [target] = statistics(data.owner, item=data.item, started_to=at(3)).rows
    assert target.summary is not None and target.summary.rides == 1
    for filters in ({}, {"bike": data.bike}, {"category": data.item.category}):
        report = statistics(data.owner, started_to=at(3), **filters)
        assert report.rows and all(row.summary is None for row in report.rows), filters
        assert report.summary is not None and report.summary.rides == 1, filters


def test_piece_without_calculated_usage_has_no_summary(data):
    facts(data, at(2), distance="10000", moving="1800")
    [stale] = statistics(data.owner, item=data.item, started_to=at(3)).rows
    assert stale.summary is None and stale.observed[0].value is None
    initialized(data)
    [current] = statistics(data.owner, item=data.item, started_to=at(3)).rows
    assert current.summary is not None and current.summary.distance.maximum == Decimal(10000)


# --- Guard: no query more, and constant as rides and usage rows grow (D28) ---

def test_statistics_with_the_summary_keeps_its_query_budget(data):
    create_installation(data.owner, item=data.item, bike=data.bike, started_at=at(1), ended_at=None, slot="chain")
    for number in range(15):
        create_inventory(data.owner, Item, category=data.item.category, name=f"Extra {number}")

    def rides(first, how_many):
        for day in range(first, first + how_many):
            create_manual_ride(data.owner, started_at=at(day), bike=data.bike, sport_type="cycling",
                               distance_m=Decimal(10000), moving_time_s=Decimal(1800), elevation_gain_m=Decimal(100))
        rebuild_usage(data.owner)

    def measured():
        counts = []
        for filters in ({}, {"item": data.item}):
            with CaptureQueriesContext(connection) as queries:
                report = statistics(data.owner, started_to=at(28), **filters)
            assert report.summary.rides > 0
            counts.append(len(queries))
        return counts, report

    rides(2, 2)
    measured()
    before, _ = measured()
    rides(4, 20)
    after, report = measured()
    assert after == before, (before, after)
    assert report.rows[0].summary.rides == 22
    with CaptureQueriesContext(connection) as queries:
        full = statistics(data.owner, started_to=at(28))
    assert len(full.rows) == 17 and len(queries) <= 14


# --- B12: sensors, power and energy (D7, D10, D33, §6.1) ---

HOUR = 3600


def sensed(hours=None, *, sport="cycling", day=1, pk=None, **values):
    """A ride of `hours` moving hours (None: unknown), with no distance, and only the given sensor, power or energy values."""
    return row(None, None if hours is None else hours * HOUR, sport=sport, day=day, pk=pk, **values)


def figure(summary, name):
    """(value, rides, estimated) of one figure of the period."""
    value = getattr(summary, name)
    return value.value, value.rides, value.estimated


WEIGHTED = ("heart_rate", "cadence", "temperature", "power")
MAXIMA = ("max_speed", "max_heart_rate", "max_power")


def test_heart_rate_is_time_weighted():
    summary = summarize([sensed(1, average_heart_rate_bpm=120), sensed(3, average_heart_rate_bpm=160)])
    # (120 × 1 h + 160 × 3 h) / 4 h; the simple mean of the two rides would be 140.
    assert figure(summary, "heart_rate") == (Decimal(150), 2, 0)
    assert isinstance(summary.heart_rate.value, Decimal)


def test_cadence_temperature_and_average_power_are_time_weighted_too():
    summary = summarize([sensed(1, average_cadence_rpm=60, average_temperature_c=10, average_power_w=100),
                         sensed(3, average_cadence_rpm=100, average_temperature_c=2, average_power_w=200)])
    assert figure(summary, "cadence") == (Decimal(90), 2, 0)  # the simple mean: 80
    assert figure(summary, "temperature") == (Decimal(4), 2, 0)  # the simple mean: 6
    assert figure(summary, "power") == (Decimal(175), 2, 0)  # the simple mean: 150
    # 50 digits, never a float: means that no binary float holds, so a float on the way would change them.
    with localcontext() as ctx:
        ctx.prec = 50
        thirds = Decimal(422) / 3  # 140 for 1 h and 141 for 2 h: 140.666…
        fractional = Decimal("762412.56") / Decimal("5400.8")  # 140.1 for 1,800.5 s and 141.7 for 3,600.3 s
    assert summarize([sensed(1, average_heart_rate_bpm=140), sensed(2, average_heart_rate_bpm=141)]).heart_rate.value == thirds
    assert summarize([row(None, "1800.5", average_heart_rate_bpm="140.1"),
                      row(None, "3600.3", average_heart_rate_bpm="141.7")]).heart_rate.value == fractional


def test_a_weighted_mean_half_way_is_painted_half_up():
    # 0.1 °C and 0.2 °C for 1 h each: exactly 0.15, which D30 paints «0,2»; through a float it is 0.1499… and «0,1».
    temperature = summarize([sensed(1, average_temperature_c="0.1"), sensed(1, average_temperature_c="0.2")]).temperature
    assert (temperature.value, temperature.rides, temperature.estimated) == (Decimal("0.15"), 2, 0)
    assert number(temperature.value, decimals=1) == "0,2"


def test_rides_without_sensor_or_time_do_not_count_and_coverage_says_so():
    rides = [sensed(1, average_heart_rate_bpm=120, average_cadence_rpm=80, average_temperature_c=10, average_power_w=150),
             sensed(3, average_heart_rate_bpm=160),
             # Without a moving time a weighted figure has nothing to weigh: these never enter, not even their estimate.
             sensed(0, average_heart_rate_bpm=200, average_cadence_rpm=120, average_temperature_c=30, average_power_w=400,
                    estimated_average_power_w=50),
             sensed(None, average_heart_rate_bpm=200, average_cadence_rpm=120, average_temperature_c=30,
                    estimated_average_power_w=400),
             sensed(2)]  # with time and no sensor at all
    summary = summarize(rides)
    assert summary.rides == 5
    assert figure(summary, "heart_rate") == (Decimal(150), 2, 0)
    assert figure(summary, "cadence") == (Decimal(80), 1, 0)
    assert figure(summary, "temperature") == (Decimal(10), 1, 0)
    assert figure(summary, "power") == (Decimal(150), 1, 0)
    # Maxima and the energy need no time: a ride without one still has its top pulse and its kJ.
    timeless = summarize([sensed(0, max_heart_rate_bpm=190, max_speed_mps=10, max_power_w=900, energy_kj=300,
                                 weighted_power_w=250),
                          sensed(None, max_heart_rate_bpm=170, estimated_energy_kj=200), sensed(1, average_heart_rate_bpm=100)])
    assert figure(timeless, "max_heart_rate") == (Decimal(190), 2, 0)
    assert figure(timeless, "max_speed") == (Decimal(36), 1, 0)
    assert figure(timeless, "max_power") == (Decimal(900), 1, 0)
    assert figure(timeless, "energy_total") == (Decimal(500), 2, 1)
    assert (timeless.energy.rides, timeless.normalized_power.rides) == (2, 1)
    assert figure(timeless, "heart_rate") == (Decimal(100), 1, 0)


def test_no_sensor_is_unknown_not_zero():
    # D6: a figure no ride of the set has is None, in 0 rides; never 0.
    for rides in ([], [sensed(2)], [row(30, 3600, 300)], [row(None, None, None)],
                  [sensed(0, average_heart_rate_bpm=150, average_cadence_rpm=90, average_temperature_c=12, average_power_w=200)]):
        summary = summarize(rides)
        for name in (*WEIGHTED, *MAXIMA, "energy_total"):
            assert figure(summary, name) == (None, 0, 0), (name, rides)
        for per_ride in (summary.energy, summary.normalized_power):
            assert (per_ride.average, per_ride.maximum, per_ride.ride, per_ride.rides, per_ride.estimated,
                    per_ride.maximum_estimated) == (None, None, None, 0, 0, False), rides


def test_maxima_of_speed_heart_rate_and_power():
    rides = [sensed(1, max_speed_mps=15, max_heart_rate_bpm=178, max_power_w=600),
             sensed(2, max_speed_mps=19, max_heart_rate_bpm=185, max_power_w=812),
             sensed(1, sport="", max_speed_mps="12.5"),  # a blank modality is in «Ritmo»
             sensed(None, max_heart_rate_bpm=170)]
    summary = summarize(rides)
    assert figure(summary, "max_speed") == (Decimal("68.4"), 3, 0)  # 19 m/s in km/h
    assert figure(summary, "max_heart_rate") == (Decimal(185), 3, 0)
    assert figure(summary, "max_power") == (Decimal(812), 2, 0)
    # D1: the top speed is a figure of «Ritmo», so a virtual or e-bike ride's does not count; its pulse and power do.
    fast = [sensed(1, sport=sport, max_speed_mps=30, max_heart_rate_bpm=199, max_power_w=1500) for sport in sorted(PACE_LEFT_OUT)]
    mixed = summarize(rides + fast)
    assert figure(mixed, "max_speed") == (Decimal("68.4"), 3, 0)
    assert figure(mixed, "max_heart_rate") == (Decimal(199), 7, 0)
    assert figure(mixed, "max_power") == (Decimal(1500), 6, 0)
    for ride in fast:
        alone = summarize([ride])
        assert figure(alone, "max_speed") == (None, 0, 0), ride.sport_type
        assert alone.max_heart_rate.value == Decimal(199) and alone.max_power.value == Decimal(1500)
    # 150 km/h exactly as stored: no float on the way.
    assert summarize([sensed(1, max_speed_mps="41.667")]).max_speed.value == Decimal("150.0012")
    # A known 0 is a maximum (a hand correction; Strava's 0 is read as unknown, D8); unknown is not.
    zero = summarize([sensed(1, max_speed_mps=0, max_heart_rate_bpm=0, max_power_w=0), sensed(1)])
    for name in MAXIMA:
        assert figure(zero, name) == (0, 1, 0), name


def test_sensors_and_power_count_every_modality():
    # D1: only «Ritmo» leaves virtual and e-bike rides out; pulse, cadence, temperature, power and energy count them all.
    rides = [sensed(1, sport=sport, average_heart_rate_bpm=140, average_cadence_rpm=85, average_temperature_c=18,
                    average_power_w=200, energy_kj=720, weighted_power_w=210) for sport in sorted(PACE_LEFT_OUT)]
    summary = summarize(rides + [sensed(1, average_heart_rate_bpm=140)])
    assert summary.pace_left_out == 4
    assert figure(summary, "heart_rate") == (Decimal(140), 5, 0)
    assert (figure(summary, "cadence"), figure(summary, "temperature"), figure(summary, "power")) == (
        (Decimal(85), 4, 0), (Decimal(18), 4, 0), (Decimal(200), 4, 0))
    assert figure(summary, "energy_total") == (Decimal(2880), 4, 0)
    assert summary.energy.rides == summary.normalized_power.rides == 4


def test_a_negative_average_temperature():
    summary = summarize([sensed(3, average_temperature_c=-6), sensed(1, average_temperature_c=2)])
    assert figure(summary, "temperature") == (Decimal(-4), 2, 0)  # the simple mean: -2
    assert summarize([sensed(2, average_temperature_c="-3.5")]).temperature.value == Decimal("-3.5")
    # 0 °C is a reading (D8), and a cold ride and a warm one may cancel out to 0 without becoming unknown.
    assert figure(summarize([sensed(1, average_temperature_c=0)]), "temperature") == (0, 1, 0)
    assert figure(summarize([sensed(1, average_temperature_c=-5), sensed(1, average_temperature_c=5)]), "temperature") == (0, 2, 0)


def test_measured_power_wins_per_ride_and_estimated_marks_the_figure():
    measured = sensed(1, average_power_w=200)
    estimated = sensed(1, estimated_average_power_w=100)
    both = sensed(1, average_power_w=300, estimated_average_power_w=50)  # measured (a FIT) and Strava's estimate: the measured
    assert figure(summarize([measured, estimated, both]), "power") == (Decimal(200), 3, 1)  # «≈», estimated in 1 of 3
    # No mixture, no «≈»; all estimated, every ride is.
    assert figure(summarize([measured, both]), "power") == (Decimal(250), 2, 0)
    assert figure(summarize([estimated, sensed(3, estimated_average_power_w=200)]), "power") == (Decimal(175), 2, 2)
    # A known measured 0 is the measured value (§6.1: «with the value» is not null), not a gap for the estimate.
    assert figure(summarize([sensed(1, average_power_w=0, estimated_average_power_w=180)]), "power") == (0, 1, 0)
    # The energy follows the same rule, ride by ride.
    energy = summarize([sensed(1, energy_kj=800, estimated_energy_kj=300), sensed(1, estimated_energy_kj=500), sensed(1, energy_kj=0)])
    assert figure(energy, "energy_total") == (Decimal(1300), 3, 1)
    assert (energy.energy.maximum, energy.energy.maximum_estimated) == (Decimal(800), False)


def test_max_and_normalized_power_only_measured():
    strong_estimate = sensed(1, estimated_average_power_w=900, estimated_energy_kj=3000, day=2)
    measured = sensed(1, average_power_w=180, max_power_w=812, weighted_power_w=210, day=3)
    summary = summarize([strong_estimate, measured])
    assert figure(summary, "max_power") == (Decimal(812), 1, 0)
    normalized = summary.normalized_power
    assert (normalized.average, normalized.maximum, normalized.ride, normalized.rides, normalized.estimated,
            normalized.maximum_estimated) == (Decimal(210), Decimal(210), measured, 1, 0, False)
    alone = summarize([strong_estimate])
    assert figure(alone, "max_power") == (None, 0, 0)
    assert (alone.normalized_power.average, alone.normalized_power.maximum, alone.normalized_power.rides) == (None, None, 0)
    assert figure(alone, "power") == (Decimal(900), 1, 1)  # the estimate does count in the average power (D10)


def test_normalized_power_is_per_ride_not_a_period_figure():
    first, second = sensed(1, weighted_power_w=200, day=3), sensed(3, weighted_power_w=300, day=4)
    summary = summarize([first, second])
    normalized = summary.normalized_power
    # The mean of the rides that have it, not weighted by time (that would be 275), and the highest with its ride.
    assert (normalized.average, normalized.maximum, normalized.ride, normalized.rides) == (Decimal(250), Decimal(300), second, 2)
    # No figure of the period comes from it: with only normalized power and time, every figure of the period is unknown.
    figures = [getattr(summary, field.name) for field in fields(summary) if isinstance(getattr(summary, field.name), Figure)]
    assert len(figures) >= 12 and all(value.value is None for value in figures), figures


def test_energy_total_average_and_maximum_marks():
    measured, estimated, without = sensed(1, energy_kj=1000, day=2), sensed(1, estimated_energy_kj=500, day=3), sensed(1, day=4)
    summary = summarize([measured, estimated, without])
    assert summary.rides == 3
    assert figure(summary, "energy_total") == (Decimal(1500), 2, 1)  # «≈ 1.500», in 2 of 3: a minimum (D33)
    energy = summary.energy
    assert (energy.average, energy.rides, energy.estimated) == (Decimal(750), 2, 1)  # «≈ 750»: an estimate enters (D10)
    assert (energy.maximum, energy.ride, energy.maximum_estimated) == (Decimal(1000), measured, False)  # its ride's is measured
    big = sensed(1, estimated_energy_kj=1200, day=5)
    marked = summarize([measured, estimated, big]).energy
    assert (marked.maximum, marked.ride, marked.maximum_estimated, marked.estimated) == (Decimal(1200), big, True, 2)
    plain = summarize([measured, sensed(1, energy_kj=400)])
    assert figure(plain, "energy_total") == (Decimal(1400), 2, 0)
    assert (plain.energy.average, plain.energy.estimated, plain.energy.maximum_estimated) == (Decimal(700), 0, False)
    everything = summarize([estimated, big])
    assert figure(everything, "energy_total") == (Decimal(1700), 2, 2)
    assert (everything.energy.estimated, everything.energy.maximum_estimated) == (2, True)


def test_per_ride_means_of_energy_and_normalized_power_keep_fifty_digits():
    # §6.1: 301 kJ / 3 and 602 W / 3 have more digits than a float holds; a float on the way would change them.
    with localcontext() as ctx:
        ctx.prec = 50
        energy, normalized = Decimal(301) / 3, Decimal(602) / 3
    summary = summarize([sensed(1, energy_kj=100, weighted_power_w=200), sensed(1, estimated_energy_kj=100, weighted_power_w=201),
                         sensed(1, energy_kj=101, weighted_power_w=201)])
    assert (summary.energy.average, summary.energy.estimated) == (energy, 1)
    assert summary.normalized_power.average == normalized


def test_ties_of_energy_and_normalized_power_go_to_the_earliest_and_keep_its_mark():
    # D5: on a tie, the earliest start and then the lowest id; the «≈» of the maximum is its own ride's.
    early_estimate, late_measure = sensed(1, estimated_energy_kj=1000, day=3), sensed(1, energy_kj=1000, day=4)
    for rides in ([late_measure, early_estimate], [early_estimate, late_measure]):
        energy = summarize(rides).energy
        assert (energy.ride, energy.maximum_estimated) == (early_estimate, True)
    early_measure, late_estimate = sensed(1, energy_kj=1000, day=3), sensed(1, estimated_energy_kj=1000, day=4)
    for rides in ([late_estimate, early_measure], [early_measure, late_estimate]):
        energy = summarize(rides).energy
        assert (energy.ride, energy.maximum_estimated, energy.estimated) == (early_measure, False, 1)
    second, first = sensed(1, weighted_power_w=250, day=8, pk=7), sensed(1, weighted_power_w=250, day=8, pk=3)
    assert summarize([second, first]).normalized_power.ride is first
    assert summarize([first, second]).normalized_power.ride is first


# --- B12 with stored rides: the report, a piece and a bike (D28) ---

def sensor_ride(owner, day, bike, hours, **values):
    """A manual ride of `hours` moving hours and 30 km an hour, with the given measured values (Decimal)."""
    return create_manual_ride(owner, started_at=at(day), bike=bike, distance_m=Decimal(30000 * hours),
                              moving_time_s=Decimal(HOUR * hours), **{name: Decimal(str(value)) for name, value in values.items()})


def estimate(ride, **values):
    """Strava's estimates on a stored ride (reading them from Strava is B11's, tested apart)."""
    Ride.objects.filter(pk=ride.pk).update(**{name: Decimal(str(value)) for name, value in values.items()})


def test_report_summary_reads_the_sensors_power_and_estimates_of_its_rides(data):
    first = sensor_ride(data.owner, 2, data.bike, 1, max_speed_mps="15.2", average_heart_rate_bpm=120, max_heart_rate_bpm=170,
                        average_cadence_rpm=80, average_temperature_c=-2, average_power_w=200, max_power_w=700,
                        weighted_power_w=220, energy_kj=720)
    second = sensor_ride(data.owner, 3, None, 3, average_heart_rate_bpm=160, max_heart_rate_bpm=185, average_temperature_c=2)
    estimate(second, estimated_average_power_w=100, estimated_energy_kj=1080)
    sensor_ride(data.owner, 5, data.bike, 1, average_heart_rate_bpm=60, max_heart_rate_bpm=200, max_speed_mps=40)  # after the period
    sensor_ride(data.other, 3, None, 1, average_heart_rate_bpm=60, max_heart_rate_bpm=200, max_speed_mps=40, energy_kj=5000)
    summary = statistics(data.owner, started_to=at(4)).summary
    assert summary.rides == 2
    assert figure(summary, "max_speed") == (Decimal("54.72"), 1, 0)
    assert figure(summary, "heart_rate") == (Decimal(150), 2, 0)
    assert figure(summary, "max_heart_rate") == (Decimal(185), 2, 0)
    assert figure(summary, "cadence") == (Decimal(80), 1, 0)
    assert figure(summary, "temperature") == (Decimal(1), 2, 0)
    assert figure(summary, "power") == (Decimal(125), 2, 1)  # (200 × 1 h + ≈ 100 × 3 h) / 4 h
    assert figure(summary, "max_power") == (Decimal(700), 1, 0)
    assert figure(summary, "energy_total") == (Decimal(1800), 2, 1)
    assert (summary.energy.maximum, summary.energy.ride.pk, summary.energy.maximum_estimated) == (Decimal(1080), second.pk, True)
    assert (summary.normalized_power.average, summary.normalized_power.ride.pk) == (Decimal(220), first.pk)


def test_piece_sensors_come_from_its_rides_only(data):
    gravel, road = data.bike, create_inventory(data.owner, Bike, name="road")
    other_piece = create_inventory(data.owner, Item, category=data.item.category, name="other chain")
    create_installation(data.owner, item=data.item, bike=gravel, started_at=at(1), ended_at=at(5), slot="chain")
    create_installation(data.owner, item=data.item, bike=road, started_at=at(5), ended_at=None, slot="chain")
    create_installation(data.owner, item=other_piece, bike=road, started_at=at(1), ended_at=at(5), slot="chain")
    on_gravel = sensor_ride(data.owner, 2, gravel, 1, average_heart_rate_bpm=120, max_heart_rate_bpm=170, energy_kj=600,
                            weighted_power_w=200)
    sensor_ride(data.owner, 3, road, 1, average_heart_rate_bpm=200, max_heart_rate_bpm=199, energy_kj=9000,
                weighted_power_w=400)  # the other piece's, before this one came to the road bike
    sensor_ride(data.owner, 6, gravel, 1, average_heart_rate_bpm=200, max_heart_rate_bpm=199, energy_kj=9000)  # after it left
    on_road = sensor_ride(data.owner, 7, road, 3, average_heart_rate_bpm=160, max_heart_rate_bpm=180, weighted_power_w=300)
    estimate(on_road, estimated_energy_kj=1500)
    excluded = sensor_ride(data.owner, 9, road, 1, average_heart_rate_bpm=200, max_heart_rate_bpm=199, energy_kj=9000)
    set_usage_override(data.owner, ride=excluded, item=data.item, action="exclude")
    rebuild_usage(data.owner)
    summary = statistics(data.owner, item=data.item, started_to=at(10)).rows[0].summary
    assert summary.rides == 2
    assert figure(summary, "heart_rate") == (Decimal(150), 2, 0)
    assert figure(summary, "max_heart_rate") == (Decimal(180), 2, 0)
    assert figure(summary, "energy_total") == (Decimal(2100), 2, 1)
    assert (summary.energy.maximum, summary.energy.ride.pk, summary.energy.maximum_estimated) == (Decimal(1500), on_road.pk, True)
    normalized = summary.normalized_power
    assert (normalized.average, normalized.maximum, normalized.ride.pk) == (Decimal(250), Decimal(300), on_road.pk)
    other = statistics(data.owner, item=other_piece, started_to=at(10)).rows[0].summary
    assert figure(other, "heart_rate") == (Decimal(200), 1, 0) and other.normalized_power.maximum == Decimal(400)
    filtered = statistics(data.owner, item=data.item, bike=gravel, started_to=at(10)).rows[0].summary
    assert figure(filtered, "heart_rate") == (Decimal(120), 1, 0) and filtered.energy.ride.pk == on_gravel.pk


def test_bike_summary_has_the_sensors_of_its_own_rides(data, client):
    road = create_inventory(data.owner, Bike, name="road")
    sensor_ride(data.owner, 2, data.bike, 1, average_heart_rate_bpm=120, max_speed_mps=10, max_power_w=500, weighted_power_w=200)
    own = sensor_ride(data.owner, 3, data.bike, 3, average_heart_rate_bpm=160, average_temperature_c=-1, max_power_w=700)
    estimate(own, estimated_average_power_w=150, estimated_energy_kj=1620)
    sensor_ride(data.owner, 4, road, 1, average_heart_rate_bpm=60, max_speed_mps=40, max_power_w=1500, energy_kj=9000)
    sensor_ride(data.owner, 5, None, 1, average_heart_rate_bpm=60, max_speed_mps=40, max_power_w=1500, energy_kj=9000)
    client.force_login(data.owner)
    response = client.get(reverse("garage:bike-detail", args=[data.bike.pk]))
    assert response.status_code == 200
    summary = response.context["summary"]
    assert summary.rides == 2
    assert figure(summary, "heart_rate") == (Decimal(150), 2, 0)
    assert figure(summary, "max_speed") == (Decimal(36), 1, 0)
    assert figure(summary, "temperature") == (Decimal(-1), 1, 0)
    assert figure(summary, "power") == (Decimal(150), 1, 1)
    assert figure(summary, "max_power") == (Decimal(700), 2, 0)
    assert figure(summary, "energy_total") == (Decimal(1620), 1, 1)
    assert summary.normalized_power.maximum == Decimal(200)


# --- B12 guards: the same queries, constant as rides with every new field grow (D28, §6.8) ---

EVERY_VALUE = {"max_speed_mps": "12.5", "average_heart_rate_bpm": 140, "max_heart_rate_bpm": 175, "average_cadence_rpm": 85,
               "average_temperature_c": "-1.5", "average_power_w": 190, "max_power_w": 650, "weighted_power_w": 205, "energy_kj": 680}


def test_sensors_keep_every_query_budget_constant(data, client):
    create_installation(data.owner, item=data.item, bike=data.bike, started_at=at(1), ended_at=None, slot="chain")
    for number in range(15):
        create_inventory(data.owner, Item, category=data.item.category, name=f"Extra {number}")
    client.force_login(data.owner)

    def rides(first, how_many):
        for day in range(first, first + how_many):
            ride = sensor_ride(data.owner, day, data.bike, 1, **EVERY_VALUE)
            if day % 2:  # no power meter: Strava's estimates instead of the measured power and energy
                Ride.objects.filter(pk=ride.pk).update(average_power_w=None, energy_kj=None, max_power_w=None, weighted_power_w=None,
                                                       estimated_average_power_w=Decimal(150), estimated_energy_kj=Decimal(540))
        rebuild_usage(data.owner)

    def measured():
        counts = {}
        for name, filters in (("all", {}), ("item", {"item": data.item})):
            with CaptureQueriesContext(connection) as queries:
                report = statistics(data.owner, started_to=at(28), **filters)
            assert report.summary.heart_rate.value == Decimal(140)
            counts[name] = len(queries)
        for name, route, target in (("bike", "garage:bike-detail", data.bike), ("piece", "garage:item-detail", data.item)):
            with CaptureQueriesContext(connection) as queries:
                response = client.get(reverse(route, args=[target.pk]))
            assert response.status_code == 200 and response.context["summary"].heart_rate.value == Decimal(140), name
            counts[name] = len(queries)
        return counts, report

    rides(2, 2)
    measured()
    before, _ = measured()
    rides(4, 20)
    after, report = measured()
    assert after == before, (before, after)
    assert report.rows[0].summary.rides == 22 and figure(report.rows[0].summary, "power") == (Decimal(170), 22, 11)
    assert after["bike"] <= 34 and after["piece"] <= 47, after
    with CaptureQueriesContext(connection) as queries:
        full = statistics(data.owner, started_to=at(28))
    assert len(full.rows) == 17 and len(queries) <= 14


def test_statistics_over_300_rides_and_20_pieces_reads_the_sensors_in_the_same_queries(usage):
    # As tests_usage_query_budget.py: synthetic bulk rows standing for data already stored, no real content.
    items = Item.objects.bulk_create([Item(owner=usage.owner, category=usage.helmet.category, name=f"Equipment {index}")
                                      for index in range(20)])
    profile(usage, items)
    values = {name: Decimal(str(value)) for name, value in EVERY_VALUE.items()}

    def rides(first, how_many):
        Ride.objects.bulk_create([Ride(owner=usage.owner, started_at=instant() + timedelta(minutes=index), bike=usage.bike,
                                       distance_m=Decimal(20000), moving_time_s=Decimal(HOUR), estimated_energy_kj=Decimal(500),
                                       **values) for index in range(first, first + how_many)])
        rebuild_usage(usage.owner)

    def measured():
        counts = []
        for filters in ({}, {"item": items[0]}):
            with CaptureQueriesContext(connection) as queries:
                report = statistics(usage.owner, started_to=instant(20), **filters)
            counts.append(len(queries))
        return counts, report

    rides(0, 30)
    before, _ = measured()
    rides(30, 270)
    after, report = measured()
    assert after == before and after[0] <= 14, (before, after)
    summary = report.rows[0].summary
    assert summary.rides == 300 and figure(summary, "heart_rate") == (Decimal(140), 300, 0)
    assert figure(summary, "energy_total") == (Decimal(680 * 300), 300, 0)  # the measured 680 kJ win over the estimate
