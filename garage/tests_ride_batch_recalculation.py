"""Recalculating the rides of a Strava gear (garage-054 B2, DEP-02): the reference and the batch's validation.

`test_gear_recalculation_reference` pins what linking a gear, changing or removing its bike, linking it to a retired
bike and «Separar fuente» leave in every ride: the bike, the kind and the source of the provenance of each field of
RIDE_FIELDS, and the ride's ItemUsage (part, bike and start). Its expected values are written by hand from the
precedence rules of docs/garage-domain.md (manual > FIT > Strava > unknown, the most recent source within a class,
Strava's specific cycling sport over FIT's generic one, the bike from the gear link unless corrected by hand) and from
the parts mounted in the fixture, never copied from the code's output. It passed on the per-ride path before the
refactor (D2.2) and must keep passing after it and after the batch (D2.1).

The validation tests pin the error keys of the trusted ride validation and require the batch's one (D2.3), which
uses the owner's bikes and the ride's sources already loaded, to give the same keys without a query.

The batch tests (D2.1, D2.4, D2.5, §3 bis) run each operation first through the per-ride path, which stays in the
code (_recalculate ride by ride, in pk order, then one rebuild), in a savepoint that is undone, and then through the
batch, on the same data and with the same fixed `now`: both must leave the same rows. They also pin the batch's own
contract: bounded reads by chunk, only the owner's rides, a cut that undoes everything, two links at once and
repetition. Synthetic data only.
"""
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from typing import NamedTuple
from unittest.mock import patch

import pytest
from django.db import close_old_connections, connection, transaction
from django.db.models.query import QuerySet
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from .models import ActivitySource, Bike, Category, Item, ItemUsage, Ride, StravaAccount, StravaGear, UsageMaterializationState
from .ride_values import RIDE_FIELDS, USAGE_METRICS
from .services import strava_sources
from .services import usage as usage_engine
from .services.installations import create_installation
from .services.ownership import InventoryNotFound, InventoryWriteError, _lock_owner, create_inventory, retire_inventory
from .services.rides import _recalculate, _validate_trusted, correct_ride, import_fit_session, withdraw_source
from .services.strava_sources import link_gear, separate_source
from .services.strava_sync import ENV_SCOPES
from .services.usage import rebuild_usage
from .services.usage_profiles import create_profile_history, resolve_ride_usage, set_usage_override
from .tests_strava_client import ATHLETE, at
from .tests_strava_sources import fit, store, strava_source


class Counter:
    def __init__(self):
        self.count = 0

    def __call__(self, execute, sql, params, many, context):
        self.count += 1
        return execute(sql, params, many, context)


@contextmanager
def counting():
    counter = Counter()
    with connection.execute_wrapper(counter):
        yield counter


# What each Strava activity of activity_text and each FIT of `fit` observe; every other field stays unknown.
STRAVA_OBSERVES = ("started_at", "name", "sport_type", "distance_m", "moving_time_s", "elapsed_time_s", "elevation_gain_m")
FIT_OBSERVES = ("started_at", "sport_type", "distance_m", "timer_time_s", "elapsed_time_s")
# The second FIT of `two_fits` has no timer time: that field still comes from the older FIT.
SECOND_FIT_OBSERVES = ("started_at", "sport_type", "distance_m", "elapsed_time_s")
# Parts mounted on each bike of the main owner, as (part, first day, day it is no longer mounted). Rides start at
# 10:00; the chain is mounted on the 10th at 00:00, the cassette removed on the 20th at 00:00 and the old bike
# retired on the 15th at 00:00 (its saddle closed with it).
MOUNTED = {"road": (("Cadena", 10, 99), ("Casete", 0, 20)), "gravel": (("Cubierta", 0, 99),), "old": (("Sillín", 0, 15),),
           "city": (("Potencia", 0, 99),)}
# The rides of the main owner whose active Strava source has gear b1: what linking or unlinking it recalculates.
GEAR_RIDES = ("strava_early", "strava_mid", "strava_late", "manual_bike", "manual_name", "fit_strava", "fit_gravel", "two_fits",
              "virtual", "first_of_pair", "duplicate", "manual_start", "manual_none")
OTHER_RIDES = ("withdrawn", "other_gear", "no_gear")


class Expect(NamedTuple):
    bike: str | None
    start: datetime | None
    provenance: dict
    parts: frozenset


def by(kind, source, fields):
    return {field: (kind, source) for field in fields}


def manual(*fields):
    return {field: ("manual", None) for field in fields}


def provenance(*layers):
    """Every field of RIDE_FIELDS unknown, then each layer, the later winning."""
    result = dict.fromkeys(RIDE_FIELDS, ("unknown", None))
    for layer in layers:
        result.update(layer)
    return result


def parts(bike, day, *, sport="cycling", excluded=()):
    """The general profile «Todo» (helmet), «Gravel» only for gravel_ride, and what is mounted on the bike that day."""
    found = {"Casco"} | ({"Zapatillas"} if sport == "gravel_ride" else set())
    found |= {name for name, first, end in MOUNTED.get(bike, ()) if first <= day < end}
    return frozenset(found - set(excluded))


