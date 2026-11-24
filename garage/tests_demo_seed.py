"""garage-051 B14: the fictitious demo data and the guard of its «complete» mode (spec D31).

The guard is a pure function of the requested database, the database of the settings and the
settings module: it runs without a database. The «complete» mode runs on a small inventory
built here with the same services as the seed, for the user demo and for another user that it
must never touch. Every value is synthetic; no test reads a demo database.

The seed is imported inside each test through a fixture, so that every test fails on its own,
for its own reason, before the change (today the import itself refuses any other database).
"""
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from hashlib import sha256

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext

from .models import ActivitySource, Bike, Ride, StravaAccount, StravaGear, WeeklyGoal
from .ride_values import ESTIMATED_METRICS, POWER_METRICS, exact_ride_value, plausible_statistic
from .services.goals import goal_of_week, set_weekly_goal
from .services.ownership import create_inventory
from .services.ride_summary import PACE_LEFT_OUT
from .services.rides import clear_manual_corrections, correct_ride, create_manual_ride, import_fit_session
from .services.weekly import current_monday
from .timezones import DEFAULT_ZONE

SETTINGS = "strava_app.settings_test"
COPY = "stravagancia_test_demo_051"
HEART_RATE = ("average_heart_rate_bpm", "max_heart_rate_bpm")
SENSORS = ("max_speed_mps", *HEART_RATE, "average_cadence_rpm", "average_temperature_c")


@pytest.fixture
def seed():
    from tools import garage_demo_seed
    return garage_demo_seed


def writes(queries):
    return [q["sql"] for q in queries if q["sql"].lstrip().split()[0].upper() in {"INSERT", "UPDATE", "DELETE"}]


# The guard (D31): a pure function, no database ---------------------------------------------

def test_complete_accepts_the_copy_of_this_task(seed):
    assert seed.refusal(complete=True, requested=COPY, configured=COPY, settings_module=SETTINGS) is None


@pytest.mark.parametrize("requested, configured", [
    ("stravagancia_test_demo_047", "stravagancia_test_demo_047"),
    ("stravagancia_test_demo_053", "stravagancia_test_demo_053"),
    ("stravagancia_test_demo", "stravagancia_test_demo"),
    ("stravagancia_test_demo_050", "stravagancia_test_demo_050"),  # any other suffix
    ("stravagancia_test_demo_0510", "stravagancia_test_demo_0510"),
    ("stravagancia_test", "stravagancia_test"),
])
def test_complete_refuses_every_other_database(seed, requested, configured):
    assert seed.refusal(complete=True, requested=requested, configured=configured, settings_module=SETTINGS)


@pytest.mark.parametrize("requested, configured", [
    (COPY, "stravagancia_test_demo_047"),  # the name asked for is not the database of the settings
    (COPY, "stravagancia_test_demo"),
    ("stravagancia_test_demo_047", COPY),
    (None, COPY),  # the name is an explicit argument
    ("", COPY),
])
def test_complete_refuses_a_name_other_than_the_settings(seed, requested, configured):
    assert seed.refusal(complete=True, requested=requested, configured=configured, settings_module=SETTINGS)


@pytest.mark.parametrize("settings_module", ["strava_app.settings", "strava_app.settings_local", "", None])
def test_complete_refuses_settings_other_than_settings_test(seed, settings_module):
    assert seed.refusal(complete=True, requested=COPY, configured=COPY, settings_module=settings_module)


def test_the_full_seed_keeps_todays_guard(seed):
    """Exactly settings_test and stravagancia_test_demo, invoked as today (no --database)."""
    assert seed.refusal(complete=False, requested=None, configured="stravagancia_test_demo", settings_module=SETTINGS) is None
    for configured in (COPY, "stravagancia_test_demo_047", "stravagancia_test_demo_053", "stravagancia_test"):
        assert seed.refusal(complete=False, requested=None, configured=configured, settings_module=SETTINGS), configured
    assert seed.refusal(complete=False, requested=None, configured="stravagancia_test_demo", settings_module="strava_app.settings")
    # --database only goes with --complete.
    assert seed.refusal(complete=False, requested="stravagancia_test_demo", configured="stravagancia_test_demo",
                        settings_module=SETTINGS)


def test_main_refuses_before_reading_any_row(seed):
    """Under pytest the settings name the test database: every mode refuses, and without database access."""
    for argv in (["--complete", "--database", COPY], ["--complete"], [], ["--database", COPY]):
        with pytest.raises(SystemExit) as refused:
            seed.main(argv)
        assert refused.value.code not in (None, 0), argv


