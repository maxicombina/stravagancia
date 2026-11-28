"""garage-054 B3 (DEP-03): Estadísticas never loads the JSON of each ItemUsage, and a usage reconstruction reads
its rides and their usages by chunks of RIDE_CHUNK rides, all in the caller's transaction under the owner lock.

Synthetic data only. Memory is Python's (tracemalloc), not the process RSS.
"""
import tracemalloc
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace

import pytest
from django.db import close_old_connections, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from .models import Bike, Category, Item, ItemUsage, Ride, UsageMaterializationState
from .ride_values import RIDE_FIELDS, USAGE_METRICS
from .services import usage as engine
from .services.installations import create_installation
from .services.ownership import _lock_owner, create_inventory
from .services.rides import create_manual_ride
from .services.statistics import statistics
from .services.strava_sources import rebuild_rides_locked
from .services.usage import rebuild_usage
from .services.usage_profiles import create_profile_history
from .tests_usage_materialization import instant, profile, ride, usage  # noqa: F401  (usage is a fixture)

MIB = 2 ** 20


def mounted(owner, *, rides, pieces=1, every_field=False):
    """`rides` rides in bulk on one bike, `pieces` items mounted on it, and the usage materialized by rebuild_usage."""
    now = timezone.now()
    bike = create_inventory(owner, Bike, name="Carretera")
    category = create_inventory(owner, Category, name="Transmisión")
    items = [create_inventory(owner, Item, name=f"Pieza {index}", category=category) for index in range(pieces)]
    for item in items:
        create_installation(owner, item=item, bike=bike, parent_item=None, started_at=now - timedelta(days=4 * 365),
                            ended_at=None, slot=None)
    stamp = now.isoformat()
    fields = RIDE_FIELDS if every_field else ("distance_m",)
    provenance = {field: {"kind": "manual", "source_id": None, "updated_at": stamp} for field in fields}
    Ride.objects.bulk_create([Ride(owner=owner, bike=bike, started_at=now - timedelta(days=1 + index, hours=index % 7),
                                   name=f"Salida {index}", sport_type="cycling", distance_m=Decimal(40000 + index),
                                   moving_time_s=Decimal(5400 + index), timer_time_s=Decimal(5600), elapsed_time_s=Decimal(6000),
                                   elevation_gain_m=Decimal(300 + index % 50), field_provenance=provenance)
                              for index in range(rides)])
    rebuild_usage(owner)
    assert UsageMaterializationState.objects.get(owner=owner).initialized_at is not None
    assert ItemUsage.objects.filter(owner=owner).count() == rides * pieces
    return SimpleNamespace(owner=owner, bike=bike, items=items)


def peak_mib(operation):
    tracemalloc.start()
    try:
        operation()
        _, top = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return top / MIB


def heavy_usage_selects(queries):
    return [query["sql"] for query in queries if query["sql"].lstrip().upper().startswith("SELECT")
            and 'FROM "garage_itemusage"' in query["sql"]
            and ('"garage_itemusage"."resolution"' in query["sql"] or '"garage_itemusage"."field_provenance"' in query["sql"])]