@pytest.fixture
def world(db, django_user_model):
    owner = django_user_model.objects.create_user(username="batch-owner")
    other = django_user_model.objects.create_user(username="batch-other")
    third = django_user_model.objects.create_user(username="batch-third")
    main = SimpleNamespace(owner=owner, account=StravaAccount.objects.create(owner=owner, athlete_id=ATHLETE, scopes=ENV_SCOPES))
    second = SimpleNamespace(owner=other, account=StravaAccount.objects.create(owner=other, athlete_id=ATHLETE + 1, scopes=ENV_SCOPES))
    last = SimpleNamespace(owner=third, account=StravaAccount.objects.create(owner=third, athlete_id=ATHLETE + 2, scopes=ENV_SCOPES))
    before = at(1) - timedelta(days=30)
    category = create_inventory(owner, Category, name="Equipación")
    bikes = {key: create_inventory(owner, Bike, name=name)
             for key, name in (("road", "Carretera"), ("gravel", "Gravel"), ("old", "Vieja"), ("city", "Ciudad"))}
    items = {name: create_inventory(owner, Item, name=name, category=category)
             for name in ("Cadena", "Casete", "Cubierta", "Sillín", "Potencia", "Casco", "Zapatillas")}
    for name, bike, start, end in (("Cadena", "road", at(10, hour=0), None), ("Casete", "road", before, at(20, hour=0)),
                                   ("Cubierta", "gravel", before, None), ("Sillín", "old", before, None),
                                   ("Potencia", "city", before, None)):
        create_installation(owner, item=items[name], bike=bikes[bike], parent_item=None, started_at=start, ended_at=end, slot=None)
    create_profile_history(owner, items=[items["Casco"]], started_at=before, name="Todo", sport_type="")
    create_profile_history(owner, items=[items["Zapatillas"]], started_at=before, name="Gravel", sport_type="gravel_ride")
    retire_inventory(owner, Bike, bikes["old"].pk, at=at(15, hour=0))
    rides, sources = {}, {}

    def strava(key, activity_id, start, *, who=main, gear="b1", athlete=ATHLETE, **values):
        store(who, activity_id, owner=who.owner, account=who.account, start=start, gear=gear, athlete=athlete, **values)
        source = strava_source(activity_id)
        sources[activity_id] = str(source.pk)
        if key is not None:
            rides[key] = source.ride_id
        return source

    for key, activity_id, day in (("strava_early", 1001, 2), ("strava_mid", 1002, 12), ("strava_late", 1003, 22),
                                  ("manual_bike", 1004, 4), ("manual_name", 1005, 5), ("first_of_pair", 1011, 13),
                                  ("manual_start", 1015, 17), ("manual_none", 1016, 18)):
        strava(key, activity_id, at(day))
    correct_ride(owner, rides["manual_bike"], bike=bikes["city"].pk)
    correct_ride(owner, rides["manual_name"], name="A mano", notes="Notas a mano")
    correct_ride(owner, rides["manual_start"], started_at=at(17, hour=7))
    correct_ride(owner, rides["manual_none"], bike=None)
    # FIT then Strava: the Strava activity joins the FIT ride.
    for key, activity_id, day, file_hash, sport in (("fit_strava", 1006, 6, "a" * 64, "Ride"),
                                                    ("fit_gravel", 1007, 7, "b" * 64, "GravelRide")):
        ride, source = fit(main, at(day), file_hash=file_hash)
        sources[file_hash] = str(source.pk)
        rides[key] = ride.pk
        assert strava(None, activity_id, at(day) + timedelta(seconds=30), sport=sport).ride_id == ride.pk
    # Strava, a FIT that joins it, and a second FIT added to that ride, more recent and without a timer time.
    strava("two_fits", 1008, at(8))
    joined, source = fit(main, at(8) + timedelta(seconds=30), file_hash="c" * 64)
    assert joined.pk == rides["two_fits"]
    sources["c" * 64] = str(source.pk)
    _, source = import_fit_session(owner, file_hash="d" * 64, session_index=0, parser_version="fixture-1", ride_id=joined.pk,
                                   observations={"started_at": at(8) + timedelta(seconds=31), "sport_type": "cycling",
                                                 "distance_m": Decimal("30100"), "elapsed_time_s": Decimal("4200")})
    sources["d" * 64] = str(source.pk)
    strava("virtual", 1009, at(9), sport="VirtualRide")
    withdraw_source(owner, strava("withdrawn", 1010, at(11)).pk)
    assert strava("duplicate", 1012, at(13) + timedelta(seconds=10)).possible_duplicate
    strava("other_gear", 1013, at(14), gear="b2")
    strava("no_gear", 1014, at(16), gear=None)
    set_usage_override(owner, ride=rides["strava_mid"], item=items["Cadena"].pk, action="exclude")
    # Another owner with the same Strava gear id, linked to its own bike.
    strava("b_ride", 2001, at(2), who=second, athlete=ATHLETE + 1)
    link_gear(other, StravaGear.objects.get(owner=other, gear_id="b1").pk, create_inventory(other, Bike, name="Ajena"))
    # Case 11: a third owner whose rides are all of the gear, one with its bike corrected by hand, and no usage
    # initialization yet (the first stored ride marked it).
    third_bikes = {key: create_inventory(third, Bike, name=name) for key, name in (("c1", "Carretera C"), ("c2", "Montaña C"))}
    chain = create_inventory(third, Item, name="Cadena C", category=create_inventory(third, Category, name="Transmisión"))
    create_installation(third, item=chain, bike=third_bikes["c1"], parent_item=None, started_at=before, ended_at=None, slot=None)
    strava("c_strava", 3001, at(3), who=last, athlete=ATHLETE + 2)
    strava("c_manual", 3002, at(4), who=last, athlete=ATHLETE + 2)
    correct_ride(third, rides["c_manual"], bike=third_bikes["c2"].pk)
    UsageMaterializationState.objects.filter(owner=third).update(initialized_at=None)
    assert Ride.objects.filter(owner=owner).count() == len(GEAR_RIDES) + len(OTHER_RIDES)
    return SimpleNamespace(owner=owner, other=other, third=third, bikes={**bikes, **third_bikes}, rides=rides, sources=sources,
                           gear=StravaGear.objects.get(owner=owner, gear_id="b1"),
                           third_gear=StravaGear.objects.get(owner=third, gear_id="b1"))


