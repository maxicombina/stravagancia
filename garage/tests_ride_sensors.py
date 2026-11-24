"""garage-051 B8: sensors and Strava's estimates as ride fields (spec §6.2, D11, D13).

The seven new fields follow precedence and provenance like any other source field, but
they are not RIDE_METRICS: they never decide «pending», never flow to ItemUsage or
maintenance, and a correction of only one of them does not keep a Strava ride. Only the
temperature may be negative; the two estimates are never corrected by hand.
Synthetic values only.
"""
from dataclasses import replace
from datetime import datetime, timezone as datetime_timezone
from decimal import Decimal
import json

import pytest
from django.core.exceptions import ValidationError
from django.db import transaction

from .importers.fit import PARSER_VERSION
from .models import ActivitySource, ItemUsage, MaintenanceRule, Ride, ServiceType
from .presentation import wear
from .ride_values import (CORE_METRICS, RIDE_FIELDS, RIDE_METRICS, SOURCE_FIELDS, USAGE_METRICS, decode_manual, encode_manual,
                          validate_provenance)
from .services.installations import create_installation
from .services.maintenance import save_maintenance
from .services.maintenance_due import maintenance_due
from .services.ownership import InventoryWriteError, _lock_owner
from .services.rides import clear_manual_corrections, correct_ride, create_manual_ride, import_fit_session, withdraw_source
from .services.strava_sources import (MEASUREMENT_FIELDS, StravaBatch, parse_activity, rebuild_rides_locked,
                                      remove_strava_data)
from .services.usage import rebuild_usage
from .tests_strava_client import activity_text, at
from .tests_strava_sources import fit, g, item, store, strava_source  # noqa: F401 (fixture g)

# Spec §6.2, in its order.
SENSORS = ("max_speed_mps", "average_heart_rate_bpm", "max_heart_rate_bpm", "average_cadence_rpm")
TEMPERATURE = "average_temperature_c"
ESTIMATED = ("estimated_average_power_w", "estimated_energy_kj")
NEW_FIELDS = (*SENSORS, TEMPERATURE, *ESTIMATED)
MEASURED = (*SENSORS, TEMPERATURE)
LONG_AGO = datetime(2020, 1, 1, tzinfo=datetime_timezone.utc)
# What a Strava detail could bring (B11 reads it; here the observation is built by hand).
DETAIL = {"max_speed_mps": Decimal("15.200"), "average_heart_rate_bpm": Decimal("141.500"), "max_heart_rate_bpm": Decimal("178.000"),
          "average_cadence_rpm": Decimal("84.300"), "average_temperature_c": Decimal("-3.500"),
          "estimated_average_power_w": Decimal("162.400"), "estimated_energy_kj": Decimal("845.100")}


def new(obj):
    return {field: getattr(obj, field) for field in NEW_FIELDS}


def store_observed(g, activity_id, *, start, **extra):
    """Store a Strava activity whose observation also carries some of the new fields."""
    observation = parse_activity(json.loads(activity_text(activity_id, start=start), parse_float=Decimal))
    observation = replace(observation, values={**observation.values, **extra})
    with transaction.atomic():
        locked = _lock_owner(g.owner)
        touched = set()
        outcome = StravaBatch(locked, g.account, [observation]).store(observation, touched)
        rebuild_rides_locked(locked, touched)
    return outcome


# Tuples (D13) -------------------------------------------------------------------

def test_the_seven_are_source_fields_but_not_measurements_of_usage():
    assert SOURCE_FIELDS[-7:] == NEW_FIELDS, "at the end of SOURCE_FIELDS, in the order of §6.2"
    assert set(NEW_FIELDS) <= set(RIDE_FIELDS)
    for group in (CORE_METRICS, USAGE_METRICS, RIDE_METRICS, MEASUREMENT_FIELDS):
        assert not set(NEW_FIELDS) & set(group)
    validate_provenance({field: {"kind": "unknown", "source_id": None, "updated_at": None} for field in NEW_FIELDS})


# Validation ---------------------------------------------------------------------

