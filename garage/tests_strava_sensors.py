"""garage-051 B11: Strava's speed, heart rate, cadence, temperature and estimates (spec §6.3, D8, D9, D14, D17).

The payloads have the keys of Strava's official examples (https://developers.strava.com/docs/reference/):
the list (GET /athlete/activities) brings the cadence, `has_heartrate: true` and the heart rate but no
temperature; the detail (GET /activities/{id}) brings the cadence and the temperature, and
`has_heartrate: false` without heart rate. Every value is synthetic, and FakeStrava serves the texts:
never an HTTP call.
"""
from datetime import timedelta
from decimal import Decimal
import json

import pytest
from django.db import transaction

from .models import ActivitySource, ItemUsage, Ride
from .ride_values import POWER_METRICS, SOURCE_FIELDS
from .services.ownership import _lock_owner
from .services.rides import clear_manual_corrections, correct_ride, withdraw_source
from .services.strava_client import StravaClient
from .services.strava_sources import parse_activity, rebuild_rides_locked, store_activity
from .services.strava_sync import process_pending_events, start_strava_import
from .tests_elevation_power import mounted
from .tests_ride_sensors import ESTIMATED, NEW_FIELDS, SENSORS, TEMPERATURE, new
from .tests_strava_client import ATHLETE, at, connected, strava  # noqa: F401 (fixture strava)
from .tests_strava_sources import g, strava_source  # noqa: F401 (fixture g)
from .tests_strava_sync import hint

HEART_RATE = ("average_heart_rate_bpm", "max_heart_rate_bpm")
D = Decimal

# The keys of the official list example, in its order; each value is a JSON literal, all synthetic.
LIST = {"resource_state": "2", "athlete": '{"id": %d, "resource_state": 1}' % ATHLETE, "name": '"Vuelta de prueba"',
        "distance": "28400.5", "moving_time": "4200", "elapsed_time": "4630", "total_elevation_gain": "310.2",
        "type": '"Ride"', "sport_type": '"MountainBikeRide"', "workout_type": "null", "id": "1",
        "external_id": '"synthetic-push-1"', "upload_id": "1", "start_date": '"2026-03-01T10:00:00Z"',
        "start_date_local": '"2026-03-01T11:00:00Z"', "timezone": '"(GMT+01:00) Europe/Madrid"', "utc_offset": "3600",
        "start_latlng": "null", "end_latlng": "null", "location_city": "null", "location_state": "null",
        "location_country": '""', "achievement_count": "0", "kudos_count": "0", "comment_count": "0", "athlete_count": "1",
        "photo_count": "0", "map": '{"id": "a1", "summary_polyline": null, "resource_state": 2}', "trainer": "false",
        "commute": "false", "manual": "false", "private": "false", "flagged": "false", "gear_id": '"b1"',
        "from_accepted_tag": "false", "average_speed": "6.762", "max_speed": "15.4", "average_cadence": "82.6",
        "average_watts": "171.2", "weighted_average_watts": "198", "kilojoules": "719.0", "device_watts": "true",
        "has_heartrate": "true", "average_heartrate": "139.8", "max_heartrate": "176", "max_watts": "655", "pr_count": "0",
        "total_photo_count": "0", "has_kudoed": "false", "suffer_score": "null"}
# The official detail example: the same activity, with the temperature and without heart rate.
DETAIL = {**{key: value for key, value in LIST.items() if key not in ("average_heartrate", "max_heartrate")},
          "resource_state": "3", "has_heartrate": "false", "average_temp": "4", "elev_high": "412.6", "elev_low": "98.2",
          "description": '""', "calories": "655.1", "segment_efforts": "[]", "splits_metric": "[]", "laps": "[]",
          "gear": '{"id": "b1", "primary": true, "name": "Bici de prueba", "resource_state": 2, "distance": 1000}',
          "partner_brand_tag": "null", "photos": '{"primary": null, "count": 0}', "highlighted_kudosers": "[]",
          "hide_from_home": "false", "device_name": '"Dispositivo de prueba"', "embed_token": '"synthetic"',
          "segment_leaderboard_opt_out": "false", "leaderboard_opt_out": "false"}
# What LIST and DETAIL bring for the seven, as stored.
LIST_SENSORS = {"max_speed_mps": D("15.400"), "average_heart_rate_bpm": D("139.800"), "max_heart_rate_bpm": D("176.000"),
                "average_cadence_rpm": D("82.600")}