def expected(world, gear_bike, operation):
    """By hand: the main owner's rides with gear b1 linked to `gear_bike` (a key of world.bikes, or None)."""
    s = world.sources

    def gear(activity_id):
        return {"bike": ("strava", s[activity_id])} if gear_bike else {}

    def strava(activity_id):
        return by("strava", s[activity_id], STRAVA_OBSERVES)

    rides = {
        "strava_early": Expect(gear_bike, at(2), provenance(strava(1001), gear(1001)), parts(gear_bike, 2)),
        # The «exclude» exception on the chain wins over its mounting.
        "strava_mid": Expect(gear_bike, at(12), provenance(strava(1002), gear(1002)), parts(gear_bike, 12, excluded=("Cadena",))),
        "strava_late": Expect(gear_bike, at(22), provenance(strava(1003), gear(1003)), parts(gear_bike, 22)),
        # A bike corrected by hand beats the gear link.
        "manual_bike": Expect("city", at(4), provenance(strava(1004), manual("bike")), parts("city", 4)),
        "manual_name": Expect(gear_bike, at(5), provenance(strava(1005), manual("name", "notes"), gear(1005)), parts(gear_bike, 5)),
        # FIT measures, Strava fills what FIT lacks; Strava's generic `cycling` does not beat FIT's.
        "fit_strava": Expect(gear_bike, at(6), provenance(strava(1006), by("fit", s["a" * 64], FIT_OBSERVES), gear(1006)),
                             parts(gear_bike, 6)),
        # The only exception across classes: Strava's specific gravel_ride refines FIT's generic `cycling`.
        "fit_gravel": Expect(gear_bike, at(7), provenance(strava(1007), by("fit", s["b" * 64], FIT_OBSERVES),
                                                          {"sport_type": ("strava", s[1007])}, gear(1007)),
                             parts(gear_bike, 7, sport="gravel_ride")),
        # Within a class the most recent source wins; the older FIT still gives what the newer one lacks.
        "two_fits": Expect(gear_bike, at(8) + timedelta(seconds=31),
                           provenance(strava(1008), by("fit", s["c" * 64], FIT_OBSERVES), by("fit", s["d" * 64], SECOND_FIT_OBSERVES),
                                      gear(1008)), parts(gear_bike, 8)),
        "virtual": Expect(gear_bike, at(9), provenance(strava(1009), gear(1009)), parts(gear_bike, 9, sport="virtual_ride")),
        # Its only source is withdrawn: nothing known, no usage, and not a ride of the gear.
        "withdrawn": Expect(None, None, provenance(), frozenset()),
        "first_of_pair": Expect(gear_bike, at(13), provenance(strava(1011), gear(1011)), parts(gear_bike, 13)),
        "duplicate": Expect(gear_bike, at(13) + timedelta(seconds=10), provenance(strava(1012), gear(1012)), parts(gear_bike, 13)),
        "other_gear": Expect(None, at(14), provenance(strava(1013)), parts(None, 14)),
        "no_gear": Expect(None, at(16), provenance(strava(1014)), parts(None, 16)),
        "manual_start": Expect(gear_bike, at(17, hour=7), provenance(strava(1015), manual("started_at"), gear(1015)), parts(gear_bike, 17)),
        # A bike corrected by hand to «unknown»: the key's presence wins, also with NULL.
        "manual_none": Expect(None, at(18), provenance(strava(1016), manual("bike")), parts(None, 18)),
    }
    if operation == "separate":
        # «Separar fuente» on the Strava source of fit_strava: the FIT stays alone, Strava gets a new ride with the gear's bike.
        rides["fit_strava"] = Expect(None, at(6), provenance(by("fit", s["a" * 64], FIT_OBSERVES)), parts(None, 6))
        rides["separated"] = Expect(gear_bike, at(6) + timedelta(seconds=30), provenance(strava(1006), gear(1006)), parts(gear_bike, 6))
    return rides


def observed(world, ride_ids):
    """The bike, start, provenance (kind, source) and ItemUsage (part, bike, start) of each ride, keyed as ride_ids."""
    names = dict(Item.objects.values_list("pk", "name"))
    bikes = {bike.pk: key for key, bike in world.bikes.items()}
    result = {}
    for key, pk in ride_ids.items():
        ride = Ride.objects.get(pk=pk)
        usage = set(ItemUsage.objects.filter(ride_id=pk).values_list("item_id", "bike_id", "started_at"))
        result[key] = Expect(bikes.get(ride.bike_id, ride.bike_id), ride.started_at,
                             {field: (entry["kind"], entry["source_id"]) for field, entry in ride.field_provenance.items()},
                             frozenset(names[item] for item, _, _ in usage))
        assert {(bike, start) for _, bike, start in usage} <= {(ride.bike_id, ride.started_at)}, key
    return result


def rows(owner_ids):
    return ({ride["id"]: ride for ride in Ride.objects.filter(owner_id__in=owner_ids).values()},
            sorted(ItemUsage.objects.filter(owner_id__in=owner_ids).values_list("ride_id", "item_id", "bike_id", "started_at",
                                                                                 "updated_at")))


OPERATIONS = {
    # operation: (bike the gear has before, bike after)
    "link": (None, "road"),
    "change": ("road", "gravel"),
    "unlink": ("road", None),
    "link_retired": (None, "old"),
    "separate": ("road", "road"),
}