# --- Estadísticas (D3.1) ---------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_statistics_does_not_load_the_usage_json(django_user_model, client):
    owner = django_user_model.objects.create_user(username="stats-json-owner")
    bike = create_inventory(owner, Bike, name="Carretera")
    category = create_inventory(owner, Category, name="Transmisión")
    now = timezone.now()
    pieces = []
    for name in ("Cadena", "Casete", "Platos"):
        piece = create_inventory(owner, Item, name=name, category=category)
        create_installation(owner, item=piece, bike=bike, parent_item=None, started_at=now - timedelta(days=4 * 365),
                            ended_at=None, slot=None)
        pieces.append(piece)
    for index in range(30):
        days = 400 + index * 20 if index < 25 else 3 + index
        start = (now - timedelta(days=days)).replace(hour=8, minute=0, second=0, microsecond=0)
        create_manual_ride(owner, started_at=start, bike=bike, name=f"Salida {index}", sport_type="cycling",
                           distance_m=Decimal(40000 + index), moving_time_s=Decimal(5400))
    assert ItemUsage.objects.filter(owner=owner).count() == 90
    client.force_login(owner)
    client.cookies["garage_tz"] = "Europe/Madrid"
    with CaptureQueriesContext(connection) as queries:
        assert client.get(reverse("garage:statistics")).status_code == 200
        statistics(owner, item=pieces[0])
        statistics(owner, bike=bike)
        statistics(owner, category=category, started_from=now - timedelta(days=365))
    assert any('FROM "garage_itemusage"' in query["sql"] for query in queries.captured_queries)
    heavy = heavy_usage_selects(queries.captured_queries)
    assert not heavy, f"{len(heavy)} SELECT on garage_itemusage carry resolution/field_provenance: {heavy[0][:300]}"


@pytest.mark.django_db
def test_statistics_queries_do_not_grow_with_usage_rows(django_user_model):
    counts = {}
    for rides in (5, 30):
        data = mounted(django_user_model.objects.create_user(username=f"stats-queries-{rides}"), rides=rides)
        piece = data.items[0]
        calls = {"owner": lambda: statistics(data.owner), "item": lambda: statistics(data.owner, item=piece),
                 "bike": lambda: statistics(data.owner, bike=data.bike)}
        for name, call in calls.items():
            with CaptureQueriesContext(connection) as queries:
                report = call()
            row = next(row for row in report.rows if row.target.pk == piece.pk)
            # The usage rows were really read: every ride counts on the piece, its bike and its mount.
            assert row.observed[2].value == rides and row.observed[0].value is not None
            assert [block.metrics[2].value for block in (*row.bikes, *row.installations)] == [rides, rides]
            assert (row.summary is not None) == (name == "item")
            counts.setdefault(name, []).append(len(queries))
    assert all(small == large for small, large in counts.values()), counts


@pytest.mark.django_db
def test_statistics_peak_memory_with_1000_rides(django_user_model):
    # Before the fix (b8401e6 code), measured by this test: 78.5 MiB.
    data = mounted(django_user_model.objects.create_user(username="stats-memory"), rides=1000, pieces=6, every_field=True)
    report = None

    def run():
        nonlocal report
        report = statistics(data.owner)

    top = peak_mib(run)
    assert next(row for row in report.rows if row.target.pk == data.items[0].pk).observed[2].value == 1000
    assert top < 30, f"statistics() peaked at {top:.1f} MiB with 1000 rides and 6 pieces"


@pytest.mark.django_db
def test_full_rebuild_peak_memory_stays_low_with_a_long_history(django_user_model):
    # Before the fix (b8401e6 code), measured by this test: 88.0 MiB.
    data = mounted(django_user_model.objects.create_user(username="rebuild-memory"), rides=1000, pieces=6, every_field=True)
    result = None

    def run():
        nonlocal result
        result = rebuild_usage(data.owner)

    top = peak_mib(run)
    assert result.unchanged == 6000 and result.created == result.updated == result.deleted == 0
    assert top < 30, f"rebuild_usage() peaked at {top:.1f} MiB with 1000 rides and 6 pieces"


# --- Reconstruction by chunks (D3.2, D3.3) -----------------------------------------------------------------------


def snapshot(owner):
    rows = ItemUsage.objects.filter(owner=owner)
    return sorted(((str(row.ride_id), str(row.item_id)), row.started_at, row.bike_id, row.ride_count, row.resolution,
                   row.field_provenance, tuple(getattr(row, field) for field in USAGE_METRICS)) for row in rows), \
        {row.pk for row in rows}


