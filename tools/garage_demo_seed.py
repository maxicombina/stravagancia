"""Fictitious Garage demo data (no personal data, no FIT files). Dates are relative to now.

Run only against the disposable demo cluster, through its helper:

    GARAGE_TEST_PYTHON=<python> python3 tools/handoff/garage_demo_pg.py run tools/garage_demo_seed.py

Creates user demo / garage-demo with two bikes, A→B→A saddles, a chain moved
between bikes, shared helmet, shoes per bike profile, ~8 months of rides (with
climbing on all but the oldest, and power on the road rides «with a power
meter», garage-030 phase 3), one ride without a bike (pending review) and
maintenance rules in several states, one of them by climbing.
Refuses to run if the demo user already has inventory.

garage-051 (spec D31): the rides also bring maximum speed, heart rate, cadence
and temperature; a few rides on a trainer and with assistance, which «Ritmo»
leaves out; about fifteen synthetic Strava activities with the power and energy
that Strava estimates («≈»), joined to gravel rides; and a weekly goal with a
step. A demo seeded before garage-051 gets them, only for the user demo and
only what it lacks, with:

    <python of the demo copy> tools/garage_demo_seed.py --complete --database stravagancia_test_demo_051

The «complete» mode refuses any database but the one of the settings, and any
outside its closed list (COMPLETE_DATABASES). A second run changes nothing.
"""
import argparse
import os
import sys
from datetime import datetime, time, timedelta, timezone as dt_timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "strava_app.settings_test")

import django  # noqa: E402
from django.apps import apps  # noqa: E402

if not apps.ready:  # run as a script; imported (garage/tests_demo_seed.py), Django is already set up
    django.setup()

from django.conf import settings  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from garage.models import (ActivitySource, Bike, Category, Item, MaintenanceRule, Ride, ServiceEvent, ServiceType,  # noqa: E402
                           StravaAccount, WeeklyGoal)
from garage.services.goals import set_weekly_goal  # noqa: E402
from garage.services.installations import create_installation  # noqa: E402
from garage.services.lifespan import set_lifespan  # noqa: E402
from garage.services.maintenance import save_maintenance  # noqa: E402
from garage.services.ownership import _lock_owner, create_inventory  # noqa: E402
from garage.services.rides import correct_ride, create_manual_ride  # noqa: E402
from garage.services.strava_sources import rebuild_rides_locked, store_activity  # noqa: E402
from garage.services.usage import rebuild_usage  # noqa: E402
from garage.services.usage_profiles import create_profile_history  # noqa: E402
from garage.services.weekly import current_monday  # noqa: E402
from garage.timezones import DEFAULT_ZONE  # noqa: E402

SETTINGS_MODULE = "strava_app.settings_test"
SEED_DATABASE = "stravagancia_test_demo"
# garage-051 D31: «--complete» only fills this closed list, the copy of the task; never _047, _053 nor the main demo.
COMPLETE_DATABASES = frozenset({"stravagancia_test_demo_051"})


def refusal(*, complete, requested, configured, settings_module):
    """Why this run must not write to the database `configured` of the settings; None when it may. Pure.

    The full seed, as always: settings_test and exactly the main demo database, without --database. The «complete»
    mode: settings_test, and --database naming the database of the settings, which must be in COMPLETE_DATABASES.
    """
    if settings_module != SETTINGS_MODULE:
        return "Demo seed only runs with settings_test."
    if not complete:
        if requested is not None:
            return "--database only goes with --complete."
        return None if configured == SEED_DATABASE else "Demo seed only targets the demo database."
    if requested != configured:
        return "--database must name the database of the settings."
    if requested not in COMPLETE_DATABASES:
        return "--complete only targets the demo copy of garage-051."
    return None


NOW = timezone.now().replace(second=0, microsecond=0)


def ago(days, hour=8):
    return (NOW - timedelta(days=days)).replace(hour=hour, minute=0)


def ride_measures(road_bike, km, moving, old):
    """garage-030 phase 3: climbing on every ride but the oldest (so «N sin desnivel» shows), power only on the
    road rides «with a power meter» (one in three). Whole metres, watts and kJ, as a FIT or Strava would give."""
    measures = {}
    if not old:
        measures["elevation_gain_m"] = km * (12 if road_bike else 18)
    if road_bike and km % 3 == 0:
        average = Decimal(150 + int(km) % 40)
        measures.update(average_power_w=average, max_power_w=(average * Decimal("3.4")).quantize(Decimal(1)),
                        weighted_power_w=(average * Decimal("1.08")).quantize(Decimal(1)),
                        energy_kj=(average * moving / 1000).quantize(Decimal(1)))
    return measures