@pytest.mark.django_db
@pytest.mark.parametrize("chunk", [200, 2])
@pytest.mark.parametrize("operation", sorted(OPERATIONS))
def test_gear_recalculation_reference(world, operation, chunk, monkeypatch):
    monkeypatch.setattr("garage.services.usage.RIDE_CHUNK", chunk)
    start_bike, end_bike = OPERATIONS[operation]
    if start_bike:
        link_gear(world.owner, world.gear.pk, world.bikes[start_bike])
    assert {key: value for key, value in observed(world, world.rides).items() if key in GEAR_RIDES + OTHER_RIDES} == \
        expected(world, start_bike, "link")
    before_rows, _ = rows([world.owner.pk])
    before_usage = _usage_by_ride([world.owner.pk, world.other.pk])
    others_before = rows([world.other.pk])
    initialized = UsageMaterializationState.objects.filter(owner=world.owner).values_list("initialized_at", flat=True).first()
    ride_ids = {key: world.rides[key] for key in GEAR_RIDES + OTHER_RIDES}
    if operation == "separate":
        ride_ids["separated"] = separate_source(world.owner, ActivitySource.objects.get(pk=world.sources[1006]).pk).pk
        touched = {"fit_strava"}
    else:
        link_gear(world.owner, world.gear.pk, world.bikes[end_bike] if end_bike else None)
        touched = set(GEAR_RIDES)
    assert StravaGear.objects.get(pk=world.gear.pk).bike_id == (world.bikes[end_bike].pk if end_bike else None)
    assert observed(world, ride_ids) == expected(world, end_bike, operation)
    after_rows, _ = rows([world.owner.pk])
    after_usage = _usage_by_ride([world.owner.pk, world.other.pk])
    for key in GEAR_RIDES + OTHER_RIDES:
        pk = world.rides[key]
        if key in touched:
            assert after_rows[pk]["updated_at"] > before_rows[pk]["updated_at"], f"{key} was recalculated"
            # Recalculating never changes when a correction was made.
            assert _manual_stamps(after_rows[pk]) == _manual_stamps(before_rows[pk]), key
        else:
            assert after_rows[pk] == before_rows[pk], f"{key} is not touched"
            assert after_usage.get(pk) == before_usage.get(pk), f"the usage of {key} is not touched"
    # The other owner with the same gear id, and the main owner's usage initialization, do not change.
    assert rows([world.other.pk]) == others_before
    assert UsageMaterializationState.objects.filter(owner=world.owner).values_list("initialized_at", flat=True).first() == initialized
    # Case 11: linking the third owner's gear recalculates and rebuilds all its rides, so it marks the initialization.
    link_gear(world.third, world.third_gear.pk, world.bikes["c1"])
    s = world.sources
    assert observed(world, {key: world.rides[key] for key in ("c_strava", "c_manual")}) == {
        "c_strava": Expect("c1", at(3), provenance(by("strava", s[3001], STRAVA_OBSERVES), {"bike": ("strava", s[3001])}),
                           frozenset({"Cadena C"})),
        "c_manual": Expect("c2", at(4), provenance(by("strava", s[3002], STRAVA_OBSERVES), manual("bike")), frozenset())}
    assert UsageMaterializationState.objects.get(owner=world.third).initialized_at is not None


def _manual_stamps(ride):
    return {field: entry["updated_at"] for field, entry in ride["field_provenance"].items() if entry["kind"] == "manual"}


def _usage_by_ride(owner_ids):
    result = {}
    for row in ItemUsage.objects.filter(owner_id__in=owner_ids).order_by("ride_id", "item_id").values():
        result.setdefault(row["ride_id"], []).append(row)
    return result


# Validation (D2.3) ----------------------------------------------------------

@pytest.fixture
def checked(db, django_user_model):
    """A FIT + Strava ride with a withdrawn second FIT, another ride with its own source, and a foreign bike."""
    owner = django_user_model.objects.create_user(username="batch-checked")
    other = django_user_model.objects.create_user(username="batch-checked-other")
    main = SimpleNamespace(owner=owner, account=StravaAccount.objects.create(owner=owner, athlete_id=ATHLETE, scopes=ENV_SCOPES))
    road = create_inventory(owner, Bike, name="Carretera")
    gravel = create_inventory(owner, Bike, name="Gravel")
    foreign = create_inventory(other, Bike, name="Ajena")
    ride, active_fit = fit(main, at(2), file_hash="a" * 64)
    store(main, 1, start=at(2) + timedelta(seconds=30))
    _, old_fit = import_fit_session(owner, file_hash="b" * 64, session_index=0, parser_version="fixture-1", ride_id=ride.pk,
                                    observations={"started_at": at(2), "sport_type": "cycling", "distance_m": Decimal("30000")})
    withdraw_source(owner, old_fit.pk)
    store(main, 2, start=at(5))
    # Never stored: another owner's source naming this ride, to check the loaded sources are filtered like the query.
    forged = ActivitySource(owner_id=other.pk, ride_id=ride.pk, source_kind="strava")
    return SimpleNamespace(owner=owner, ride=ride.pk, road=road, gravel=gravel, foreign=foreign, active_fit=active_fit,
                           strava=strava_source(1), withdrawn=old_fit, elsewhere=strava_source(2), forged=forged)


def _break(ride, checked, case):
    def point(field, kind, source):
        ride.field_provenance = {**ride.field_provenance, field: {"kind": kind, "source_id": str(source.pk), "updated_at": None}}

    for part in case.split("+"):
        if part == "foreign_bike":
            ride.bike_id = checked.foreign.pk
        elif part == "withdrawn_source":
            point("distance_m", "fit", checked.withdrawn)
        elif part == "other_ride_source":
            point("name", "strava", checked.elsewhere)
        elif part == "forged_source":
            point("name", "strava", checked.forged)
        elif part == "wrong_kind":
            point("name", "fit", checked.strava)
        elif part == "manual_bike_differs":
            ride.manual_overrides = {**ride.manual_overrides, "bike": str(checked.road.pk)}
            ride.bike_id = checked.gravel.pk
        elif part == "naive_start":
            ride.started_at = datetime(2026, 3, 2, 10, 0)
        elif part == "four_decimals":
            ride.distance_m = Decimal("30000.0001")
        elif part == "unknown_correction":
            ride.manual_overrides = {"colour": "rojo"}
        elif part == "broken_provenance":
            ride.field_provenance = {"bike": {"kind": "fit"}}
        elif part == "own_bike":
            ride.bike_id = checked.road.pk
        else:
            assert part == "valid", part


# case: the error keys, by hand. RideValues' checks (instant and decimals) stop the ride's own ones, as in clean().
VALIDATION_CASES = {
    "valid": set(),
    "own_bike": set(),
    "foreign_bike": {"bike"},
    "withdrawn_source": {"field_provenance"},
    "other_ride_source": {"field_provenance"},
    "wrong_kind": {"field_provenance"},
    "forged_source": {"field_provenance"},
    "manual_bike_differs": {"manual_overrides"},
    "naive_start": {"started_at"},
    "four_decimals": {"distance_m"},
    "unknown_correction": {"manual_overrides"},
    "naive_start+foreign_bike": {"started_at"},
    "four_decimals+unknown_correction": {"distance_m"},
    "foreign_bike+unknown_correction+withdrawn_source": {"bike", "manual_overrides", "field_provenance"},
    "broken_provenance+foreign_bike": {"field_provenance", "bike"},
}


def _keys(validate):
    try:
        validate()
    except InventoryWriteError as error:
        return {field: [entry.code for entry in entries] for field, entries in error.error_dict.items()}
    return {}