def stale(usage):
    """Five rides in pk order: r0 changed, r1 with a stray usage, r2 and r3 without any usage (a chunk of 2 with none),
    r4 without a start but with its old usages. Another owner's stale usage must stay as it is."""
    profile(usage, [usage.helmet, usage.shoes])
    create_installation(usage.owner, item=usage.a, bike=usage.bike, started_at=instant())
    rides = sorted((ride(usage, day, bike=usage.bike) for day in (4, 5, 6, 7, 8)), key=lambda own: own.pk)
    assert ItemUsage.objects.filter(owner=usage.owner).count() == 15
    Ride.objects.filter(pk=rides[0].pk).update(moving_time_s=Decimal("4321.5"))
    sample = ItemUsage.objects.filter(ride=rides[1]).first()
    ItemUsage.objects.bulk_create([ItemUsage(owner=usage.owner, ride=rides[1], item=usage.b, started_at=sample.started_at,
                                             bike=usage.bike, distance_m=sample.distance_m, resolution=sample.resolution,
                                             field_provenance=sample.field_provenance)])
    ItemUsage.objects.filter(ride__in=rides[2:4]).delete()
    Ride.objects.filter(pk=rides[4].pk).update(started_at=None)
    category = create_inventory(usage.other, Category, name="Other parts")
    foreign_item = create_inventory(usage.other, Item, name="Other helmet", category=category)
    create_profile_history(usage.other, name="Other", items=[foreign_item], started_at=instant())
    create_manual_ride(usage.other, started_at=instant(5), distance_m=Decimal("1000"))
    ItemUsage.objects.filter(owner=usage.other).update(distance_m=Decimal("1"))
    return rides


def rebuilt(owner, monkeypatch, chunk, *, dry_run=False):
    """rebuild_usage with RIDE_CHUNK = chunk, in a savepoint that is undone: its result and the final state."""
    monkeypatch.setattr(engine, "RIDE_CHUNK", chunk)
    with transaction.atomic():
        result = rebuild_usage(owner, dry_run=dry_run)
        state = snapshot(owner)
        transaction.set_rollback(True)
    return result, state


def counters(result):
    return result.created, result.updated, result.deleted, result.unchanged


@pytest.mark.django_db
def test_chunked_rebuild_equals_one_chunk(usage, monkeypatch):
    rides = stale(usage)
    before, before_ids = snapshot(usage.owner)
    foreign = snapshot(usage.other)
    chunked, chunked_state = rebuilt(usage.owner, monkeypatch, 2)
    single, single_state = rebuilt(usage.owner, monkeypatch, 10_000)
    assert snapshot(usage.owner) == (before, before_ids)
    # The fixture really exercises every kind of delta, and a ride without a start.
    assert counters(single) == (6, 3, 4, 3)
    assert [plan.ride_id for plan in single.plans] == [own.pk for own in rides]
    assert single.plans[4].unknown_started_at and len(single.plans[4].delete_item_ids) == 3
    assert chunked.plans == single.plans and counters(chunked) == counters(single)
    assert chunked_state[0] == single_state[0]
    # Updated and unchanged usages keep their identity; only the created ones are new.
    assert chunked_state[1] & before_ids == single_state[1] & before_ids
    dry, dry_state = rebuilt(usage.owner, monkeypatch, 2, dry_run=True)
    assert dry.dry_run and dry.plans == single.plans and dry_state == (before, before_ids)
    assert snapshot(usage.other) == foreign


def selects(queries, table):
    return [query["sql"] for query in queries if query["sql"].lstrip().upper().startswith("SELECT")
            and f'FROM "{table}"' in query["sql"]]


def mentioned(sql, rides):
    return {own.pk for own in rides if str(own.pk) in sql or own.pk.hex in sql}


def full_rebuild(owner):
    return rebuild_usage(owner).plans


def all_locked(owner):
    with transaction.atomic():
        return engine._rebuild_all_locked(_lock_owner(owner))


def touched_locked(owner):
    with transaction.atomic():
        return rebuild_rides_locked(_lock_owner(owner), set(Ride.objects.filter(owner=owner).values_list("pk", flat=True)))