NO_METER = {"estimated_average_power_w": D("171.200"), "estimated_energy_kj": D("719.000")}


def shaped(shape, activity_id, *, start, **changes):
    """JSON text of one activity with the keys of `shape`; a change of None drops that key, "null" writes a JSON null."""
    fields = {**shape, "id": str(activity_id), "start_date": json.dumps(start.strftime("%Y-%m-%dT%H:%M:%SZ"))}
    for key, value in changes.items():
        if value is None:
            fields.pop(key, None)
        else:
            fields[key] = value
    return "{" + ", ".join(f"{json.dumps(key)}: {value}" for key, value in fields.items()) + "}"


def observe(shape, **changes):
    """The observation of one payload, parsed as the client does (numbers as Decimal, never float)."""
    return parse_activity(json.loads(shaped(shape, 1, start=at(), **changes), parse_float=Decimal)).values


def stored(g, shape, activity_id, *, start=None, **changes):
    """Store one payload through store_activity, as a page or a hint does; returns the outcome kind."""
    data = json.loads(shaped(shape, activity_id, start=start or at(), **changes), parse_float=Decimal)
    with transaction.atomic():
        locked = _lock_owner(g.owner)
        touched = set()
        outcome = store_activity(locked, g.account, data, touched=touched)
        rebuild_rides_locked(locked, touched)
    return outcome.kind


def serve(strava, shape, activity_id, *, start, **changes):
    strava.fake.texts[activity_id] = shaped(shape, activity_id, start=start, **changes)
    strava.fake.starts[activity_id] = start


def download(strava):
    """«Importar histórico» (D17): the list from before the first ride, read to the end."""
    with strava.fake.serving():
        run = start_strava_import(strava.owner, after=at(1) - timedelta(days=1), budget=5)
    assert run.state == "completed"
    return run


def forget_the_seven(external_ids):
    """A Strava source stored before migration 0013 has none of the seven (the migration adds them as null)."""
    ActivitySource.objects.filter(source_kind="strava", external_id__in=external_ids).update(**dict.fromkeys(NEW_FIELDS))


# Reading: the two official shapes -------------------------------------------------

def test_a_list_shaped_activity():
    values = observe(LIST)
    assert {field: values[field] for field in SENSORS} == LIST_SENSORS
    assert TEMPERATURE not in values, "the list brings no average_temp: the temperature is not in the observation"
    # As in the example, a power meter (device_watts true): the power is measured, the estimates are unknown.
    assert (values["average_power_w"], values["max_power_w"], values["weighted_power_w"], values["energy_kj"]) == (
        D("171.200"), D("655.000"), D("198.000"), D("719.000"))
    assert {field: values[field] for field in ESTIMATED} == dict.fromkeys(ESTIMATED)
    # Nothing else of the payload is kept (map, average speed, suffer score…).
    assert set(values) <= set(SOURCE_FIELDS) and list(values) == [field for field in SOURCE_FIELDS if field in values]


def test_a_detail_shaped_activity():
    values = observe(DETAIL)
    assert values[TEMPERATURE] == D("4.000")
    assert (values["max_speed_mps"], values["average_cadence_rpm"]) == (D("15.400"), D("82.600"))
    # has_heartrate false without its keys: both heart-rate fields are in the observation, unknown.
    assert {field: values[field] for field in HEART_RATE} == dict.fromkeys(HEART_RATE)
    # … also when the keys come anyway (D14: «vengan o no sus claves»).
    values = observe(DETAIL, average_heartrate="150", max_heartrate="181")
    assert {field: values[field] for field in HEART_RATE} == dict.fromkeys(HEART_RATE)


def test_a_negative_temperature_is_read_exactly():
    for raw, exact in (("-3.5", D("-3.500")), ("-12", D("-12.000")), ("-0.0", D("0.000")), ("0", D("0.000")),
                       ("21.125", D("21.125"))):
        assert observe(DETAIL, average_temp=raw)[TEMPERATURE] == exact, raw
    assert str(observe(DETAIL, average_temp="-0.0")[TEMPERATURE]) == "0.000", "«-0» is a plain zero"