# garage-051 D31: a heart rate monitor since four months ago, a cadence sensor on the road bike and on the trainer,
# the temperature of a morning ride by month (some below zero) and indoors on the trainer. Exact decimals, as a
# device would give, inside the ranges of what Strava brings (ride_values.PLAUSIBLE_RANGE).
HEART_RATE_SINCE = timedelta(days=120)
HEART_RATE = ("average_heart_rate_bpm", "max_heart_rate_bpm")
MORNING_CELSIUS = {1: -1, 2: 0, 3: 3, 4: 6, 5: 10, 6: 15, 7: 19, 8: 19, 9: 14, 10: 9, 11: 4, 12: 0}
TOP_KMH = {"road": 52, "virtual_ride": 44, "e_bike_ride": 33}
CADENCE_KINDS = ("road", "virtual_ride")
# A group is added only when the ride lacks all of it: a heart rate always comes with its maximum.
SENSOR_GROUPS = (("max_speed_mps",), HEART_RATE, ("average_cadence_rpm",), ("average_temperature_c",))


def statistics_measures(kind, km, start):
    """The sensors of one ride. kind: "road", "virtual_ride", "e_bike_ride", or None for any other outdoor ride."""
    whole = int(km)
    kmh = Decimal(TOP_KMH.get(kind, 40) + whole % 15) + Decimal(whole % 10) / 10  # tenths, so «54,7 km/h» shows
    measures = {"max_speed_mps": (kmh / Decimal("3.6")).quantize(Decimal("0.001"))}
    if start >= NOW - HEART_RATE_SINCE:
        average = (112 if kind == "e_bike_ride" else 128) + whole % 19
        measures.update(average_heart_rate_bpm=Decimal(average) + Decimal("0.4"),
                        max_heart_rate_bpm=Decimal(average + 30 + whole % 11))
    if kind in CADENCE_KINDS:
        measures["average_cadence_rpm"] = Decimal(78 + whole % 14) + Decimal("0.6")
    if kind == "virtual_ride":
        measures["average_temperature_c"] = Decimal(19) + Decimal(whole % 5) / 2
    else:
        measures["average_temperature_c"] = Decimal(MORNING_CELSIUS[start.month] + whole % 11 - 5) + Decimal(whole % 2) / 2
    return measures


def _kind(ride):
    if ride.sport_type in LEFT_OUT_SPORTS:
        return ride.sport_type
    return "road" if ride.bike is not None and ride.bike.name == "Carretera" else None


def _lacking(ride, measures):
    """The groups of `measures` that the ride neither knows (from any source) nor had corrected, even to blank."""
    values = {}
    for group in SENSOR_GROUPS:
        if all(field in measures and field not in ride.manual_overrides and getattr(ride, field) is None for field in group):
            values.update({field: measures[field] for field in group})
    return values


# garage-051 D31: a few rides that «Ritmo» leaves out (D1), so that its note shows and a bike card has no «Ritmo»:
# on a trainer of its own and on the road bike, and with assistance on the gravel bike.
# (sport, bike, days ago, name, km, moving seconds, climbing metres)
LEFT_OUT_RIDES = (
    ("virtual_ride", "Rodillo", 2, "Rodillo: series", 32, 3600, 280),
    ("virtual_ride", "Rodillo", 9, "Rodillo: fondo", 45, 5400, 410),
    ("virtual_ride", "Rodillo", 23, "Rodillo: umbral", 30, 3300, 190),
    ("virtual_ride", "Carretera", 16, "Carretera en el rodillo", 28, 3300, 150),
    ("e_bike_ride", "Gravel", 4, "Paseo asistido", 38, 6300, 520),
    ("e_bike_ride", "Gravel", 33, "Subida asistida", 31, 5400, 760),
)
LEFT_OUT_SPORTS = ("virtual_ride", "e_bike_ride")