@pytest.mark.parametrize("entry", [full_rebuild, all_locked, touched_locked], ids=["rebuild_usage", "all_locked", "touched"])
@pytest.mark.django_db
def test_each_rebuild_chunk_reads_only_its_rides(usage, monkeypatch, entry):
    rides = stale(usage)
    monkeypatch.setattr(engine, "RIDE_CHUNK", 2)
    with CaptureQueriesContext(connection) as queries:
        plans = entry(usage.owner)
    assert [plan.ride_id for plan in plans] == [own.pk for own in rides]
    captured = queries.captured_queries
    # Each chunk loads the usages of its own rides only.
    loaded = [mentioned(sql, rides) for sql in selects(captured, "garage_itemusage") if '"garage_itemusage"."ride_id" IN (' in sql]
    assert len(loaded) == 3 and all(len(ids) <= 2 for ids in loaded), loaded
    assert set().union(*loaded) == {own.pk for own in rides}
    # ...and the sources of its own rides only, never every source of the owner (D3.2).
    sources = [mentioned(sql, rides) for sql in selects(captured, "garage_activitysource")]
    assert len(sources) == 3 and all(1 <= len(ids) <= 2 for ids in sources), sources
    assert set().union(*sources) == {own.pk for own in rides}
    # Each chunk locks and loads its own rides, never all of them at once.
    full = [sql for sql in selects(captured, "garage_ride") if '"garage_ride"."field_provenance"' in sql]
    assert len(full) == 3 and all(sql.rstrip().upper().endswith("FOR UPDATE") for sql in full), full
    assert all(len(mentioned(sql, rides)) <= 2 for sql in full)
    # The owner's resolution context is loaded once for every chunk.
    assert len(selects(captured, "garage_installation")) == 1


@pytest.mark.parametrize(("rides", "chunks"), [(0, 0), (200, 1), (201, 2), (401, 3)])
@pytest.mark.django_db
def test_rebuild_chunk_boundaries_with_the_real_chunk(usage, rides, chunks):
    assert engine.RIDE_CHUNK == 200
    if rides:
        profile(usage, [usage.helmet])
        provenance = {"distance_m": {"kind": "manual", "source_id": None, "updated_at": instant().isoformat()}}
        Ride.objects.bulk_create([Ride(owner=usage.owner, started_at=instant() + timedelta(minutes=index),
                                       distance_m=Decimal("1000"), field_provenance=provenance) for index in range(rides)])
    with CaptureQueriesContext(connection) as queries:
        result = rebuild_usage(usage.owner)
    assert len(result.plans) == rides and result.created == rides and result.updated == result.deleted == 0
    assert ItemUsage.objects.filter(owner=usage.owner).count() == rides
    loads = [sql for sql in selects(queries.captured_queries, "garage_itemusage") if '"garage_itemusage"."ride_id" IN (' in sql]
    locks = [sql for sql in selects(queries.captured_queries, "garage_ride") if '"garage_ride"."field_provenance"' in sql]
    assert len(loads) == len(locks) == chunks
    assert len(selects(queries.captured_queries, "garage_installation")) == (1 if rides else 0)
    if not rides:
        assert result.plans == ()
    repeated = rebuild_usage(usage.owner)
    assert repeated.unchanged == rides and repeated.created == repeated.updated == repeated.deleted == 0


@pytest.mark.django_db
def test_a_rebuild_by_ids_never_touches_another_owners_rides(usage, monkeypatch):
    rides = stale(usage)
    foreign_ids = set(Ride.objects.filter(owner=usage.other).values_list("pk", flat=True))
    foreign = snapshot(usage.other)
    monkeypatch.setattr(engine, "RIDE_CHUNK", 2)
    with transaction.atomic():
        plans = rebuild_rides_locked(_lock_owner(usage.owner), {own.pk for own in rides} | foreign_ids)
    assert foreign_ids and [plan.ride_id for plan in plans] == [own.pk for own in rides]
    assert snapshot(usage.other) == foreign