@pytest.mark.django_db
@pytest.mark.parametrize("case", sorted(VALIDATION_CASES))
def test_trusted_ride_validation_reference(checked, case):
    """Guard, before and after the partition of clean(): what the trusted path rejects today."""
    ride = Ride.objects.get(pk=checked.ride)
    _break(ride, checked, case)
    assert set(_keys(lambda: _validate_trusted(ride, exclude=("owner", "bike")))) == VALIDATION_CASES[case]


@pytest.mark.django_db
@pytest.mark.parametrize("case", sorted(VALIDATION_CASES))
def test_batch_validation_matches_the_trusted_one_without_queries(checked, case):
    from .services.rides import _validate_loaded
    bike_ids = set(Bike.objects.filter(owner=checked.owner).values_list("pk", flat=True))
    active = list(ActivitySource.objects.filter(owner=checked.owner, ride_id=checked.ride, withdrawn_at__isnull=True))
    # Also withdrawn, of another ride and of another owner: the same rule applies to what is given.
    every = [*ActivitySource.objects.filter(owner=checked.owner), checked.forged]
    trusted, loaded, loose = (Ride.objects.get(pk=checked.ride) for _ in range(3))
    for ride in (trusted, loaded, loose):
        _break(ride, checked, case)
    expected_errors = _keys(lambda: _validate_trusted(trusted, exclude=("owner", "bike")))
    with counting() as counter:
        assert _keys(lambda: _validate_loaded(loaded, bike_ids=bike_ids, sources=active)) == expected_errors
        assert _keys(lambda: _validate_loaded(loose, bike_ids=bike_ids, sources=every)) == expected_errors
    assert counter.count == 0
    assert set(expected_errors) == VALIDATION_CASES[case]
    # Both normalize the decimals in place the same way.
    assert (loaded.distance_m, loaded.bike_id) == (trusted.distance_m, trusted.bike_id)


@pytest.mark.django_db
def test_batch_validation_takes_empty_sets_as_loaded(checked):
    """No bike and no active source loaded means none: the batch never falls back to a query."""
    from .services.rides import _validate_loaded
    ride = Ride.objects.get(pk=checked.ride)
    ride.bike_id = checked.road.pk
    with counting() as counter:
        assert set(_keys(lambda: _validate_loaded(ride, bike_ids=set(), sources=[]))) == {"bike", "field_provenance"}
    assert counter.count == 0


# The resolution as a pure function (D2.2) -------------------------------------

@pytest.mark.django_db
def test_resolution_and_gear_bike_make_no_query(world):
    from django.utils import timezone

    from .services.rides import _gear_bike_from, _gear_links, _resolve_ride
    link_gear(world.owner, world.gear.pk, world.bikes["road"])
    ride = Ride.objects.get(pk=world.rides["fit_gravel"])
    sources = list(ActivitySource.objects.filter(owner=world.owner, ride=ride, withdrawn_at__isnull=True)
                   .order_by("-observations_updated_at", "-id"))
    links = _gear_links(world.owner, sources)
    assert links == {"b1": world.bikes["road"].pk}
    with counting() as counter:
        values, resolved = _resolve_ride(ride, sources, links, timezone.now())
        bike, source = _gear_bike_from(sources, links)
        assert _gear_bike_from(sources, {}) == (None, None)
        assert _gear_bike_from([candidate for candidate in sources if candidate.source_kind == "fit"], links) == (None, None)
    assert counter.count == 0
    assert (bike, str(source.pk)) == (world.bikes["road"].pk, world.sources[1007])
    assert set(values) == set(RIDE_FIELDS) and values["bike"] == world.bikes["road"].pk
    assert (values["sport_type"], values["notes"], values["timer_time_s"]) == ("gravel_ride", "", Decimal("3700.500"))
    assert {field: (entry["kind"], entry["source_id"]) for field, entry in resolved.items()} == \
        {field: (entry["kind"], entry["source_id"]) for field, entry in ride.field_provenance.items()}
    # Without an active Strava source there is no gear to read: no query either.
    with counting() as counter:
        assert _gear_links(world.owner, [candidate for candidate in sources if candidate.source_kind == "fit"]) == {}
    assert counter.count == 0


@pytest.mark.django_db
@pytest.mark.parametrize("trusted", [False, True])
def test_a_bike_corrected_by_hand_never_reads_the_gear_links(world, trusted):
    """D2.2 keeps _recalculate's load (B2a review): a bike corrected by hand, also to «unknown», beats the gear link,
    so recalculating that ride, on the trusted path (each Strava activity) or not (each correction, merge or
    separation), reads no StravaGear. A ride with another correction still reads them and takes the gear's bike."""
    link_gear(world.owner, world.gear.pk, world.bikes["road"])
    cases = {"manual_bike": (world.bikes["city"].pk, 0), "manual_none": (None, 0), "manual_name": (world.bikes["road"].pk, 1)}
    for key, (bike, gear_reads) in cases.items():
        with transaction.atomic():
            owner = _lock_owner(world.owner)
            ride = Ride.objects.get(pk=world.rides[key])
            with CaptureQueriesContext(connection) as queries:
                _recalculate(owner, ride, rebuild=False, trusted=trusted)
            transaction.set_rollback(True)
        assert ride.bike_id == bike, key
        assert sum(StravaGear._meta.db_table in query["sql"] for query in queries.captured_queries) == gear_reads, key


# The batch against the per-ride path (§3 bis) ---------------------------------

def per_ride(owner, ride_ids, touched):
    """The oracle: the per-ride path the batch replaced, still in the code as _recalculate (no batch inside)."""
    for ride in Ride.objects.filter(owner_id=owner.pk, pk__in=ride_ids).order_by("pk"):
        _recalculate(owner, ride, rebuild=False)
        touched.add(ride.pk)


RIDE_COLUMNS = tuple(field.attname for field in Ride._meta.concrete_fields if field.attname != "id")
USAGE_COLUMNS = ("bike_id", "started_at", *USAGE_METRICS, "ride_count", "resolution", "field_provenance", "created_at",
                 "updated_at")
EQUIVALENCE = sorted([*OPERATIONS, "link_third"])