def test_inexact_or_wrongly_typed_values_are_unknown_but_present():
    """D14: a key that comes with an unusable value is unknown in the observation, so it clears."""
    for key, field in (("max_speed", "max_speed_mps"), ("average_heartrate", "average_heart_rate_bpm"),
                       ("max_heartrate", "max_heart_rate_bpm"), ("average_cadence", "average_cadence_rpm")):
        assert observe(LIST, **{key: "82.6001"})[field] is None
        for broken in ('"82.6"', "true", "false", "[]", '{"value": 82}'):
            values = observe(LIST, **{key: broken})
            assert field in values and values[field] is None, (key, broken)
    for broken in ("4.0001", '"4"', "true", "null"):
        values = observe(DETAIL, average_temp=broken)
        assert TEMPERATURE in values and values[TEMPERATURE] is None, broken
    # A float (a client that forgot parse_float=Decimal) is never rounded into a value.
    data = json.loads(shaped(LIST, 1, start=at()), parse_float=Decimal)
    values = parse_activity({**data, "max_speed": 15.4, "average_temp": -3.5, "device_watts": False, "kilojoules": 719.0}).values
    assert (values["max_speed_mps"], values[TEMPERATURE], values["estimated_energy_kj"]) == (None, None, None)
    assert values["estimated_average_power_w"] == D("171.200")


# Strava without a power meter (D9) ----------------------------------------------

def test_estimated_power_only_without_a_power_meter():
    values = observe(LIST)  # device_watts true
    assert (values["average_power_w"], values["energy_kj"]) == (D("171.200"), D("719.000"))
    assert {field: values[field] for field in ESTIMATED} == dict.fromkeys(ESTIMATED)
    for device in ("false", None, '"true"', "null", "1"):
        values = observe(LIST, device_watts=device)
        assert {field: values[field] for field in ESTIMATED} == NO_METER, device
        assert all(values[field] is None for field in POWER_METRICS), device  # the measured power, unknown as today
    # Each estimate only when its own key comes (D14).
    values = observe(LIST, device_watts="false", kilojoules=None)
    assert "estimated_energy_kj" not in values and values["estimated_average_power_w"] == D("171.200")
    values = observe(LIST, device_watts="false", average_watts=None)
    assert "estimated_average_power_w" not in values and values["estimated_energy_kj"] == D("719.000")
    values = observe(LIST, device_watts=None, average_watts=None, kilojoules=None)
    assert not set(ESTIMATED) & set(values)
    # With a power meter both estimates are unknown whether their keys come or not (D9, §6.3).
    for dropped in (("average_watts",), ("kilojoules",), ("average_watts", "kilojoules")):
        values = observe(LIST, **dict.fromkeys(dropped))  # device_watts true
        assert {field: values.get(field, "absent") for field in ESTIMATED} == dict.fromkeys(ESTIMATED), dropped


@pytest.mark.django_db
def test_a_power_meter_clears_an_old_estimate_without_watts_keys(g):
    """D9: with device_watts true the estimates stay null, also when average_watts and kilojoules do not come."""
    assert stored(g, LIST, 12, device_watts="false") == "imported"
    assert {field: getattr(strava_source(12), field) for field in ESTIMATED} == NO_METER
    no_watts = dict.fromkeys(("average_watts", "max_watts", "weighted_average_watts", "kilojoules"))
    assert stored(g, LIST, 12, **no_watts) == "updated"  # device_watts true, and no watts at all
    ride = Ride.objects.get()
    assert {field: getattr(strava_source(12), field) for field in ESTIMATED} == dict.fromkeys(ESTIMATED)
    assert {field: getattr(ride, field) for field in (*ESTIMATED, *POWER_METRICS)} == dict.fromkeys((*ESTIMATED, *POWER_METRICS))
    assert stored(g, LIST, 12, **no_watts) == "unchanged"
    # Only one key missing: the estimate of the other one goes too.
    assert stored(g, LIST, 13, start=at(2), device_watts="false") == "imported"
    assert stored(g, LIST, 13, start=at(2), kilojoules=None) == "updated"
    assert {field: getattr(strava_source(13), field) for field in ESTIMATED} == dict.fromkeys(ESTIMATED)
    assert (strava_source(13).average_power_w, strava_source(13).energy_kj) == (D("171.200"), None)