@pytest.mark.django_db
def test_temperature_may_be_negative_the_others_may_not(g):
    ride = Ride(owner=g.owner, started_at=at(), average_temperature_c="-3.5", max_speed_mps="15.2", estimated_energy_kj=Decimal("0"))
    ride.full_clean()
    assert (str(ride.average_temperature_c), str(ride.max_speed_mps), str(ride.estimated_energy_kj)) == ("-3.500", "15.200", "0.000")
    for value, exact in (("-100", "-100.000"), ("100", "100.000"), ("0", "0.000"), ("-0", "0.000"), ("-0.001", "-0.001")):
        ride.average_temperature_c = value
        ride.full_clean()
        assert str(ride.average_temperature_c) == exact
    for value in ("-100.001", "100.001", "3.5555", -3.5, "nan", True):
        ride.average_temperature_c = value
        with pytest.raises(ValidationError) as caught:
            ride.full_clean()
        assert set(caught.value.message_dict) == {TEMPERATURE}, value
    ride.average_temperature_c = None
    for field in (*SENSORS, *ESTIMATED):
        for value in ("-1", "-0.001", 1.5, "1.0001"):
            setattr(ride, field, value)
            with pytest.raises(ValidationError) as caught:
                ride.full_clean()
            assert set(caught.value.message_dict) == {field}, (field, value)
        setattr(ride, field, None)
    # The same rules for a correction typed by hand.
    assert encode_manual({TEMPERATURE: Decimal("-3.5"), "average_heart_rate_bpm": "141.5", "max_speed_mps": None}) == {
        TEMPERATURE: "-3.500", "average_heart_rate_bpm": "141.500", "max_speed_mps": None}
    assert decode_manual({TEMPERATURE: "-3.500", "max_heart_rate_bpm": "178.000"}) == {
        TEMPERATURE: Decimal("-3.500"), "max_heart_rate_bpm": Decimal("178.000")}
    for broken in ({TEMPERATURE: "-100.001"}, {TEMPERATURE: "3.5555"}, {TEMPERATURE: -3.5}, {"average_cadence_rpm": "-1"},
                   {"max_speed_mps": 15.2}):
        with pytest.raises(ValidationError):
            encode_manual(broken)
    with pytest.raises(ValidationError):
        decode_manual({TEMPERATURE: -3})  # stored decimals are exact strings
    with pytest.raises(ValidationError):
        decode_manual({TEMPERATURE: "-100.001"})
    ride = create_manual_ride(g.owner, started_at=at(), average_temperature_c=Decimal("-30"))
    assert ride.average_temperature_c == Decimal("-30") and ride.field_provenance[TEMPERATURE]["kind"] == "manual"
    with pytest.raises(InventoryWriteError):
        correct_ride(g.owner, ride.pk, average_heart_rate_bpm=Decimal("-1"))


@pytest.mark.django_db
def test_clean_checks_them_even_when_a_form_leaves_them_out(g):
    """Like the measurements: Ride.clean() checks every decimal, also one excluded from clean_fields()."""
    for field, broken in (("distance_m", "-1"), ("average_heart_rate_bpm", "-1"), (TEMPERATURE, "-100.001"),
                          ("estimated_energy_kj", "1.0001")):
        ride = Ride(owner=g.owner, started_at=at(), **{field: broken})
        with pytest.raises(ValidationError) as caught:
            ride.full_clean(exclude=[field])
        assert set(caught.value.message_dict) == {field}
    ride = Ride(owner=g.owner, started_at=at(), average_temperature_c="-3.5")
    ride.full_clean(exclude=[TEMPERATURE])
    assert str(ride.average_temperature_c) == "-3.500"


@pytest.mark.django_db
def test_estimated_fields_cannot_be_corrected_by_hand(g):
    store(g, 31, start=at())
    ride = strava_source(31).ride
    corrected = correct_ride(g.owner, ride.pk, average_heart_rate_bpm=Decimal("150"), average_cadence_rpm=None)
    assert corrected.average_heart_rate_bpm == Decimal("150") and corrected.manual_overrides["average_cadence_rpm"] is None
    assert corrected.field_provenance["average_heart_rate_bpm"]["kind"] == "manual"
    for field in ESTIMATED:
        for value in (Decimal("100"), None):
            with pytest.raises(InventoryWriteError):
                correct_ride(g.owner, ride.pk, **{field: value})
            with pytest.raises(InventoryWriteError):
                create_manual_ride(g.owner, started_at=at(2), **{field: value})
            with pytest.raises(ValidationError):
                encode_manual({field: value})
        with pytest.raises(ValidationError):
            decode_manual({field: "100.000"})
    ride.refresh_from_db()
    assert not set(ESTIMATED) & set(ride.manual_overrides)
    # A stored correction of an estimate is invalid data, never a correction.
    ride.manual_overrides = {**ride.manual_overrides, "estimated_energy_kj": "100.000"}
    with pytest.raises(ValidationError) as caught:
        ride.full_clean()
    assert "manual_overrides" in caught.value.message_dict
    assert Ride.objects.count() == 1


# Precedence and provenance ------------------------------------------------------