def state(world, known):
    """Every Ride column, every ItemUsage by (ride, part), the sources' rides, the gear links and the usage
    initialization of the three owners. A ride the operation creates («Separar fuente») is keyed by its sources,
    since its pk is new on each run."""
    owners = (world.owner.pk, world.other.pk, world.third.pk)
    hashes = {}
    for ride_id, file_hash in ActivitySource.objects.filter(owner_id__in=owners).values_list("ride_id", "file_hash"):
        hashes.setdefault(ride_id, set()).add(file_hash)

    def key(pk):
        return pk if pk in known else ("new", tuple(sorted(hashes.get(pk, ()))))

    rides, usage = {}, {}
    for row in Ride.objects.filter(owner_id__in=owners).values("id", *RIDE_COLUMNS):
        rides[key(row.pop("id"))] = row
    for row in ItemUsage.objects.filter(owner_id__in=owners).values("ride_id", "item_id", *USAGE_COLUMNS):
        usage[(key(row.pop("ride_id")), row.pop("item_id"))] = row
    sources = {pk: (key(ride_id), duplicate) for pk, ride_id, duplicate in
               ActivitySource.objects.filter(owner_id__in=owners).values_list("pk", "ride_id", "possible_duplicate")}
    links = dict(StravaGear.objects.filter(owner_id__in=owners).values_list("pk", "bike_id"))
    initialized = dict(UsageMaterializationState.objects.filter(owner_id__in=owners).values_list("owner_id", "initialized_at"))
    return {"rides": rides, "usage": usage, "sources": sources, "links": links, "initialized": initialized}


def operate(world, operation):
    if operation == "separate":
        return separate_source(world.owner, ActivitySource.objects.get(pk=world.sources[1006]).pk)
    if operation == "link_third":
        return link_gear(world.third, world.third_gear.pk, world.bikes["c1"])
    end = OPERATIONS[operation][1]
    return link_gear(world.owner, world.gear.pk, world.bikes[end] if end else None)


def recalculated(world, operation, after):
    """The keys of `state` the operation recalculates."""
    if operation == "separate":
        return {world.rides["fit_strava"], *(key for key in after["rides"] if isinstance(key, tuple))}
    if operation == "link_third":
        return {world.rides["c_strava"], world.rides["c_manual"]}
    return {world.rides[key] for key in GEAR_RIDES}


def withdrawn_fit_on_a_gear_ride(world):
    """A FIT on a ride of the gear, withdrawn: it would beat Strava if it were read (case 5 for a ride of the gear)."""
    _, source = import_fit_session(world.owner, file_hash="e" * 64, session_index=0, parser_version="fixture-1",
                                   ride_id=world.rides["strava_late"],
                                   observations={"started_at": at(22, second=5), "sport_type": "cycling",
                                                 "distance_m": Decimal("99999")})
    withdraw_source(world.owner, source.pk)


def both_paths(world, run):
    """run() through the per-ride path, in a savepoint that is undone, then through the batch, both with one fixed
    `now`, later than every row of the fixture: the state before, after the per-ride path and after the batch."""
    known = set(Ride.objects.values_list("pk", flat=True))
    before = state(world, known)
    fixed = timezone.now() + timedelta(seconds=1)
    with patch("django.utils.timezone.now", return_value=fixed):
        with transaction.atomic():
            with patch.object(strava_sources, "_recalculate_rides", per_ride):
                run()
            oracle = state(world, known)
            transaction.set_rollback(True)
        assert state(world, known) == before
        run()
    return before, oracle, state(world, known), fixed


@pytest.mark.django_db
@pytest.mark.parametrize("chunk", [200, 2])
@pytest.mark.parametrize("operation", EQUIVALENCE)
def test_the_batch_leaves_what_the_per_ride_path_leaves(world, operation, chunk, monkeypatch):
    monkeypatch.setattr(usage_engine, "RIDE_CHUNK", chunk)
    start_bike = OPERATIONS.get(operation, (None, None))[0]
    if start_bike:
        link_gear(world.owner, world.gear.pk, world.bikes[start_bike])
    withdrawn_fit_on_a_gear_ride(world)
    before, oracle, batch, fixed = both_paths(world, lambda: operate(world, operation))
    for part in ("rides", "usage", "sources", "links", "initialized"):
        assert batch[part] == oracle[part], part
    # Every recalculated ride was written now, also those whose values did not change; no other ride was.
    touched = recalculated(world, operation, batch)
    assert {key for key, row in batch["rides"].items() if row["updated_at"] == fixed} == touched
    assert all(before["rides"][key]["updated_at"] < fixed for key in touched if key in before["rides"])
    # The usage of the rides without any correction is what the resolver gives for them.
    for key in ("strava_early", "strava_mid", "strava_late"):
        pk = world.rides[key]
        assert set(ItemUsage.objects.filter(ride_id=pk).values_list("item_id", flat=True)) == \
            set(resolve_ride_usage(world.owner, pk).item_ids), key


# What the batch reads and whose rides it writes (D2.1) --------------------------

def spied(monkeypatch):
    """Wrap the batch: each call's ride ids, the rides it touched and its queries."""
    real = strava_sources._recalculate_rides
    calls = []

    def spy(owner, ride_ids, touched):
        with CaptureQueriesContext(connection) as queries:
            real(owner, ride_ids, touched)
        calls.append(SimpleNamespace(ride_ids=set(ride_ids), touched=set(touched), queries=queries.captured_queries))

    monkeypatch.setattr(strava_sources, "_recalculate_rides", spy)
    return calls


def selects(queries, table):
    return [query["sql"] for query in queries if query["sql"].lstrip().upper().startswith("SELECT")
            and f'FROM "{table}"' in query["sql"]]


def mentioned(sql, ride_ids):
    return {pk for pk in ride_ids if str(pk) in sql or pk.hex in sql}


