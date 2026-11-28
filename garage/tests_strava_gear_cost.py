"""What a Strava gear costs, whatever the number of its rides (garage-054 B1 and B2, DEP-01 and DEP-02).

B1: `retired` mirrors Strava and decides no field of a ride, so the sync after a bike is retired on Strava (or brought
back) costs what a sync without changes costs, whatever the number of rides of that gear, and no slow
recalculation can be cut by the server's timeout and started again on every sync.
B2: linking a gear to a bike after «Importar histórico», changing that bike or removing it recalculates the gear's
rides in a bounded number of queries, so it ends before the server's timeout. Synthetic data only: a FakeStrava
(no HTTP), 40 Strava rides of one gear and two bikes with two mounted parts each.
"""
from contextlib import contextmanager
from datetime import timedelta
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.db import connection
from django.utils import timezone

from .models import Bike, Category, Item, ItemUsage, Ride, StravaGear, UsageMaterializationState
from .ride_values import RIDE_FIELDS
from .services import strava_client, strava_sources, strava_sync, usage
from .services.installations import create_installation
from .services.ownership import create_inventory
from .services.strava_sources import link_gear
from .services.strava_sync import resume_strava_import, start_strava_import, sync_now
from .tests_strava_client import ATHLETE, FakeResponse, FakeStrava

RIDES = 40
# Saving one gear with its validation is about 8 queries; a recalculation is about 60 per ride (2,400 here).
GEAR_SAVE_BUDGET = 12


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


@pytest.fixture
def imported(db, django_user_model, settings):
    strava_sync._workers.clear()
    owner = django_user_model.objects.create_user(username="gear-cost-owner")
    settings.GARAGE_STRAVA_USER = owner.username
    road = create_inventory(owner, Bike, name="Carretera")
    gravel = create_inventory(owner, Bike, name="Gravel")
    category = create_inventory(owner, Category, name="Transmisión")
    long_ago = timezone.now() - timedelta(days=800)
    for bike in (road, gravel):
        for name in ("Cadena", "Casete"):
            piece = create_inventory(owner, Item, name=f"{name} {bike.name}", category=category)
            create_installation(owner, item=piece, bike=bike, parent_item=None, started_at=long_ago, ended_at=None, slot=None)
    fake = FakeStrava()
    now = timezone.now()
    for index in range(RIDES):  # older than the 7 days «Sincronizar ahora» reads again
        start = (now - timedelta(days=10 + index)).replace(hour=17, minute=30, second=0, microsecond=0)
        fake.add(30_000 + index, start=start, gear="b1", distance=f"{30000 + index * 37}.0", moving="3900")
    with fake.serving():
        run = start_strava_import(owner, after=now - timedelta(days=400), budget=5)
        while run.state != "completed":
            run = resume_strava_import(owner, run.pk, budget=5)
    assert Ride.objects.filter(owner=owner).count() == RIDES
    yield SimpleNamespace(owner=owner, road=road, gravel=gravel, fake=fake, gear=StravaGear.objects.get(owner=owner, gear_id="b1"))
    strava_sync._workers.clear()


def snapshot(owner):
    rides = list(Ride.objects.filter(owner=owner).order_by("pk").values("pk", *[f if f != "bike" else "bike_id" for f in RIDE_FIELDS],
                                                                       "field_provenance", "updated_at"))
    usage = list(ItemUsage.objects.filter(owner=owner).order_by("ride_id", "item_id")
                 .values("pk", "ride_id", "item_id", "bike_id", "distance_m", "started_at", "field_provenance", "updated_at"))
    return rides, usage


def synced(imported):
    """Queries of one «Sincronizar ahora», which must end without an error."""
    with imported.fake.serving(), counting() as counter:
        result = sync_now(imported.owner)
    assert result.error == ""
    return counter.count


def strava_says(imported, *, name="Strava Gravel", retired):
    imported.fake.bikes = [{"id": "b1", "name": name, "retired": retired}]


def gear_row(imported):
    return StravaGear.objects.filter(pk=imported.gear.pk).values_list("name", "retired", "bike_id").get()


def already_retired(imported):
    """The gear retired on Strava and in Garage, without a sync (that sync is what is measured)."""
    StravaGear.objects.filter(pk=imported.gear.pk).update(retired=True)
    strava_says(imported, retired=True)