@pytest.mark.django_db
def test_new_fields_follow_source_precedence_and_provenance(g):
    ride, fit_source = fit(g, at())
    assert new(fit_source) == dict.fromkeys(NEW_FIELDS)
    assert store_observed(g, 32, start=at(), **DETAIL).kind == "imported"
    source = strava_source(32)
    ride = Ride.objects.get()
    assert source.ride_id == ride.pk and new(source) == DETAIL
    # FIT measures the distance; its unknown sensors let Strava's through.
    assert new(ride) == DETAIL
    assert ride.field_provenance["distance_m"]["source_id"] == str(fit_source.pk)
    stamp = source.observations_updated_at.isoformat()
    assert all(ride.field_provenance[field] == {"kind": "strava", "source_id": str(source.pk), "updated_at": stamp}
               for field in NEW_FIELDS)
    # A correction typed by hand beats Strava, also after a newer observation.
    ride = correct_ride(g.owner, ride.pk, average_heart_rate_bpm=Decimal("139"), average_temperature_c=None)
    assert (ride.average_heart_rate_bpm, ride.average_temperature_c) == (Decimal("139"), None)
    assert ride.field_provenance["average_heart_rate_bpm"]["kind"] == ride.field_provenance[TEMPERATURE]["kind"] == "manual"
    assert ride.field_provenance["max_heart_rate_bpm"]["kind"] == "strava"
    newer = {**DETAIL, "average_heart_rate_bpm": Decimal("144"), TEMPERATURE: Decimal("2"), "estimated_energy_kj": Decimal("900")}
    assert store_observed(g, 32, start=at(), **newer).kind == "updated"
    ride = Ride.objects.get()
    assert (ride.average_heart_rate_bpm, ride.average_temperature_c, ride.estimated_energy_kj) == (Decimal("139"), None, Decimal("900"))
    ride = clear_manual_corrections(g.owner, ride.pk, fields=["average_heart_rate_bpm", TEMPERATURE])
    assert (ride.average_heart_rate_bpm, ride.average_temperature_c) == (Decimal("144"), Decimal("2"))
    assert {ride.field_provenance[field]["kind"] for field in NEW_FIELDS} == {"strava"}
    # Without the Strava source, nothing is known: FIT does not read them (D16).
    ride = withdraw_source(g.owner, strava_source(32).pk)
    assert new(ride) == dict.fromkeys(NEW_FIELDS)
    assert {ride.field_provenance[field]["kind"] for field in NEW_FIELDS} == {"unknown"}


@pytest.mark.django_db
def test_a_strava_observation_without_the_new_keys_keeps_them(g):
    """D14 from B8 on: today's reader brings no new key, so it neither compares nor overwrites them."""
    assert store_observed(g, 33, start=at(), **DETAIL).kind == "imported"
    stamp = strava_source(33).observations_updated_at
    assert set(parse_activity(json.loads(activity_text(33, start=at()), parse_float=Decimal)).values).isdisjoint(NEW_FIELDS)
    assert store(g, 33, start=at()).kind == "unchanged"
    assert new(strava_source(33)) == DETAIL and strava_source(33).observations_updated_at == stamp
    assert store(g, 33, start=at(), name="Otra").kind == "updated"
    assert new(strava_source(33)) == DETAIL and new(Ride.objects.get()) == DETAIL


@pytest.mark.django_db
def test_a_ride_kept_only_by_a_heart_rate_correction_is_removed_with_strava(g):
    store(g, 34, start=at())
    store(g, 35, start=at(2))
    store(g, 36, start=at(3))
    pulse, distance, name = (strava_source(number).ride for number in (34, 35, 36))
    correct_ride(g.owner, pulse.pk, average_heart_rate_bpm=Decimal("150"), max_heart_rate_bpm=Decimal("180"),
                 average_temperature_c=Decimal("-2"))
    correct_ride(g.owner, distance.pk, distance_m=Decimal("31000"))
    correct_ride(g.owner, name.pk, name="Solo el nombre")
    result = remove_strava_data(g.owner)
    assert (result.deleted_rides, result.kept_rides) == (2, 1)
    assert list(Ride.objects.values_list("pk", flat=True)) == [distance.pk]