# garage-051 D31: synthetic Strava activities with the keys of the official list example and no power meter
# (device_watts false), so Strava estimated the watts and the energy (D9, «≈»). Each has the start and the distance of
# one of the latest gravel rides, so storing it as the sync does joins it to that ride. The account is never saved:
# store_activity only reads its athlete (a fictitious one), so the demo's Strava page still says it never synced. It
# does change: its count of rides with Strava data goes from 0 to 15, and with them comes «Quitar lo sincronizado».
STRAVA_RIDES = 15
FICTITIOUS_ATHLETE = 4242


def strava_activity(ride):
    moving = int(ride.moving_time_s)
    watts = Decimal(128 + int(ride.distance_m / 1000) % 37) + Decimal("0.4")
    start = ride.started_at.astimezone(dt_timezone.utc)
    return {"resource_state": 2, "athlete": {"id": FICTITIOUS_ATHLETE, "resource_state": 1}, "name": ride.name,
            "distance": ride.distance_m, "moving_time": moving, "elapsed_time": moving + moving // 10,
            "total_elevation_gain": ride.elevation_gain_m, "type": "Ride", "sport_type": "GravelRide",
            "id": int(start.timestamp()), "start_date": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "trainer": False,
            "commute": False, "manual": False, "private": False, "gear_id": None, "max_speed": ride.max_speed_mps,
            "average_watts": watts, "kilojoules": (watts * moving / 1000).quantize(Decimal("0.1")),
            "device_watts": False, "has_heartrate": False}


# garage-051 D31: 120 km from ten weeks ago and 140 from four (the step). (weeks ago, km)
WEEKLY_GOALS = ((10, 120), (4, 140))


def complete_user(user):
    """Add what D31 brings and `user` lacks; nothing else is changed, and a second run changes nothing."""
    bikes = {bike.name: bike for bike in Bike.objects.filter(owner=user, name__in=("Carretera", "Gravel", "Rodillo"))}
    if not {"Carretera", "Gravel"} <= set(bikes):
        raise SystemExit("The demo user lacks the bikes of the seed; nothing changed.")
    added = {"sensors": 0, "rides": 0, "strava": 0, "goals": 0}
    with transaction.atomic():
        # Only manual rides (a manual start): a ride from a file or from Strava alone keeps what its source says.
        manual = Ride.objects.filter(owner=user, manual_overrides__has_key="started_at").select_related("bike")
        for ride in manual.order_by("started_at", "pk"):
            km = ride.distance_m / 1000 if ride.distance_m is not None else Decimal(0)
            values = _lacking(ride, statistics_measures(_kind(ride), km, ride.started_at))
            if values:
                correct_ride(user, ride.pk, **values)
                added["sensors"] += 1
        if not Ride.objects.filter(owner=user, sport_type__in=LEFT_OUT_SPORTS).exists():
            if "Rodillo" not in bikes:
                bikes["Rodillo"] = create_inventory(user, Bike, name="Rodillo", brand="Ficticia", model="Inteligente")
            for sport, bike, days, name, km, moving, climb in LEFT_OUT_RIDES:
                start = ago(days, 18 if sport == "virtual_ride" else 10)
                create_manual_ride(user, started_at=start, bike=bikes[bike], name=name, sport_type=sport,
                                   distance_m=Decimal(km * 1000), moving_time_s=Decimal(moving),
                                   elevation_gain_m=Decimal(climb), **statistics_measures(sport, Decimal(km), start))
                added["rides"] += 1
        strava = ActivitySource.objects.filter(owner=user, source_kind="strava")
        wanted = STRAVA_RIDES - strava.count()
        if wanted > 0:
            gravel = list(manual.filter(bike=bikes["Gravel"], sport_type="cycling", distance_m__isnull=False)
                          .exclude(pk__in=strava.values("ride_id")).order_by("-started_at", "-pk")[:wanted])
            account = StravaAccount(owner=user, athlete_id=FICTITIOUS_ATHLETE)  # identity only, never saved
            locked = _lock_owner(user)
            touched = set()
            for ride in gravel:
                outcome = store_activity(locked, account, strava_activity(ride), touched=touched)
                if (outcome.kind, outcome.ride_id) != ("imported", ride.pk):
                    raise SystemExit("A synthetic Strava activity did not join its gravel ride; nothing changed.")
                added["strava"] += 1
            rebuild_rides_locked(locked, touched)
        if not WeeklyGoal.objects.filter(owner=user).exists():
            this_monday = current_monday(NOW, DEFAULT_ZONE)
            for weeks, km in WEEKLY_GOALS:
                # Calendar weeks of the zone: 70 days of 24 hours back from NOW can cross a clock change and land on
                # the other side of a local Monday midnight. Midday of that Monday is inside its week.
                at = datetime.combine(this_monday - timedelta(weeks=weeks), time(12), tzinfo=DEFAULT_ZONE)
                set_weekly_goal(user, Decimal(km * 1000), tz=DEFAULT_ZONE, at=at)
                added["goals"] += 1
    return added