@pytest.mark.django_db
def test_retiring_a_bike_on_strava_costs_what_a_sync_without_changes_costs(imported):
    link_gear(imported.owner, imported.gear.pk, imported.road)
    synced(imported)  # warm-up
    plain = synced(imported)
    strava_says(imported, retired=True)
    retiring = synced(imported)
    assert gear_row(imported) == ("Strava Gravel", True, imported.road.pk)
    assert retiring - plain <= GEAR_SAVE_BUDGET, f"retiring on Strava: {retiring} queries, a sync without changes {plain}"


@pytest.mark.django_db
def test_unretiring_a_bike_on_strava_costs_what_a_sync_without_changes_costs(imported):
    link_gear(imported.owner, imported.gear.pk, imported.road)
    already_retired(imported)
    synced(imported)  # warm-up
    plain = synced(imported)
    strava_says(imported, retired=False)
    unretiring = synced(imported)
    assert gear_row(imported) == ("Strava Gravel", False, imported.road.pk)
    assert unretiring - plain <= GEAR_SAVE_BUDGET, f"unretiring on Strava: {unretiring} queries, a sync without changes {plain}"


@pytest.mark.django_db
def test_retiring_on_strava_changes_no_ride(imported):
    link_gear(imported.owner, imported.gear.pk, imported.road)
    before = snapshot(imported.owner)
    strava_says(imported, retired=True)
    synced(imported)
    assert gear_row(imported) == ("Strava Gravel", True, imported.road.pk)
    assert snapshot(imported.owner) == before


@pytest.mark.django_db
def test_retiring_on_strava_never_starts_a_recalculation(imported):
    """gunicorn --timeout 60 ends a request with SystemExit: no recalculation may start, and `retired` is kept."""
    link_gear(imported.owner, imported.gear.pk, imported.road)
    strava_says(imported, retired=True)
    calls = []

    def killed(*args, **kwargs):
        calls.append(1)
        raise SystemExit("WORKER TIMEOUT (simulated)")

    with imported.fake.serving(), patch.object(strava_sources, "_recalculate_rides", side_effect=killed):
        for _ in range(2):  # the button, then the next day's sync-all
            try:
                sync_now(imported.owner)
            except SystemExit:
                pass
    assert (len(calls), gear_row(imported)[1]) == (0, True), f"recalculations started: {len(calls)}"


# The other changes of a gear on Strava (garage-054 B1 §4): the same flat cost, the same untouched rides.

CHANGES = {
    "unretire": (("Strava Gravel", True), ("Strava Gravel", False)),
    "rename": (("Strava Gravel", False), ("Gravel vieja", False)),
    "rename_and_retire": (("Strava Gravel", False), ("Gravel vieja", True)),
    "rename_and_unretire": (("Strava Gravel", True), ("Gravel vieja", False)),
}


@pytest.mark.django_db
@pytest.mark.parametrize("change", sorted(CHANGES))
def test_every_change_of_a_gear_on_strava_is_saved_at_a_flat_cost_and_changes_no_ride(imported, change):
    (old_name, old_retired), (new_name, new_retired) = CHANGES[change]
    link_gear(imported.owner, imported.gear.pk, imported.road)
    StravaGear.objects.filter(pk=imported.gear.pk).update(name=old_name, retired=old_retired)
    strava_says(imported, name=old_name, retired=old_retired)
    synced(imported)  # warm-up
    plain = synced(imported)
    before = snapshot(imported.owner)
    strava_says(imported, name=new_name, retired=new_retired)
    changed = synced(imported)
    assert gear_row(imported) == (new_name, new_retired, imported.road.pk)
    assert snapshot(imported.owner) == before
    assert changed - plain <= GEAR_SAVE_BUDGET, f"{change}: {changed} queries, a sync without changes {plain}"


@pytest.mark.django_db
def test_retiring_on_strava_leaves_the_usage_state_as_it_was(imported):
    """Every ride of the owner is of that gear: retiring used to mark the usage as initialized; now it touches nothing."""
    link_gear(imported.owner, imported.gear.pk, imported.road)
    UsageMaterializationState.objects.filter(owner=imported.owner).update(initialized_at=None)
    strava_says(imported, retired=True)
    synced(imported)
    assert gear_row(imported)[1] is True
    assert UsageMaterializationState.objects.filter(owner=imported.owner, initialized_at__isnull=False).count() == 0