def test_main_checks_the_guard_with_the_settings_and_dispatches(seed, monkeypatch):
    from django.conf import settings
    asked, ran = [], []
    monkeypatch.setattr(seed, "refusal", lambda **values: asked.append(values))
    monkeypatch.setattr(seed, "complete", lambda: ran.append("complete"))
    monkeypatch.setattr(seed, "seed", lambda: ran.append("seed"))
    seed.main(["--complete", "--database", COPY])
    seed.main([])
    configured = settings.DATABASES["default"]["NAME"]
    assert asked == [{"complete": True, "requested": COPY, "configured": configured, "settings_module": SETTINGS},
                     {"complete": False, "requested": None, "configured": configured, "settings_module": SETTINGS}]
    assert ran == ["complete", "seed"]


# The values of the demo story (D31), pure ----------------------------------------------------

def test_the_measures_tell_the_story_of_the_demo(seed):
    now = seed.NOW  # the instant the seed runs: «the last four months» count from it
    recent, old = now - timedelta(days=10), now - timedelta(days=200)
    for kind in ("road", "gravel", "virtual_ride", "e_bike_ride", None):
        for km in range(20, 130, 7):
            for start in (recent, old):
                measures = seed.statistics_measures(kind, Decimal(km), start)
                assert set(measures) <= set(SENSORS)
                for field, value in measures.items():  # exact as stored and inside D8's ranges
                    assert exact_ride_value(field, value) == value and plausible_statistic(field, value) == value, (field, value)
                assert "max_speed_mps" in measures and "average_temperature_c" in measures, (kind, km)
                assert ("average_cadence_rpm" in measures) == (kind in ("road", "virtual_ride")), (kind, km)
                assert (set(HEART_RATE) <= set(measures)) == (start == recent), (kind, km, start)
                if start == recent:
                    assert measures["max_heart_rate_bpm"] > measures["average_heart_rate_bpm"]


def test_the_heart_rate_monitor_came_four_months_ago(seed):
    now = seed.NOW
    assert set(HEART_RATE) <= set(seed.statistics_measures("road", Decimal(50), now - timedelta(days=119)))
    assert not set(HEART_RATE) & set(seed.statistics_measures("road", Decimal(50), now - timedelta(days=121)))


def test_the_temperature_follows_the_season(seed):
    winter = [seed.statistics_measures(kind, Decimal(km), seed.NOW.replace(year=2026, month=1, day=15, hour=8))
              ["average_temperature_c"] for kind in ("road", "gravel") for km in range(40, 100)]
    summer = [seed.statistics_measures(kind, Decimal(km), seed.NOW.replace(year=2026, month=7, day=15, hour=8))
              ["average_temperature_c"] for kind in ("road", "gravel") for km in range(40, 100)]
    assert any(value < 0 for value in winter), "some winter mornings below zero"
    assert all(value > 0 for value in summer)
    indoor = {seed.statistics_measures("virtual_ride", Decimal(km), seed.NOW.replace(month=1, day=15))
              ["average_temperature_c"] for km in range(20, 60)}
    assert all(Decimal(15) <= value <= Decimal(25) for value in indoor), "a trainer is indoors"


# The «complete» mode, on a small synthetic inventory -------------------------------------------