@pytest.mark.django_db
def test_a_touched_rebuild_without_rides_marks_nothing(usage):
    """No ride touched and none in the history: nothing is rebuilt and the usage is not marked as initialized."""
    with transaction.atomic():
        assert rebuild_rides_locked(_lock_owner(usage.owner), set()) == ()
    assert not UsageMaterializationState.objects.filter(owner=usage.owner, initialized_at__isnull=False).exists()


@pytest.mark.parametrize(("own", "strays", "marks"), [(2, ("gone", "foreign"), True), (1, ("gone",), False)],
                         ids=["every-ride-and-strays", "one-of-two-and-a-stray"])
@pytest.mark.django_db
def test_a_touched_rebuild_marks_only_when_it_rebuilds_every_ride_of_the_owner(usage, own, strays, marks):
    """The touched set may hold ids that are not the owner's rides (one already gone, another owner's). They never
    count: every ride of the owner rebuilt marks the usage as initialized, even with strays; one ride of two does
    not, even when the strays make the set as large as the history (D3.2)."""
    rides = [ride(usage, day) for day in (4, 5)]
    foreign = create_manual_ride(usage.other, started_at=instant(4), distance_m=Decimal("1000"))
    UsageMaterializationState.objects.filter(owner=usage.owner).update(initialized_at=None)
    assert not UsageMaterializationState.objects.filter(owner=usage.owner, initialized_at__isnull=False).exists()
    chosen = {each.pk for each in rides[:own]}
    stray = {"gone": uuid.uuid4(), "foreign": foreign.pk}
    with transaction.atomic():
        plans = rebuild_rides_locked(_lock_owner(usage.owner), chosen | {stray[name] for name in strays})
    assert len(plans) == own and {plan.ride_id for plan in plans} == chosen
    assert UsageMaterializationState.objects.filter(owner=usage.owner, initialized_at__isnull=False).exists() is marks


@pytest.mark.django_db
def test_a_cut_in_the_second_chunk_writes_nothing(usage, monkeypatch):
    stale(usage)
    before = snapshot(usage.owner)
    reference, reference_state = rebuilt(usage.owner, monkeypatch, 2)
    planned = []
    written_before_the_cut = []
    original = engine._plan_ride

    def cut(owner, own, *args, **kwargs):
        planned.append(own.pk)
        if len(planned) == 3:
            written_before_the_cut.append(snapshot(usage.owner) != before)
            raise SystemExit("cut")
        return original(owner, own, *args, **kwargs)

    monkeypatch.setattr(engine, "_plan_ride", cut)
    with pytest.raises(SystemExit):
        rebuild_usage(usage.owner)
    # The first chunk was written, and the cut undid it with everything else.
    assert written_before_the_cut == [True]
    assert snapshot(usage.owner) == before
    monkeypatch.setattr(engine, "_plan_ride", original)
    again = rebuild_usage(usage.owner)
    assert again.plans == reference.plans and snapshot(usage.owner)[0] == reference_state[0]


@pytest.mark.django_db(transaction=True)
def test_two_chunked_rebuilds_at_once_are_ordered_by_the_owner_lock(usage, monkeypatch):
    stale(usage)
    monkeypatch.setattr(engine, "RIDE_CHUNK", 2)
    barrier = Barrier(2)

    def operate():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return rebuild_usage(usage.owner)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [future.result(timeout=30) for future in [pool.submit(operate) for _ in range(2)]]
    first, second = sorted(results, key=lambda result: result.unchanged)
    assert counters(first) == (6, 3, 4, 3)
    assert counters(second) == (0, 0, 0, 12)
    assert ItemUsage.objects.filter(owner=usage.owner).count() == 12
    assert not ItemUsage.objects.filter(owner=usage.owner, item=usage.b).exists()