@pytest.mark.django_db
def test_a_power_meter_turns_the_estimate_into_a_measure_and_back(g):
    assert stored(g, LIST, 11, device_watts="false") == "imported"
    ride = Ride.objects.get()
    assert {field: getattr(ride, field) for field in ESTIMATED} == NO_METER
    assert ride.average_power_w is None and ride.energy_kj is None, "an estimate never reaches the measured columns"
    assert {ride.field_provenance[field]["kind"] for field in ESTIMATED} == {"strava"}
    # Strava now says the watts come from a meter: measured, and the estimates go.
    assert stored(g, LIST, 11) == "updated"
    ride = Ride.objects.get()
    assert (ride.average_power_w, ride.energy_kj) == (D("171.200"), D("719.000"))
    assert {field: getattr(ride, field) for field in ESTIMATED} == dict.fromkeys(ESTIMATED)
    assert stored(g, LIST, 11) == "unchanged"
    assert stored(g, LIST, 11, device_watts="false") == "updated"
    ride = Ride.objects.get()
    assert {field: getattr(ride, field) for field in ESTIMATED} == NO_METER and ride.average_power_w is None


# Plausibility (D8) ---------------------------------------------------------------

BOUNDS = (("max_speed", "max_speed_mps", "41.667", "41.668"),  # 150 km/h
          ("average_heartrate", "average_heart_rate_bpm", "250", "250.001"),
          ("max_heartrate", "max_heart_rate_bpm", "250", "250.001"),
          ("average_cadence", "average_cadence_rpm", "200", "200.001"))


def test_plausibility_bounds():
    for key, field, top, beyond in BOUNDS:
        assert observe(LIST, **{key: top})[field] == D(top), field
        assert observe(LIST, **{key: "0.001"})[field] == D("0.001"), field
        for wrong in (beyond, "0", "0.000", "-0.001", "-1", "100000"):
            values = observe(LIST, **{key: wrong})
            assert field in values and values[field] is None, (field, wrong)
    # The temperature: [-50, 60] °C, and 0 °C is a reading.
    for good in ("-50", "60", "0", "-49.999", "59.999"):
        assert observe(DETAIL, average_temp=good)[TEMPERATURE] == D(good), good
    for wrong in ("-50.001", "60.001", "-100", "100.001", "-273.15"):
        values = observe(DETAIL, average_temp=wrong)
        assert TEMPERATURE in values and values[TEMPERATURE] is None, wrong
    # The estimates: (0, 2.500] W and (0, 50.000] kJ.
    for key, field, top, beyond in (("average_watts", "estimated_average_power_w", "2500", "2500.001"),
                                    ("kilojoules", "estimated_energy_kj", "50000", "50000.001")):
        assert observe(LIST, device_watts="false", **{key: top})[field] == D(top)
        assert observe(LIST, device_watts="false", **{key: "0.001"})[field] == D("0.001")
        for wrong in (beyond, "0", "-1", "-0.001"):
            assert observe(LIST, device_watts="false", **{key: wrong})[field] is None, (field, wrong)


@pytest.mark.django_db
def test_the_bounds_are_only_for_what_strava_brings(g):
    """A correction typed by hand only needs its format (D8, D15): it may remove a GPS spike below the bound."""
    assert stored(g, LIST, 12, average_heartrate="250", max_speed="41.667") == "imported"
    source = strava_source(12)
    assert (source.average_heart_rate_bpm, source.max_speed_mps) == (D("250.000"), D("41.667"))
    assert stored(g, LIST, 12, average_heartrate="300", max_speed="55") == "updated"
    source = strava_source(12)
    assert (source.average_heart_rate_bpm, source.max_speed_mps) == (None, None)
    ride = correct_ride(g.owner, source.ride_id, average_heart_rate_bpm=D("300"), average_temperature_c=D("-75"))
    assert (ride.average_heart_rate_bpm, ride.average_temperature_c) == (D("300"), D("-75"))


# Keys that come or not (D14) -----------------------------------------------------