def inventory(seed, username):
    """Like the seed's: two bikes and manual rides (old and recent), one without a bike and one from a FIT."""
    user = get_user_model().objects.create_user(username, password="synthetic-demo-password")
    road = create_inventory(user, Bike, name="Carretera", brand="Ficticia")
    gravel = create_inventory(user, Bike, name="Gravel", brand="Ficticia")

    def ride(days, bike, km, speed, **values):
        return create_manual_ride(user, started_at=seed.ago(days), bike=bike, name=f"Salida {days}", sport_type="cycling",
                                  distance_m=Decimal(km * 1000), moving_time_s=Decimal(km * 3600 // speed), **values)

    rides = {"road": [ride(10, road, 60, 26, elevation_gain_m=Decimal(700)), ride(130, road, 51, 26)],
             "gravel": [ride(days, gravel, 45 + days, 19, elevation_gain_m=Decimal(800)) for days in (6, 12, 18)]
             + [ride(210, gravel, 70, 19)]}
    rides["no_bike"] = [create_manual_ride(user, started_at=seed.ago(5).replace(minute=12), name="Sin bici",
                                           sport_type="cycling", distance_m=Decimal(90000), moving_time_s=Decimal(13000))]
    fit, _ = import_fit_session(user, file_hash=sha256(username.encode()).hexdigest(), session_index=0, parser_version="synthetic-1",
                                observations={"started_at": seed.ago(3), "sport_type": "cycling",
                                              "distance_m": Decimal(42500), "moving_time_s": Decimal(6120)})
    rides["fit"] = [fit]
    return user, rides


def dump(owner):
    return {model.__name__: list(model.objects.filter(owner=owner).order_by("pk").values())
            for model in (Ride, ActivitySource, WeeklyGoal, Bike, StravaGear, StravaAccount)}


@pytest.mark.django_db
def test_complete_fills_only_the_demo_user_and_a_second_run_changes_nothing(seed):
    demo, rides = inventory(seed, "demo")
    other, _ = inventory(seed, "otro")
    other_before = dump(other)
    manual = [ride.pk for kind in ("road", "gravel", "no_bike") for ride in rides[kind]]

    seed.complete()

    assert dump(other) == other_before, "only the user demo is completed"
    by_pk = {ride.pk: ride for ride in Ride.objects.filter(owner=demo)}
    # Every manual ride: maximum speed and temperature; heart rate in the last four months; cadence on the road.
    for kind in ("road", "gravel", "no_bike"):
        for before in rides[kind]:
            ride = by_pk[before.pk]
            assert ride.max_speed_mps is not None and ride.average_temperature_c is not None, ride.name
            recent = ride.started_at >= seed.NOW - timedelta(days=119)
            assert (ride.average_heart_rate_bpm is not None and ride.max_heart_rate_bpm is not None) == recent, ride.name
            assert (ride.average_cadence_rpm is not None) == (kind == "road"), ride.name
    fit = by_pk[rides["fit"][0].pk]
    assert [getattr(fit, field) for field in SENSORS] == [None] * len(SENSORS), "a ride from a file is not a manual ride"

    # A few rides that «Ritmo» leaves out: a trainer of its own (only virtual rides) and the usual bikes.
    extra = [ride for ride in by_pk.values() if ride.pk not in manual and ride.pk != fit.pk]
    assert extra and all(ride.sport_type in PACE_LEFT_OUT for ride in extra)
    bikes = {bike.pk: bike.name for bike in Bike.objects.filter(owner=demo)}
    trainer = [ride for ride in by_pk.values() if bikes.get(ride.bike_id) == "Rodillo"]
    assert trainer and all(ride.sport_type == "virtual_ride" for ride in trainer)
    assert any(ride.sport_type == "virtual_ride" and bikes[ride.bike_id] == "Carretera" for ride in extra)
    assert any(ride.sport_type == "e_bike_ride" and bikes[ride.bike_id] == "Gravel" for ride in extra)
    assert all(ride.max_speed_mps is not None and ride.average_temperature_c is not None for ride in extra)

    # Strava sources without a power meter, joined to the gravel rides (none created), no account nor gear saved.
    sources = list(ActivitySource.objects.filter(owner=demo, source_kind="strava"))
    gravel = {ride.pk for ride in rides["gravel"]}
    assert sources and {source.ride_id for source in sources} == gravel
    for source in sources:
        assert not source.possible_duplicate and source.withdrawn_at is None
        assert all(getattr(source, field) is not None for field in ESTIMATED_METRICS)
        assert all(getattr(source, field) is None for field in POWER_METRICS)
        ride = by_pk[source.ride_id]
        assert all(getattr(ride, field) is not None for field in ESTIMATED_METRICS), "the ride gets the estimates"
        assert ride.distance_m == Decimal(rides_distance(rides, source.ride_id)), "the manual values still win"
    assert not StravaAccount.objects.exists() and not StravaGear.objects.exists()

    # The weekly goal: 120 km from ten weeks ago, 140 from four (the step).
    def monday(weeks):  # `weeks` calendar weeks before the Monday of the week in progress, in the default zone
        return current_monday(seed.NOW, DEFAULT_ZONE) - timedelta(weeks=weeks)
    assert [(goal.valid_from, goal.distance_m) for goal in WeeklyGoal.objects.filter(owner=demo)] == [
        (monday(10), Decimal(120000)), (monday(4), Decimal(140000))]
    goals = WeeklyGoal.objects.filter(owner=demo)
    assert goal_of_week(goals, monday(30)) == Decimal(120000), "the first goal also holds backwards"
    assert goal_of_week(goals, monday(0)) == Decimal(140000)

    after = dump(demo)
    with CaptureQueriesContext(connection) as queries:
        summary = seed.complete()
    assert dump(demo) == after and not writes(queries.captured_queries), "the second run changes nothing"
    assert not any(summary.values()), summary
    assert dump(other) == other_before


def rides_distance(rides, pk):
    return next(ride.distance_m for kind in rides.values() for ride in kind if ride.pk == pk)


@pytest.mark.django_db
def test_complete_keeps_what_the_demo_already_has(seed):
    """Only the rides without those data: a heart rate, a cleared cadence or a file's cadence stay; a goal or a virtual
    ride stops its step."""
    demo, rides = inventory(seed, "demo")
    road, old_road = rides["road"]
    correct_ride(demo, road.pk, average_heart_rate_bpm=Decimal("150.5"), average_cadence_rpm=None)
    import_fit_session(demo, file_hash=sha256(b"synthetic cadence").hexdigest(), session_index=0, parser_version="synthetic-1",
                       ride_id=old_road.pk, observations={"started_at": old_road.started_at, "sport_type": "cycling",
                                                          "distance_m": old_road.distance_m, "average_cadence_rpm": Decimal(88)})
    create_manual_ride(demo, started_at=seed.ago(40), bike=Bike.objects.get(owner=demo, name="Carretera"), name="Rodillo propio",
                       sport_type="virtual_ride", distance_m=Decimal(20000), moving_time_s=Decimal(2400))
    set_weekly_goal(demo, Decimal(90000), tz=DEFAULT_ZONE)
    rides_before = Ride.objects.filter(owner=demo).count()

    seed.complete()

    road = Ride.objects.get(pk=road.pk)
    assert road.average_heart_rate_bpm == Decimal("150.5") and road.max_heart_rate_bpm is None, "the heart rate goes as a pair"
    assert road.average_cadence_rpm is None and road.manual_overrides["average_cadence_rpm"] is None
    assert road.max_speed_mps is not None and road.average_temperature_c is not None, "the rest is completed"
    old_road = Ride.objects.get(pk=old_road.pk)
    assert old_road.average_cadence_rpm == Decimal(88) and "average_cadence_rpm" not in old_road.manual_overrides
    assert old_road.max_speed_mps is not None, "a manual ride with a file is still completed"
    assert Ride.objects.filter(owner=demo).count() == rides_before, "a virtual ride is there: no extra rides"
    assert not Bike.objects.filter(owner=demo, name="Rodillo").exists()
    assert [goal.distance_m for goal in WeeklyGoal.objects.filter(owner=demo)] == [Decimal(90000)]
    assert ActivitySource.objects.filter(owner=demo, source_kind="strava").count() == len(rides["gravel"])


@pytest.mark.django_db
def test_the_goal_starts_on_the_mondays_of_the_default_zone(seed, monkeypatch):
    """Run on a Monday at 00:30 in Madrid (still Sunday in UTC): the weeks are Madrid's, as in Estadísticas."""
    monkeypatch.setattr(seed, "NOW", datetime(2026, 1, 12, 0, 30, tzinfo=DEFAULT_ZONE).astimezone(dt_timezone.utc))
    inventory(seed, "demo")
    seed.complete()
    assert [(goal.valid_from, goal.distance_m) for goal in WeeklyGoal.objects.all()] == [
        (date(2025, 11, 3), Decimal(120000)), (date(2025, 12, 15), Decimal(140000))]


@pytest.mark.django_db
@pytest.mark.parametrize("now, expected", [
    # Monday 00:30 in Madrid, summer time (CEST); ten and four weeks before were winter time (CET).
    (datetime(2026, 4, 6, 0, 30, tzinfo=DEFAULT_ZONE), [date(2026, 1, 26), date(2026, 3, 9)]),
    # Sunday 23:30 in Madrid, winter time (CET); ten and four weeks before were summer time (CEST).
    (datetime(2026, 11, 1, 23, 30, tzinfo=DEFAULT_ZONE), [date(2026, 8, 17), date(2026, 9, 28)]),
    # Midday, far from Monday midnight: the same calendar weeks.
    (datetime(2026, 4, 8, 12, 0, tzinfo=DEFAULT_ZONE), [date(2026, 1, 26), date(2026, 3, 9)]),
])
def test_the_goal_steps_are_ten_and_four_calendar_weeks_back_across_a_clock_change(seed, monkeypatch, now, expected):
    """«Desde hace diez semanas» counts Mondays of the default zone, not 70 days of 24 hours (D31)."""
    monkeypatch.setattr(seed, "NOW", now.astimezone(dt_timezone.utc))
    inventory(seed, "demo")
    seed.complete()
    assert [(goal.valid_from, goal.distance_m) for goal in WeeklyGoal.objects.all()] == [
        (expected[0], Decimal(120000)), (expected[1], Decimal(140000))]


@pytest.mark.django_db
def test_complete_reuses_a_trainer_bike_that_is_already_there(seed):
    demo, _ = inventory(seed, "demo")
    trainer = create_inventory(demo, Bike, name="Rodillo", brand="Ficticia")
    seed.complete()
    assert list(Bike.objects.filter(owner=demo, name="Rodillo")) == [trainer]
    assert Ride.objects.filter(owner=demo, bike=trainer, sport_type="virtual_ride").exists()


@pytest.mark.django_db
def test_an_activity_that_would_not_join_its_ride_changes_nothing(seed):
    """Two gravel rides a few seconds apart: Strava's join has two candidates, so the activity would be a new ride."""
    demo, rides = inventory(seed, "demo")
    twin = rides["gravel"][0]
    create_manual_ride(demo, started_at=twin.started_at + timedelta(seconds=30), bike=twin.bike_id, name="Gemela",
                       sport_type="cycling", distance_m=twin.distance_m, moving_time_s=twin.moving_time_s)
    before = dump(demo)
    with pytest.raises(SystemExit):
        seed.complete()
    assert dump(demo) == before, "all or nothing"


@pytest.mark.django_db
def test_complete_needs_the_demo_user_and_its_bikes(seed):
    with pytest.raises(SystemExit):
        seed.complete()
    user = get_user_model().objects.create_user("demo", password="synthetic-demo-password")
    create_inventory(user, Bike, name="Carretera", brand="Ficticia")
    with pytest.raises(SystemExit):
        seed.complete()
    assert not Ride.objects.exists() and not WeeklyGoal.objects.exists() and Bike.objects.count() == 1


@pytest.mark.django_db
def test_complete_refuses_cleanly_without_the_road_bike(seed):
    """Only the gravel bike: the run stops with its message, not with an error halfway, and nothing is written."""
    user = get_user_model().objects.create_user("demo", password="synthetic-demo-password")
    create_inventory(user, Bike, name="Gravel", brand="Ficticia")
    with pytest.raises(SystemExit) as refused:
        seed.complete()
    assert "nothing changed" in str(refused.value.code)
    assert not Ride.objects.exists() and not WeeklyGoal.objects.exists() and Bike.objects.count() == 1


@pytest.mark.django_db
def test_complete_never_takes_the_first_user_when_it_is_not_demo(seed):
    """Another user created first (the lowest id): only the user demo is completed, whatever the order."""
    other, _ = inventory(seed, "otro")
    other_before = dump(other)
    demo, _ = inventory(seed, "demo")
    seed.complete()
    assert dump(other) == other_before
    assert WeeklyGoal.objects.filter(owner=demo).count() == 2
    assert Ride.objects.filter(owner=demo, max_speed_mps__isnull=False).exists()


@pytest.mark.django_db
def test_the_full_seed_brings_the_new_data(seed):
    """The full seed: sensors, about fifteen Strava sources with estimates, the goal and the left-out rides."""
    seed.seed()
    demo = get_user_model().objects.get(username="demo")
    rides = list(Ride.objects.filter(owner=demo))
    assert sum(ride.average_heart_rate_bpm is not None for ride in rides) > 10
    assert all(ride.max_speed_mps is not None for ride in rides)
    assert {ride.sport_type for ride in rides} >= {"cycling", "virtual_ride", "e_bike_ride"}
    joined = set(ActivitySource.objects.filter(owner=demo, source_kind="strava").values_list("ride_id", flat=True))
    gravel = Ride.objects.filter(owner=demo, bike__name="Gravel", sport_type="cycling").order_by("-started_at")
    assert joined == {ride.pk for ride in gravel[:15]}, "the latest gravel rides, inside the usual periods"
    assert WeeklyGoal.objects.filter(owner=demo).count() == 2
    with CaptureQueriesContext(connection) as queries:
        summary = seed.complete()
    assert not writes(queries.captured_queries) and not any(summary.values()), "the full seed is already complete"
    # A ride that lost its sensors gets back from «complete» exactly what the full seed gave it.
    def sensors():
        return {ride.pk: [getattr(ride, field) for field in SENSORS]
                for ride in Ride.objects.filter(owner=demo, manual_overrides__has_key="started_at")}
    seeded = sensors()
    for pk in seeded:
        clear_manual_corrections(demo, pk, fields=list(SENSORS))
    assert [values[-1] for values in sensors().values()] == [None] * len(seeded), "no temperature left"
    assert seed.complete()["sensors"] == len(seeded)
    assert sensors() == seeded