@pytest.mark.django_db
def test_a_sync_cut_after_the_gear_keeps_the_gear_and_the_next_sync_repeats_nothing(imported):
    """The gear's transaction ends before the pages are read: a cut while reading them keeps `retired`."""
    link_gear(imported.owner, imported.gear.pk, imported.road)
    synced(imported)  # warm-up
    plain = synced(imported)
    before = snapshot(imported.owner)
    strava_says(imported, retired=True)
    with imported.fake.serving(), patch.object(strava_client.StravaClient, "activities",
                                               side_effect=SystemExit("WORKER TIMEOUT (simulated)")):
        with pytest.raises(SystemExit):
            sync_now(imported.owner)
    assert gear_row(imported) == ("Strava Gravel", True, imported.road.pk)
    after_cut = synced(imported)
    assert after_cut - plain <= GEAR_SAVE_BUDGET, f"after the cut: {after_cut} queries, a sync without changes {plain}"
    assert snapshot(imported.owner) == before


# Linking, changing and removing the bike of a gear after the history (garage-054 B2) -----------------------------

# The whole operation: the owner's lock, the gear and its validation, one read of the gear's rides, the batch (the
# owner's links and bikes once, then per chunk of rides one read of the rides, one of their sources and one write) and
# one usage rebuild. Ride by ride it was about 60 queries per ride (2,393 here).
LINK_BUDGET = 60
# 40 and 120 rides fit in one chunk: what may grow is a write batch of rides or of usages, never a query per ride.
GROWTH_BUDGET = 4


def count_by_bike(rows):
    counts = {}
    for bike in rows.values_list("bike_id", flat=True):
        counts[bike] = counts.get(bike, 0) + 1
    return counts


def bikes_of_rides(imported):
    return count_by_bike(Ride.objects.filter(owner=imported.owner))


def bikes_of_usage(imported):
    return count_by_bike(ItemUsage.objects.filter(owner=imported.owner))


def linked(imported, bike):
    with counting() as counter:
        link_gear(imported.owner, imported.gear.pk, bike)
    assert gear_row(imported)[2] == (bike.pk if bike else None)
    return counter.count


@pytest.mark.django_db
def test_linking_a_gear_after_the_history_is_bounded(imported):
    queries = linked(imported, imported.road)
    # Every ride takes the bike, and the usage of its two mounted parts.
    assert bikes_of_rides(imported) == {imported.road.pk: RIDES}
    assert bikes_of_usage(imported) == {imported.road.pk: 2 * RIDES}
    assert queries <= LINK_BUDGET, f"link_gear: {queries} queries for {RIDES} rides"


@pytest.mark.django_db
def test_changing_the_bike_of_a_linked_gear_is_bounded(imported):
    link_gear(imported.owner, imported.gear.pk, imported.road)
    queries = linked(imported, imported.gravel)
    assert bikes_of_rides(imported) == {imported.gravel.pk: RIDES}
    assert bikes_of_usage(imported) == {imported.gravel.pk: 2 * RIDES}
    assert queries <= LINK_BUDGET, f"link_gear (change of bike): {queries} queries for {RIDES} rides"


@pytest.mark.django_db
def test_unlinking_a_gear_is_bounded(imported):
    link_gear(imported.owner, imported.gear.pk, imported.road)
    queries = linked(imported, None)
    # Without a bike the rides have no mounted part: no usage is left.
    assert bikes_of_rides(imported) == {None: RIDES}
    assert bikes_of_usage(imported) == {}
    assert queries <= LINK_BUDGET, f"link_gear (unlink): {queries} queries for {RIDES} rides"


def import_more(imported, count):
    """`count` more Strava rides of the same gear, imported like the first ones."""
    now = timezone.now()
    first = Ride.objects.filter(owner=imported.owner).count()
    for index in range(first, first + count):
        start = (now - timedelta(days=10 + index)).replace(hour=17, minute=30, second=0, microsecond=0)
        imported.fake.add(30_000 + index, start=start, gear="b1", distance=f"{30000 + index * 37}.0", moving="3900")
    with imported.fake.serving():
        run = start_strava_import(imported.owner, after=now - timedelta(days=400), budget=5)
        while run.state != "completed":
            run = resume_strava_import(imported.owner, run.pk, budget=5)
    assert Ride.objects.filter(owner=imported.owner).count() == first + count