@pytest.mark.django_db
def test_the_batch_reads_its_rides_by_chunks_and_the_links_and_bikes_once(world, monkeypatch):
    monkeypatch.setattr(usage_engine, "RIDE_CHUNK", 2)
    calls = spied(monkeypatch)
    link_gear(world.owner, world.gear.pk, world.bikes["road"])
    (call,) = calls
    gear_rides = {world.rides[key] for key in GEAR_RIDES}
    assert call.ride_ids == call.touched == gear_rides
    chunks = -(-len(gear_rides) // 2)
    # Per chunk of two rides: one read of the rides and one of their sources, each naming only that chunk's rides.
    for table in ("garage_ride", "garage_activitysource"):
        reads = [mentioned(sql, gear_rides) for sql in selects(call.queries, table)]
        assert len(reads) == chunks and all(1 <= len(ids) <= 2 for ids in reads), (table, reads)
        assert set().union(*reads) == gear_rides, table
    # The owner's gear links and bikes, once for every chunk.
    assert len(selects(call.queries, "garage_stravagear")) == len(selects(call.queries, "garage_bike")) == 1
    writes = [query["sql"] for query in call.queries if not query["sql"].lstrip().upper().startswith("SELECT")]
    assert len(writes) == chunks and all(sql.lstrip().upper().startswith('UPDATE "GARAGE_RIDE"') for sql in writes), writes
    assert len(call.queries) == 2 + 3 * chunks
    # Each write sets the columns that change in its chunk (here only the bike), the provenance and updated_at (D2.4).
    columns = [set(re.findall(r'(?:SET |, )"(\w+)" = \(CASE', sql)) for sql in writes]
    assert all({"field_provenance", "updated_at"} <= each <= {"bike_id", "field_provenance", "updated_at"} for each in columns), columns
    assert "bike_id" in set().union(*columns)


@pytest.mark.django_db
def test_two_sources_observed_at_the_same_instant_are_ordered_like_the_per_ride_path(world):
    """Within a class the most recent source wins; a tie is broken by the larger source id, as on the per-ride path.
    PostgreSQL gives a few tied rows in the order they were stored, so the tie is set between the first FIT of
    two_fits and a later one with a larger id, the other FIT withdrawn: without the tie-break the older one would win.
    The later FIT is given the id right after the first's, so the test does not depend on what uuid4 draws."""
    ride = world.rides["two_fits"]
    first = ActivitySource.objects.get(pk=world.sources["c" * 64])
    withdraw_source(world.owner, world.sources["d" * 64])
    larger = uuid.UUID(int=first.pk.int + 1)
    with patch.object(ActivitySource._meta.pk, "_get_default", lambda: larger):
        _, later = import_fit_session(world.owner, file_hash=f"{1:064x}", session_index=0, parser_version="fixture-1",
                                      ride_id=ride, observations={"started_at": at(8, second=40), "sport_type": "cycling",
                                                                  "distance_m": Decimal(30200)})
    assert later.pk == larger
    ActivitySource.objects.filter(pk__in=(first.pk, later.pk)).update(observations_updated_at=at(8, hour=12))

    def recalculate_the_ride():
        with transaction.atomic():
            owner, touched = _lock_owner(world.owner), set()
            strava_sources._recalculate_rides(owner, {ride}, touched)
            strava_sources.rebuild_rides_locked(owner, touched)

    _, oracle, batch, _ = both_paths(world, recalculate_the_ride)
    assert batch == oracle
    assert batch["rides"][ride]["field_provenance"]["distance_m"]["source_id"] == str(later.pk)
    assert batch["rides"][ride]["distance_m"] == later.distance_m


@pytest.mark.django_db
def test_another_owners_source_naming_a_ride_is_ignored_like_the_per_ride_path(world):
    """A source row forged to name this owner's ride while owned by another owner (no service allows it): the batch
    reads only the owner's sources, as the per-ride path does."""
    ActivitySource.objects.filter(owner=world.other).update(ride_id=world.rides["strava_early"])
    _, oracle, batch, _ = both_paths(world, lambda: link_gear(world.owner, world.gear.pk, world.bikes["road"]))
    assert batch == oracle
    assert batch["rides"][world.rides["strava_early"]]["bike_id"] == world.bikes["road"].pk


@pytest.mark.django_db
def test_the_batch_recalculates_only_the_owners_rides(world):
    from .services.rides import _recalculate_rides
    own = world.rides["strava_early"]
    foreign = Ride.objects.get(owner=world.other).pk
    others = rows([world.other.pk])
    touched = set()
    with transaction.atomic():
        _recalculate_rides(_lock_owner(world.owner), {own, foreign, uuid.uuid4()}, touched)
    assert touched == {own}
    assert rows([world.other.pk]) == others


@pytest.mark.django_db
def test_linking_a_gear_without_rides_reads_no_ride(world, monkeypatch):
    gear = StravaGear.objects.create(owner=world.owner, gear_id="b9", name="Sin salidas")
    before = rows([world.owner.pk])
    calls = spied(monkeypatch)
    with CaptureQueriesContext(connection) as queries:
        link_gear(world.owner, gear.pk, world.bikes["road"])
    assert StravaGear.objects.get(pk=gear.pk).bike_id == world.bikes["road"].pk
    assert [(call.ride_ids, call.touched, len(call.queries)) for call in calls] == [(set(), set(), 0)]
    assert not selects(queries.captured_queries, "garage_ride")
    assert len(queries.captured_queries) <= 20, len(queries.captured_queries)
    assert rows([world.owner.pk]) == before


def writes(queries):
    return [query["sql"] for query in queries if query["sql"].lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE"))]


@pytest.mark.django_db
def test_linking_the_bike_it_already_has_writes_nothing(world):
    link_gear(world.owner, world.gear.pk, world.bikes["road"])
    before = rows([world.owner.pk, world.other.pk, world.third.pk])
    for _ in range(2):
        with CaptureQueriesContext(connection) as queries:
            assert link_gear(world.owner, world.gear.pk, world.bikes["road"]).bike_id == world.bikes["road"].pk
        assert writes(queries.captured_queries) == []
    assert rows([world.owner.pk, world.other.pk, world.third.pk]) == before


@pytest.mark.django_db
def test_another_owners_bike_or_gear_is_refused_and_nothing_changes(world):
    before = rows([world.owner.pk, world.other.pk])
    links = dict(StravaGear.objects.values_list("pk", "bike_id"))
    with pytest.raises(InventoryWriteError) as raised:
        link_gear(world.owner, world.gear.pk, Bike.objects.get(owner=world.other))
    assert set(raised.value.error_dict) == {"bike"}
    with pytest.raises(InventoryNotFound):
        link_gear(world.owner, StravaGear.objects.get(owner=world.other, gear_id="b1").pk, world.bikes["road"])
    assert rows([world.owner.pk, world.other.pk]) == before
    assert dict(StravaGear.objects.values_list("pk", "bike_id")) == links


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["batch", "per_ride"])
def test_a_link_to_another_owners_bike_is_refused_by_the_recalculation(world, path):
    """A gear row forged to point at another owner's bike (link_gear never allows it): recalculating its rides
    refuses that bike on the batch as on the per-ride path, and nothing is written."""
    StravaGear.objects.filter(pk=world.gear.pk).update(bike=Bike.objects.get(owner=world.other))
    before = rows([world.owner.pk, world.other.pk])
    with patch.object(strava_sources, "_recalculate_rides", per_ride) if path == "per_ride" else nullcontext():
        with pytest.raises(InventoryWriteError) as raised:
            separate_source(world.owner, ActivitySource.objects.get(pk=world.sources[1006]).pk)
    assert {field: [entry.code for entry in entries] for field, entries in raised.value.error_dict.items()} == \
        {"bike": ["invalid_reference"]}
    assert rows([world.owner.pk, world.other.pk]) == before


# A cut, two links at once and repetition (§4) ------------------------------------

@pytest.mark.django_db
@pytest.mark.parametrize("where", ["batch", "rebuild"])
def test_a_cut_undoes_everything_and_a_retry_ends_as_without_it(world, monkeypatch, where):
    """gunicorn --timeout ends a request with SystemExit: in the second chunk of the batch's writes, or in the
    usage rebuild after them, nothing stays written, the link included, and the retry ends as without a cut."""
    monkeypatch.setattr(usage_engine, "RIDE_CHUNK", 2)
    link_gear(world.owner, world.gear.pk, world.bikes["road"])
    known = set(Ride.objects.values_list("pk", flat=True))
    before = state(world, known)
    fixed = timezone.now() + timedelta(seconds=1)
    with patch("django.utils.timezone.now", return_value=fixed):
        with transaction.atomic():
            link_gear(world.owner, world.gear.pk, world.bikes["gravel"])
            reference = state(world, known)
            transaction.set_rollback(True)
        written_before_the_cut = []
        if where == "batch":
            original, calls = QuerySet.bulk_update, []

            def cut(queryset, objects, fields, *args, **kwargs):
                if queryset.model is Ride:
                    calls.append(1)
                    if len(calls) == 2:
                        written_before_the_cut.append(state(world, known)["rides"] != before["rides"])
                        raise SystemExit("WORKER TIMEOUT (simulated)")
                return original(queryset, objects, fields, *args, **kwargs)

            monkeypatch.setattr(QuerySet, "bulk_update", cut)
        else:
            original, planned = usage_engine._plan_ride, []

            def cut(owner, ride, *args, **kwargs):
                planned.append(ride.pk)
                if len(planned) == 3:
                    written_before_the_cut.append(state(world, known) != before)
                    raise SystemExit("WORKER TIMEOUT (simulated)")
                return original(owner, ride, *args, **kwargs)

            monkeypatch.setattr(usage_engine, "_plan_ride", cut)
        with pytest.raises(SystemExit):
            link_gear(world.owner, world.gear.pk, world.bikes["gravel"])
        if where == "batch":
            monkeypatch.setattr(QuerySet, "bulk_update", original)
        else:
            monkeypatch.setattr(usage_engine, "_plan_ride", original)
        assert written_before_the_cut == [True]
        assert state(world, known) == before
        link_gear(world.owner, world.gear.pk, world.bikes["gravel"])
    assert state(world, known) == reference


@pytest.mark.django_db(transaction=True)
def test_two_links_at_once_end_as_one_after_the_other(world, django_user_model):
    link_gear(world.owner, world.gear.pk, world.bikes["road"])
    barrier = Barrier(2)

    def operate_alone(bike):
        close_old_connections()
        try:
            actor = django_user_model.objects.get(pk=world.owner.pk)
            barrier.wait(timeout=10)
            return link_gear(actor, world.gear.pk, world.bikes[bike]).bike_id
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [future.result(timeout=60) for future in [pool.submit(operate_alone, bike) for bike in ("gravel", "city")]]
    assert set(results) == {world.bikes["gravel"].pk, world.bikes["city"].pk}
    final = StravaGear.objects.get(pk=world.gear.pk).bike_id
    last = next(key for key in ("gravel", "city") if world.bikes[key].pk == final)
    # The rides and their usage are those of linking the last bike alone.
    assert {key: value for key, value in observed(world, world.rides).items() if key in GEAR_RIDES + OTHER_RIDES} == \
        expected(world, last, "link")
    result = rebuild_usage(world.owner, dry_run=True)
    assert (result.created, result.updated, result.deleted) == (0, 0, 0)


def comparable(owner_ids):
    """rows() without the write times and the usage ids, which a usage deleted and created again changes."""
    rides, usage = rows(owner_ids)
    return ({pk: {column: value for column, value in row.items() if column != "updated_at"} for pk, row in rides.items()},
            sorted(row[:4] for row in usage),
            sorted(ItemUsage.objects.filter(owner_id__in=owner_ids).values_list(
                "ride_id", "item_id", "resolution", "field_provenance", *USAGE_METRICS)))


@pytest.mark.django_db
def test_relinking_and_going_back_leave_the_same_rides_and_usage(world):
    owners = [world.owner.pk, world.other.pk, world.third.pk]
    link_gear(world.owner, world.gear.pk, world.bikes["road"])
    linked = comparable(owners)
    link_gear(world.owner, world.gear.pk, world.bikes["gravel"])
    assert comparable(owners) != linked
    link_gear(world.owner, world.gear.pk, world.bikes["road"])
    assert comparable(owners) == linked
    link_gear(world.owner, world.gear.pk, None)
    link_gear(world.owner, world.gear.pk, world.bikes["road"])
    assert comparable(owners) == linked