@pytest.mark.django_db
def test_a_fit_snapshot_leaves_them_unknown_and_reimporting_is_unchanged(g):
    observations = {"started_at": at(), "sport_type": "cycling", "distance_m": Decimal("30000"), "moving_time_s": Decimal("3600")}
    ride, source = import_fit_session(g.owner, file_hash="e" * 64, session_index=0, parser_version=PARSER_VERSION,
                                      observations=observations)
    assert new(source) == new(ride) == dict.fromkeys(NEW_FIELDS)
    assert {ride.field_provenance[field]["kind"] for field in NEW_FIELDS} == {"unknown"}
    stamp = source.observations_updated_at
    again, same = import_fit_session(g.owner, file_hash="e" * 64, session_index=0, parser_version=PARSER_VERSION,
                                     observations=observations)
    assert (again.pk, same.pk) == (ride.pk, source.pk) and same.observations_updated_at == stamp
    # A snapshot is complete, not a patch: one that brought a sensor and a later one without it leave it unknown.
    _, other = import_fit_session(g.owner, file_hash="f" * 64, session_index=0, parser_version="fixture-sensors",
                                  observations={**observations, "started_at": at(4), "average_heart_rate_bpm": Decimal("141"),
                                                TEMPERATURE: Decimal("-1.5")})
    assert (other.average_heart_rate_bpm, other.average_temperature_c) == (Decimal("141"), Decimal("-1.5"))
    stamp = other.observations_updated_at
    # The same values written as exact strings are the same observation.
    _, other = import_fit_session(g.owner, file_hash="f" * 64, session_index=0, parser_version="fixture-sensors",
                                  observations={**observations, "started_at": at(4), "average_heart_rate_bpm": "141",
                                                TEMPERATURE: "-1.500"})
    assert other.observations_updated_at == stamp
    ride, other = import_fit_session(g.owner, file_hash="f" * 64, session_index=0, parser_version=PARSER_VERSION,
                                     observations={**observations, "started_at": at(4)})
    other.refresh_from_db()
    assert new(other) == new(ride) == dict.fromkeys(NEW_FIELDS) and other.observations_updated_at > stamp
    for broken in ({"average_heart_rate_bpm": Decimal("-1")}, {TEMPERATURE: Decimal("-100.001")}, {"max_speed_mps": 15.2}):
        with pytest.raises(InventoryWriteError):
            import_fit_session(g.owner, file_hash="a" * 64, session_index=0, parser_version=PARSER_VERSION,
                               observations={**observations, "started_at": at(8), **broken})
    assert ActivitySource.objects.count() == 2


@pytest.mark.django_db
@pytest.mark.parametrize("field", ESTIMATED)
def test_a_fit_snapshot_cannot_bring_strava_estimates(g, field):
    """D9: only Strava fills the estimates. A FIT snapshot that names one, even as unknown, is refused
    whole, as a correction by hand is (D11), so a FIT session never puts an estimate among the measures."""
    observations = {"started_at": at(), "sport_type": "cycling", "distance_m": Decimal("30000"), "moving_time_s": Decimal("3600")}
    for value in (Decimal("500"), "500", None):
        with pytest.raises(InventoryWriteError) as caught:
            import_fit_session(g.owner, file_hash="b" * 64, session_index=0, parser_version=PARSER_VERSION,
                               observations={**observations, field: value})
        assert [error.code for error in caught.value.error_dict["observations"]] == ["invalid_fields"], value
    assert not Ride.objects.exists() and not ActivitySource.objects.exists()
    # In pair: a measured sensor in the same snapshot is accepted.
    ride, source = import_fit_session(g.owner, file_hash="b" * 64, session_index=0, parser_version=PARSER_VERSION,
                                      observations={**observations, "average_heart_rate_bpm": Decimal("141")})
    assert source.average_heart_rate_bpm == ride.average_heart_rate_bpm == Decimal("141")
    stamp = source.observations_updated_at
    # Neither does a reimport of that stored session bring one: the source and the ride stay as they were.
    with pytest.raises(InventoryWriteError):
        import_fit_session(g.owner, file_hash="b" * 64, session_index=0, parser_version=PARSER_VERSION,
                           observations={**observations, "average_heart_rate_bpm": Decimal("141"), field: Decimal("500")})
    source.refresh_from_db()
    ride.refresh_from_db()
    assert (getattr(source, field), getattr(ride, field), source.observations_updated_at) == (None, None, stamp)
    assert ride.field_provenance[field]["kind"] == "unknown" and ActivitySource.objects.count() == 1


# Guards ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_usage_and_maintenance_ignore_the_new_fields(g):
    chain = item(g, "Cadena")
    create_installation(g.owner, item=chain, bike=g.gravel, started_at=LONG_AGO)
    kind = save_maintenance(g.owner, ServiceType, name="Revisión")
    save_maintenance(g.owner, MaintenanceRule, item=chain, service_type=kind, distance_m=Decimal("50000"),
                     moving_time_s=Decimal("36000"), elevation_gain_m=Decimal("1000"), ride_count=10, anchor_at=LONG_AGO)
    save_maintenance(g.owner, MaintenanceRule, bike=g.gravel, service_type=kind, distance_m=Decimal("40000"), anchor_at=LONG_AGO)
    for day in (1, 2):
        create_manual_ride(g.owner, started_at=at(day), bike=g.gravel.pk, distance_m=Decimal("20000"), moving_time_s=Decimal("3600"),
                           elevation_gain_m=Decimal("300"))

    def state():
        usage = list(ItemUsage.objects.order_by("ride__started_at").values())
        dues = maintenance_due(g.owner, at=at(9))
        return usage, dues, [wear(due) for due in dues]

    before = state()
    assert len(before[0]) == 2 and len(before[1]) == 2
    Ride.objects.update(**DETAIL)
    assert rebuild_usage(g.owner).updated == 0
    assert state() == before