@pytest.mark.django_db
def test_absent_keys_keep_what_the_detail_brought(strava):
    connected(strava)
    # A webhook hint is confirmed with the detail: it brings the temperature.
    serve(strava, DETAIL, 7, start=at(5))
    hint(7, "create")
    with strava.fake.serving():
        assert process_pending_events(ATHLETE, client=StravaClient()).settled == 1
    source = ActivitySource.objects.get(external_id=7)
    assert new(source) == {**dict.fromkeys(NEW_FIELDS), "max_speed_mps": D("15.400"), "average_cadence_rpm": D("82.600"),
                           TEMPERATURE: D("4.000")}
    stamp, ride_stamp = source.observations_updated_at, source.ride.updated_at
    # The same activity in the list: everything equal, without average_temp. Nothing to change.
    serve(strava, LIST, 7, start=at(5), has_heartrate="false", average_heartrate=None, max_heartrate=None)
    download(strava)
    source = ActivitySource.objects.get(external_id=7)
    assert source.average_temperature_c == D("4.000") and source.observations_updated_at == stamp
    assert source.ride.average_temperature_c == D("4.000") and source.ride.updated_at == ride_stamp
    # A list that differs elsewhere updates the source and still keeps the temperature.
    serve(strava, LIST, 7, start=at(5), has_heartrate="false", average_heartrate=None, max_heartrate=None, average_cadence="85")
    download(strava)
    source = ActivitySource.objects.get(external_id=7)
    assert (source.average_cadence_rpm, source.average_temperature_c) == (D("85.000"), D("4.000"))
    assert source.observations_updated_at > stamp
    assert source.ride.field_provenance[TEMPERATURE] == {"kind": "strava", "source_id": str(source.pk),
                                                         "updated_at": source.observations_updated_at.isoformat()}


@pytest.mark.django_db
def test_a_present_null_clears(g):
    assert stored(g, DETAIL, 13, has_heartrate="true", average_heartrate="139.8", max_heartrate="176") == "imported"
    assert new(strava_source(13)) == {**dict.fromkeys(NEW_FIELDS), **LIST_SENSORS, TEMPERATURE: D("4.000")}
    assert stored(g, DETAIL, 13, has_heartrate="true", average_heartrate="null", max_heartrate="176", max_speed="null",
                  average_temp="null") == "updated"
    source = strava_source(13)
    assert new(source) == {**dict.fromkeys(NEW_FIELDS), "max_heart_rate_bpm": D("176.000"), "average_cadence_rpm": D("82.600")}
    ride = Ride.objects.get()
    assert new(ride) == new(source)
    assert {ride.field_provenance[field]["kind"] for field in ("average_heart_rate_bpm", "max_speed_mps", TEMPERATURE)} == {"unknown"}
    # An unusable value clears like a null; the keys that come with a value fill again.
    assert stored(g, DETAIL, 13, has_heartrate="true", max_heartrate='"176"', average_cadence="82.6001") == "updated"
    assert new(strava_source(13)) == {**dict.fromkeys(NEW_FIELDS), "max_speed_mps": D("15.400"), TEMPERATURE: D("4.000")}


@pytest.mark.django_db
def test_has_heartrate_false_clears_the_pulse(g):
    assert stored(g, LIST, 14) == "imported"
    pulse = {"average_heart_rate_bpm": D("139.800"), "max_heart_rate_bpm": D("176.000")}
    assert {field: getattr(strava_source(14), field) for field in HEART_RATE} == pulse
    stamp = strava_source(14).observations_updated_at
    # has_heartrate absent (or true, or anything but false) and no heart-rate keys: the general rule, it stays.
    for flag in (None, "true", '"false"', "null", "0"):
        assert stored(g, LIST, 14, has_heartrate=flag, average_heartrate=None, max_heartrate=None) == "unchanged", flag
    source = strava_source(14)
    assert {field: getattr(source, field) for field in HEART_RATE} == pulse and source.observations_updated_at == stamp
    # has_heartrate false: the athlete took the heart rate away on Strava, and Garage forgets it.
    assert stored(g, LIST, 14, has_heartrate="false", average_heartrate=None, max_heartrate=None) == "updated"
    source = strava_source(14)
    assert {field: getattr(source, field) for field in HEART_RATE} == dict.fromkeys(HEART_RATE)
    assert source.max_speed_mps == D("15.400") and source.average_cadence_rpm == D("82.600"), "the other sensors stay"
    ride = Ride.objects.get()
    assert {field: getattr(ride, field) for field in HEART_RATE} == dict.fromkeys(HEART_RATE)
    assert {ride.field_provenance[field]["kind"] for field in HEART_RATE} == {"unknown"}
    assert stored(g, LIST, 14, has_heartrate="false", average_heartrate=None, max_heartrate=None) == "unchanged"
    # With its keys and has_heartrate false (D14: «vengan o no sus claves») it stays unknown.
    assert stored(g, LIST, 14, has_heartrate="false") == "unchanged"
    # Back on Strava: it comes again.
    assert stored(g, LIST, 14) == "updated"
    assert {field: getattr(strava_source(14), field) for field in HEART_RATE} == pulse


# The new download: «Importar histórico» again (D17) ------------------------------