def describe(added):
    if not any(added.values()):
        return "nada que añadir"
    return (f"{added['sensors']} salidas con sensores, {added['rides']} salidas de rodillo y e-bike, "
            f"{added['strava']} fuentes de Strava, {added['goals']} objetivos semanales")


def complete():
    """The «complete» mode (D31): only the user demo, only what it lacks."""
    user = get_user_model().objects.filter(username="demo").first()
    if user is None:
        raise SystemExit("There is no demo user to complete; nothing changed.")
    added = complete_user(user)
    print(f"Demo completada (usuario demo): {describe(added)}.")
    return added


def seed():
    users = get_user_model().objects
    user = users.filter(username="demo").first() or users.create_user("demo", password="garage-demo")
    if Bike.objects.filter(owner=user).exists():
        raise SystemExit("The demo user already has inventory; nothing changed.")

    cat = {name: create_inventory(user, Category, name=name) for name in
           ("Cadenas", "Cubiertas", "Frenos", "Sillines", "Zapatillas", "Cascos", "Luces", "Ruedas", "Casetes", "Discos")}
    road = create_inventory(user, Bike, name="Carretera", brand="Ficticia", model="Endurance")
    gravel = create_inventory(user, Bike, name="Gravel", brand="Ficticia", model="Allroad")

    def item(name, category, **values):
        return create_inventory(user, Item, name=name, category=cat[category], **values)

    chain = item("Cadena 11v", "Cadenas", purchase_amount=Decimal("32.90"), purchase_currency="EUR")
    tire_road = item("Cubierta trasera 28 mm", "Cubiertas")
    tire_gravel = item("Cubierta trasera 40 mm", "Cubiertas")
    pads = item("Pastillas traseras", "Frenos")
    saddle_a = item("Sillín A", "Sillines")
    saddle_b = item("Sillín B", "Sillines")
    shoes_road = item("Zapatillas de carretera", "Zapatillas")
    shoes_gravel = item("Zapatillas de gravel", "Zapatillas")
    helmet = item("Casco", "Cascos")
    item("Luz trasera", "Luces")

    def mount(obj, bike, start, end=None, slot=None):
        create_installation(user, item=obj, bike=bike, parent_item=None, started_at=ago(start, 7),
                            ended_at=ago(end, 7) if end is not None else None, slot=slot)

    mount(chain, gravel, 227, 137, "chain")
    mount(chain, road, 137, None, "chain")
    mount(tire_road, road, 300, None, "rear_tire")
    mount(tire_gravel, gravel, 300, None, "rear_tire")
    mount(pads, gravel, 420, None, "rear_brake")
    mount(saddle_a, road, 300, 200, "saddle")
    mount(saddle_b, road, 200, 100, "saddle")
    mount(saddle_a, road, 100, None, "saddle")
    # Parts inside a part (garage-035): the gravel's rear wheel holds its cassette and brake disc.
    wheel = item("Rueda trasera gravel", "Ruedas")
    cassette = item("Casete 11-42", "Casetes")
    disc = item("Disco 160 mm", "Discos")
    mount(wheel, gravel, 300, None, "rear_wheel")
    create_installation(user, item=cassette, bike=None, parent_item=wheel, started_at=ago(300, 7), ended_at=None, slot=None)
    create_installation(user, item=disc, bike=None, parent_item=wheel, started_at=ago(300, 7), ended_at=None, slot="brake_disc")

    create_profile_history(user, name="Carretera habitual", bike=road, started_at=ago(400, 0), items=[shoes_road, helmet])
    create_profile_history(user, name="Gravel habitual", bike=gravel, started_at=ago(400, 0), items=[shoes_gravel, helmet])

    names = {road: ["Vuelta al embalse", "Puerto corto", "Llano con viento", "Rodaje suave"],
             gravel: ["Pistas del monte", "Camino de la vía", "Sendero del río"]}
    chain_km = Decimal(0)
    for day in range(240, 6, -3):
        bike = road if day % 2 else gravel
        km = Decimal(42 + (day * 7) % 58)
        speed = Decimal(26) if bike is road else Decimal(19)
        start = ago(day, 8 + day % 3)
        moving = (km / speed * 3600).quantize(Decimal(1))
        create_manual_ride(user, started_at=start, bike=bike, name=names[bike][day % len(names[bike])],
                           sport_type="cycling", distance_m=km * 1000, moving_time_s=moving,
                           **ride_measures(bike is road, km, moving, old=day > 200))
        if (bike is gravel and ago(227, 7) <= start < ago(137, 7)) or (bike is road and start >= ago(137, 7)):
            chain_km += km
    # Rider gear has no bike: this ride needs a review (no bike key in its manual fields).
    create_manual_ride(user, started_at=ago(5, 8).replace(minute=12), name="Vuelta por la sierra", sport_type="cycling",
                       distance_m=Decimal("92400"), moving_time_s=Decimal("13260"), elevation_gain_m=Decimal(1850))

    types = {name: save_maintenance(user, ServiceType, name=name) for name in
             ("Cambio de cadena", "Lubricación", "Cambio de pastillas", "Cambio de cubierta", "Revisión del casco",
              "Revisión de rueda", "Cambio de disco")}
    save_maintenance(user, ServiceEvent, item=chain, service_type=types["Cambio de cadena"], performed_at=ago(227, 7),
                     amount=Decimal("32.90"), currency="EUR", notes="Compra y montaje")
    save_maintenance(user, ServiceEvent, item=chain, service_type=types["Lubricación"], performed_at=ago(14, 19))
    save_maintenance(user, ServiceEvent, item=pads, service_type=types["Cambio de pastillas"], performed_at=ago(397, 10),
                     amount=Decimal("24.90"), currency="EUR")
    # Threshold chosen so the observed chain distance sits at ~95 %: «Revisar».
    threshold_km = (chain_km / Decimal("0.95") / 100).quantize(Decimal(1)) * 100
    save_maintenance(user, MaintenanceRule, item=chain, service_type=types["Cambio de cadena"],
                     distance_m=threshold_km * 1000, calendar_days=365)
    save_maintenance(user, MaintenanceRule, item=chain, service_type=types["Lubricación"], distance_m=Decimal(300000))
    save_maintenance(user, MaintenanceRule, item=pads, service_type=types["Cambio de pastillas"], calendar_days=365)
    save_maintenance(user, MaintenanceRule, item=tire_road, service_type=types["Cambio de cubierta"],
                     distance_m=Decimal(5000000), anchor_at=ago(300, 7))
    save_maintenance(user, MaintenanceRule, item=helmet, service_type=types["Revisión del casco"], calendar_days=1825)
    save_maintenance(user, MaintenanceRule, item=wheel, service_type=types["Revisión de rueda"], calendar_days=365, anchor_at=ago(300, 7))
    # The disc rule also counts climbing (what goes up comes down): the first threshold reached wins.
    save_maintenance(user, MaintenanceRule, item=disc, service_type=types["Cambio de disco"], distance_m=Decimal(2500000),
                     elevation_gain_m=Decimal(100000), anchor_at=ago(300, 7))
    set_lifespan(user, cassette, distance_m=Decimal(10000000), start=ago(300, 7))
    added = complete_user(user)  # garage-051 D31: the same additions as «--complete»
    result = rebuild_usage(user)
    print(f"Demo listo: usuario demo / garage-demo; cadena {chain_km} km de {threshold_km} km; {len(result.plans)} salidas reconstruidas; "
          f"garage-051: {describe(added)}.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Fictitious Garage demo data.")
    parser.add_argument("--complete", action="store_true",
                        help="Only add what the user demo lacks (garage-051 D31); never another user.")
    parser.add_argument("--database", help="With --complete: the name of the database of the settings.")
    args = parser.parse_args(argv)
    reason = refusal(complete=args.complete, requested=args.database, configured=settings.DATABASES["default"]["NAME"],
                     settings_module=settings.SETTINGS_MODULE)
    if reason:
        raise SystemExit(f"{reason} Nothing changed.")
    if args.complete:
        complete()
    else:
        seed()


if __name__ == "__main__":
    main()