@pytest.mark.django_db
def test_link_cost_does_not_grow_with_rides(imported):
    assert usage.RIDE_CHUNK >= 3 * RIDES, "both sizes fit in one chunk"
    forty = linked(imported, imported.road)
    link_gear(imported.owner, imported.gear.pk, None)
    import_more(imported, 2 * RIDES)
    hundred_and_twenty = linked(imported, imported.road)
    assert bikes_of_rides(imported) == {imported.road.pk: 3 * RIDES}
    assert bikes_of_usage(imported) == {imported.road.pk: 6 * RIDES}
    assert hundred_and_twenty - forty <= GROWTH_BUDGET, f"{RIDES} rides: {forty} queries; {3 * RIDES} rides: {hundred_and_twenty}"


# Shapes of GET /athlete `bikes` and other owners (B1 §4: as before the fix). A light fixture: no rides.

@pytest.fixture
def gear_owner(db, django_user_model, settings):
    strava_sync._workers.clear()
    owner = django_user_model.objects.create_user(username="gear-shape-owner")
    other = django_user_model.objects.create_user(username="gear-shape-other")
    settings.GARAGE_STRAVA_USER = owner.username
    fake = FakeStrava(bikes=[{"id": "b1", "name": "Strava Gravel", "retired": True}])
    with fake.serving():
        assert sync_now(owner).error == ""
    StravaGear.objects.create(owner=other, gear_id="b1", name="Ajena", retired=False)
    yield SimpleNamespace(owner=owner, other=other, fake=fake)
    strava_sync._workers.clear()


def gears(owner):
    return sorted(StravaGear.objects.filter(owner=owner).values_list("gear_id", "name", "retired"))


def athlete_answers(fake, **fields):
    """GET /athlete answers once with these fields (a missing key stays missing)."""
    fake.script("/athlete", FakeResponse(200, json.dumps({"id": ATHLETE, "firstname": "Ana", "lastname": "Prueba", **fields})))


SHAPES = {
    "absent": {},
    "null": {"bikes": None},
    "text": {"bikes": "b1"},
    "object": {"bikes": {"id": "b1", "name": "Otra", "retired": False}},
    "empty": {"bikes": []},
    "invalid_entries": {"bikes": [None, "b1", ["b1"], {"id": 7, "retired": False}, {"name": "Sin id", "retired": False},
                                  {"id": "b 1", "retired": False}, {"id": "b" * 41, "retired": False}]},
}


@pytest.mark.django_db
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_unusable_bikes_from_strava_change_no_gear(gear_owner, shape):
    athlete_answers(gear_owner.fake, **SHAPES[shape])
    with gear_owner.fake.serving():
        assert sync_now(gear_owner.owner).error == ""
    assert gears(gear_owner.owner) == [("b1", "Strava Gravel", True)]
    assert gears(gear_owner.other) == [("b1", "Ajena", False)]


@pytest.mark.django_db
@pytest.mark.parametrize("retired", ["absent", None, "false", 0, 1])
def test_a_missing_or_non_boolean_retired_keeps_it_and_saves_the_name(gear_owner, retired):
    entry = {"id": "b1", "name": " Gravel vieja "}
    if retired != "absent":
        entry["retired"] = retired
    athlete_answers(gear_owner.fake, bikes=[entry])
    with gear_owner.fake.serving():
        assert sync_now(gear_owner.owner).error == ""
    assert gears(gear_owner.owner) == [("b1", "Gravel vieja", True)]


@pytest.mark.django_db
def test_a_new_gear_already_retired_is_created_retired_and_other_owners_keep_theirs(gear_owner):
    gear_owner.fake.bikes = [{"id": "b1", "name": "Strava Gravel", "retired": False}, {"id": "b2", "name": "Vieja", "retired": True}]
    with gear_owner.fake.serving():
        assert sync_now(gear_owner.owner).error == ""
    assert gears(gear_owner.owner) == [("b1", "Strava Gravel", False), ("b2", "Vieja", True)]
    assert StravaGear.objects.get(owner=gear_owner.owner, gear_id="b2").bike_id is None
    assert gears(gear_owner.other) == [("b1", "Ajena", False)]