@pytest.mark.django_db
def test_observing_an_old_source_again_fills_the_new_fields(g):
    (chain,) = mounted(g, "Cadena")
    assert stored(g, LIST, 15, device_watts="false") == "imported"
    forget_the_seven([15])
    ride = Ride.objects.get()
    correct_ride(g.owner, ride.pk, bike=g.gravel.pk)  # recalculates from that old observation
    ride = Ride.objects.get()
    assert new(ride) == dict.fromkeys(NEW_FIELDS) and {ride.field_provenance[field]["kind"] for field in NEW_FIELDS} == {"unknown"}
    usage = ItemUsage.objects.get(item=chain)
    before = (usage.distance_m, usage.moving_time_s, usage.elevation_gain_m)
    assert stored(g, LIST, 15, device_watts="false") == "updated"
    source = strava_source(15)
    filled = {**dict.fromkeys(NEW_FIELDS), **LIST_SENSORS, **NO_METER}
    assert new(source) == filled
    ride = Ride.objects.get()
    assert new(ride) == filled and ride.bike_id == g.gravel.pk
    stamp = source.observations_updated_at.isoformat()
    assert all(ride.field_provenance[field] == {"kind": "strava", "source_id": str(source.pk), "updated_at": stamp}
               for field in (*SENSORS, *ESTIMATED))
    assert ride.field_provenance[TEMPERATURE]["kind"] == "unknown", "the list brings no temperature"
    # The usage is rewritten with the ride's provenance; its measurements do not change.
    usage = ItemUsage.objects.get(item=chain)
    assert (usage.distance_m, usage.moving_time_s, usage.elevation_gain_m) == before
    assert usage.field_provenance == ride.field_provenance
    # Downloading it again changes nothing.
    assert stored(g, LIST, 15, device_watts="false") == "unchanged"
    assert strava_source(15).observations_updated_at.isoformat() == stamp


@pytest.mark.django_db
def test_a_hand_correction_survives_the_new_download(strava):
    serve(strava, LIST, 61, start=at(3))
    download(strava)
    forget_the_seven([61])
    ride = ActivitySource.objects.get(external_id=61).ride
    correct_ride(strava.owner, ride.pk, average_heart_rate_bpm=D("150"), average_temperature_c=D("-2"))
    download(strava)
    source = ActivitySource.objects.get(external_id=61)
    assert new(source) == {**dict.fromkeys(NEW_FIELDS), **LIST_SENSORS}, "the source keeps what Strava says"
    ride = Ride.objects.get(pk=ride.pk)
    assert (ride.average_heart_rate_bpm, ride.average_temperature_c) == (D("150"), D("-2"))
    assert ride.field_provenance["average_heart_rate_bpm"]["kind"] == ride.field_provenance[TEMPERATURE]["kind"] == "manual"
    assert (ride.max_heart_rate_bpm, ride.max_speed_mps) == (D("176.000"), D("15.400"))
    assert ride.field_provenance["max_heart_rate_bpm"]["kind"] == "strava"
    stamp = source.observations_updated_at
    download(strava)
    assert ActivitySource.objects.get(external_id=61).observations_updated_at == stamp
    # Without the correction, Strava's comes through.
    ride = clear_manual_corrections(strava.owner, ride.pk, fields=["average_heart_rate_bpm"])
    assert ride.average_heart_rate_bpm == D("139.800") and ride.field_provenance["average_heart_rate_bpm"]["kind"] == "strava"


@pytest.mark.django_db
def test_a_withdrawn_source_is_not_touched_an_active_one_fills(strava):
    serve(strava, LIST, 71, start=at(3))
    serve(strava, LIST, 72, start=at(4))
    download(strava)
    forget_the_seven([71, 72])
    withdrawn = withdraw_source(strava.owner, ActivitySource.objects.get(external_id=72).pk)
    source = ActivitySource.objects.get(external_id=72)
    stamp = source.observations_updated_at
    download(strava)
    # The same download fills the active one …
    active = ActivitySource.objects.get(external_id=71)
    assert new(active) == {**dict.fromkeys(NEW_FIELDS), **LIST_SENSORS} == new(active.ride)
    # … and leaves the one withdrawn by hand as it was, its ride too.
    source = ActivitySource.objects.get(external_id=72)
    assert new(source) == dict.fromkeys(NEW_FIELDS) and source.observations_updated_at == stamp
    assert source.withdrawn_at is not None
    assert new(Ride.objects.get(pk=withdrawn.pk)) == dict.fromkeys(NEW_FIELDS)
