"""garage-051 B18: `garage_sensor_coverage --owner <id>`, read-only coverage of the seven statistics fields (D34).

For each field of STATISTICS_METRICS and each modality it prints «with data / total» over the owner's rides and over the
owner's active Strava sources, and at the end both totals; never a value, a name nor a date. «With data» is not null:
a 0 is a reading. After the seven, the measured average power, so that the rides and sources without a power meter can
be told from those whose estimates did not come (§10.6). Synthetic values only; the Strava payloads are the official
shapes of tests_strava_sensors.
"""
from decimal import Decimal
from io import StringIO
import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from .models import ActivitySource, Ride, StravaAccount
from .ride_values import STATISTICS_METRICS
from .services.ownership import _lock_owner
from .services.rides import create_manual_ride, withdraw_source
from .services.strava_sources import rebuild_rides_locked, store_activity
from .services.strava_sync import ENV_SCOPES
from .tests_strava_client import ATHLETE, at
from .tests_strava_sensors import DETAIL, LIST, shaped, stored
from .tests_strava_sources import fit, g, strava_source  # noqa: F401 (fixture g)

RIDES_HEAD = "Salidas con dato / salidas, por modalidad de la salida:"
SOURCES_HEAD = "Fuentes de Strava activas con dato / fuentes, por modalidad de la fuente (la de Strava):"
MEASURED = "average_power_w (medida, con potenciómetro)"
LINES = (*STATISTICS_METRICS, MEASURED)


def coverage(owner_id):
    output = StringIO()
    call_command("garage_sensor_coverage", owner=owner_id, stdout=output)
    return output.getvalue()


def section(text, head):
    """{field: «todas … · modality …»} of one of the two tables."""
    lines = text.splitlines()
    rows = {}
    for line in lines[lines.index(head) + 1:]:
        if not line:
            break
        field, counts = line.split(": ", 1)
        rows[field] = counts
    assert list(rows) == list(LINES), "one line per field, in the order of §6.2, and the measured power last"
    return rows


def manual(owner, day, sport="cycling", name="Salida", **values):
    return create_manual_ride(owner, started_at=at(day), sport_type=sport, name=name, distance_m=Decimal("30000"),
                              moving_time_s=Decimal("3600"), **values)


def foreign_account(g):
    return StravaAccount.objects.create(owner=g.other, athlete_id=ATHLETE + 1, scopes=ENV_SCOPES)


def stored_for(owner, account, shape, activity_id, *, start, **changes):
    """Store one payload for another owner and athlete, as the sync does."""
    athlete = '{"id": %d, "resource_state": 1}' % account.athlete_id
    data = json.loads(shaped(shape, activity_id, start=start, athlete=athlete, **changes), parse_float=Decimal)
    with transaction.atomic():
        locked = _lock_owner(owner)
        touched = set()
        store_activity(locked, account, data, touched=touched)
        rebuild_rides_locked(locked, touched)


# Counts --------------------------------------------------------------------------

@pytest.mark.django_db
def test_counts_per_field_and_sport(g):
    """Heart rate in 2 of 3 cycling rides, temperature in none, one virtual ride: every line, «0/3» included."""
    manual(g.owner, 1, max_speed_mps=Decimal("15.2"), average_heart_rate_bpm=Decimal("141.5"),
           max_heart_rate_bpm=Decimal("176"), average_cadence_rpm=Decimal("84.3"))
    # The same maximum heart rate as the first: a ride counts, not a distinct value.
    manual(g.owner, 2, max_speed_mps=Decimal("14"), average_heart_rate_bpm=Decimal("138"), max_heart_rate_bpm=Decimal("176"))
    manual(g.owner, 3)
    manual(g.owner, 4, sport="virtual_ride", average_heart_rate_bpm=Decimal("150"), average_cadence_rpm=Decimal("90"))
    assert coverage(g.owner.pk).splitlines() == [
        "Cobertura de los campos de estadísticas: sólo recuentos, sin valores, nombres ni fechas.",
        "",
        RIDES_HEAD,
        "max_speed_mps: todas 2/4 · cycling 2/3 · virtual_ride 0/1",
        "average_heart_rate_bpm: todas 3/4 · cycling 2/3 · virtual_ride 1/1",
        "max_heart_rate_bpm: todas 2/4 · cycling 2/3 · virtual_ride 0/1",
        "average_cadence_rpm: todas 2/4 · cycling 1/3 · virtual_ride 1/1",
        "average_temperature_c: todas 0/4 · cycling 0/3 · virtual_ride 0/1",
        "estimated_average_power_w: todas 0/4 · cycling 0/3 · virtual_ride 0/1",
        "estimated_energy_kj: todas 0/4 · cycling 0/3 · virtual_ride 0/1",
        "average_power_w (medida, con potenciómetro): todas 0/4 · cycling 0/3 · virtual_ride 0/1",
        "",
        SOURCES_HEAD,
        *(f"{line}: todas 0/0" for line in LINES),
        "",
        "Total: 4 salidas y 0 fuentes de Strava activas.",
    ]


@pytest.mark.django_db
def test_counts_strava_sources_per_field_and_their_own_sport(g):
    """Each source by Strava's modality; a FIT source is never a Strava one; the totals at the end."""
    stored(g, LIST, 501, start=at(5))  # MountainBikeRide with a power meter: sensors, no temperature, no estimates
    stored(g, DETAIL, 502, start=at(6), sport_type='"VirtualRide"', device_watts="false")  # temperature and estimates
    stored(g, LIST, 503, start=at(7), sport_type='"GravelRide"', device_watts="false", max_speed=None)  # no max speed
    fit(g, at(9))  # a FIT ride: a source, but not a Strava one
    text = coverage(g.owner.pk)
    assert section(text, SOURCES_HEAD) == {
        "max_speed_mps": "todas 2/3 · gravel_ride 0/1 · mountain_bike_ride 1/1 · virtual_ride 1/1",
        "average_heart_rate_bpm": "todas 2/3 · gravel_ride 1/1 · mountain_bike_ride 1/1 · virtual_ride 0/1",
        "max_heart_rate_bpm": "todas 2/3 · gravel_ride 1/1 · mountain_bike_ride 1/1 · virtual_ride 0/1",
        "average_cadence_rpm": "todas 3/3 · gravel_ride 1/1 · mountain_bike_ride 1/1 · virtual_ride 1/1",
        "average_temperature_c": "todas 1/3 · gravel_ride 0/1 · mountain_bike_ride 0/1 · virtual_ride 1/1",
        "estimated_average_power_w": "todas 2/3 · gravel_ride 1/1 · mountain_bike_ride 0/1 · virtual_ride 1/1",
        "estimated_energy_kj": "todas 2/3 · gravel_ride 1/1 · mountain_bike_ride 0/1 · virtual_ride 1/1",
        MEASURED: "todas 1/3 · gravel_ride 0/1 · mountain_bike_ride 1/1 · virtual_ride 0/1",
    }
    # Each Strava activity made its own ride, with its values; the FIT ride has none of the seven.
    assert section(text, RIDES_HEAD)["average_cadence_rpm"] == (
        "todas 3/4 · cycling 0/1 · gravel_ride 1/1 · mountain_bike_ride 1/1 · virtual_ride 1/1")
    assert text.splitlines()[-1] == "Total: 4 salidas y 3 fuentes de Strava activas."


@pytest.mark.django_db
def test_the_sport_of_the_ride_and_of_its_source_count_apart(g):
    """A manual cycling ride that a GravelRide joins: the ride counts as cycling, its source as gravel_ride."""
    manual(g.owner, 10, max_speed_mps=Decimal("12"))
    stored(g, LIST, 510, start=at(10), sport_type='"GravelRide"', distance="30000")
    assert Ride.objects.filter(owner=g.owner).count() == 1, "the activity joined the manual ride"
    text = coverage(g.owner.pk)
    assert section(text, RIDES_HEAD)["max_speed_mps"] == "todas 1/1 · cycling 1/1"
    assert section(text, SOURCES_HEAD)["max_speed_mps"] == "todas 1/1 · gravel_ride 1/1"
    assert text.splitlines()[-1] == "Total: 1 salida y 1 fuente de Strava activa."


@pytest.mark.django_db
def test_a_zero_is_a_reading_and_a_null_is_not(g):
    zero = manual(g.owner, 1, average_temperature_c=Decimal("0"), average_cadence_rpm=Decimal("0"))
    Ride.objects.filter(pk=zero.pk).update(estimated_energy_kj=Decimal("0"))  # only Strava writes it; 0 on purpose
    manual(g.owner, 2)  # every one of the seven unknown
    rows = section(coverage(g.owner.pk), RIDES_HEAD)
    assert rows["average_temperature_c"] == rows["average_cadence_rpm"] == rows["estimated_energy_kj"] == "todas 1/2 · cycling 1/2"
    assert rows["max_speed_mps"] == rows["estimated_average_power_w"] == "todas 0/2 · cycling 0/2"


@pytest.mark.django_db
def test_without_rides_nor_sources_every_count_is_zero(g):
    text = coverage(g.owner.pk)
    assert section(text, RIDES_HEAD) == section(text, SOURCES_HEAD) == dict.fromkeys(LINES, "todas 0/0")
    assert text.splitlines()[-1] == "Total: 0 salidas y 0 fuentes de Strava activas."


@pytest.mark.django_db
def test_a_modality_typed_by_hand_is_never_printed(g):
    """A blank modality is «sin modalidad»; one outside Garage's cycling keys, «otra modalidad», whatever it says."""
    manual(g.owner, 1, sport="paseo con ana", average_cadence_rpm=Decimal("80"), max_speed_mps=Decimal("11"))
    manual(g.owner, 2, sport="ruta del cole", max_speed_mps=Decimal("12"))
    manual(g.owner, 3, sport="", average_cadence_rpm=Decimal("75"))
    manual(g.owner, 4, sport="gravel_ride")
    text = coverage(g.owner.pk)
    rows = section(text, RIDES_HEAD)
    assert rows["average_cadence_rpm"] == "todas 2/4 · gravel_ride 0/1 · otra modalidad 1/2 · sin modalidad 1/1"
    # Two different typed modalities add up in «otra modalidad».
    assert rows["max_speed_mps"] == "todas 2/4 · gravel_ride 0/1 · otra modalidad 2/2 · sin modalidad 0/1"
    assert "paseo" not in text and "cole" not in text


@pytest.mark.django_db
def test_the_modality_is_compared_as_statistics_does(g):
    """Without spaces and in lowercase, as «Ritmo» compares it (B1): « Virtual_Ride » is virtual_ride."""
    manual(g.owner, 1, sport=" Virtual_Ride ", average_cadence_rpm=Decimal("90"))
    manual(g.owner, 2, sport="virtual_ride")
    manual(g.owner, 3, sport="  ")
    assert section(coverage(g.owner.pk), RIDES_HEAD)["average_cadence_rpm"] == "todas 1/3 · virtual_ride 1/2 · sin modalidad 0/1"


# What it never prints nor does -------------------------------------------------------

@pytest.mark.django_db
def test_prints_no_values_names_or_dates(g):
    manual(g.owner, 21, name="Vuelta secreta", max_speed_mps=Decimal("16.789"), average_heart_rate_bpm=Decimal("143.25"),
           max_heart_rate_bpm=Decimal("187"), average_cadence_rpm=Decimal("86.5"), average_temperature_c=Decimal("-13.25"),
           average_power_w=Decimal("212.5"))
    stored(g, DETAIL, 521, start=at(22, 7, 45), device_watts="false", name='"Puerto escondido"', average_temp="-17.5",
           average_watts="234.75", kilojoules="987.6")
    text = coverage(g.owner.pk)
    assert "Total: 2 salidas y 1 fuente de Strava activa." in text
    assert section(text, RIDES_HEAD)[MEASURED] == "todas 1/2 · cycling 1/1 · mountain_bike_ride 0/1", "counted, not printed"
    forbidden = ["Vuelta secreta", "Puerto escondido", "Bici de prueba", "Dispositivo de prueba", "b1", g.owner.username,
                 str(ATHLETE), "Gravel", "Carretera",
                 # values, as stored, as Strava wrote them and as Spanish figures
                 "16.789", "16,789", "16,8", "60,4", "143.25", "143,25", "143", "187", "86.5", "86,5", "-13.25", "-13,25",
                 "-13", "-17.5", "-17,5", "234.75", "234,75", "234", "987.6", "987,6", "987", "15.4", "15,4", "82.6", "82,6",
                 "28400", "4200", "212.5", "212,5", "212",
                 # dates and times
                 "2026", "03-21", "03-22", "21/03", "22/03", "mar", "07:45", "7:45", "10:00"]
    assert [word for word in forbidden if word in text] == []


@pytest.mark.django_db
def test_writes_nothing_and_ignores_other_owners(g):
    manual(g.owner, 1, average_heart_rate_bpm=Decimal("140"), max_heart_rate_bpm=Decimal("170"))
    stored(g, LIST, 601, start=at(2))
    # The other owner: rides with every sensor, and a Strava source of its own athlete.
    for day in (3, 4, 5):
        manual(g.other, day, max_speed_mps=Decimal("14"), average_heart_rate_bpm=Decimal("150"), max_heart_rate_bpm=Decimal("180"),
               average_cadence_rpm=Decimal("85"), average_temperature_c=Decimal("20"))
    stored_for(g.other, foreign_account(g), DETAIL, 602, start=at(6), device_watts="false")
    before = [list(model.objects.order_by("pk").values()) for model in (Ride, ActivitySource)]
    with CaptureQueriesContext(connection) as captured:
        text = coverage(g.owner.pk)
    assert [query["sql"] for query in captured.captured_queries if not query["sql"].lstrip().upper().startswith("SELECT")] == []
    assert [list(model.objects.order_by("pk").values()) for model in (Ride, ActivitySource)] == before
    rows, sources = section(text, RIDES_HEAD), section(text, SOURCES_HEAD)
    assert rows["average_heart_rate_bpm"] == "todas 2/2 · cycling 1/1 · mountain_bike_ride 1/1"
    assert rows["average_temperature_c"] == "todas 0/2 · cycling 0/1 · mountain_bike_ride 0/1"
    assert sources["average_temperature_c"] == "todas 0/1 · mountain_bike_ride 0/1"
    assert sources["estimated_energy_kj"] == "todas 0/1 · mountain_bike_ride 0/1"
    assert text.splitlines()[-1] == "Total: 2 salidas y 1 fuente de Strava activa."
    # The other owner's own count sees only its own.
    assert coverage(g.other.pk).splitlines()[-1] == "Total: 4 salidas y 1 fuente de Strava activa."


@pytest.mark.django_db
def test_an_owner_that_does_not_exist_or_is_inactive_is_a_clear_error(g, django_user_model):
    with pytest.raises(CommandError):
        call_command("garage_sensor_coverage")  # --owner is required
    missing = (django_user_model.objects.order_by("-pk").values_list("pk", flat=True).first() or 0) + 1000
    with pytest.raises(CommandError, match=r"^Elige un propietario activo existente \(--owner\)\.$"):
        coverage(missing)
    django_user_model.objects.filter(pk=g.owner.pk).update(is_active=False)
    with pytest.raises(CommandError, match="propietario activo"):
        coverage(g.owner.pk)


@pytest.mark.django_db
def test_withdrawn_sources_do_not_count(g):
    stored(g, LIST, 701, start=at(11))
    stored(g, DETAIL, 702, start=at(12), device_watts="false")
    withdraw_source(g.owner, strava_source(702).pk)
    text = coverage(g.owner.pk)
    sources = section(text, SOURCES_HEAD)
    assert sources["max_speed_mps"] == "todas 1/1 · mountain_bike_ride 1/1"
    assert sources["average_temperature_c"] == sources["estimated_energy_kj"] == "todas 0/1 · mountain_bike_ride 0/1"
    # Its ride stays, with nothing left from the withdrawn source (it had no other).
    assert section(text, RIDES_HEAD)["average_temperature_c"] == "todas 0/2 · mountain_bike_ride 0/1 · sin modalidad 0/1"
    assert text.splitlines()[-1] == "Total: 2 salidas y 1 fuente de Strava activa."


@pytest.mark.django_db
def test_the_measured_power_tells_a_power_meter_from_a_missing_estimate(g):
    """§10.6: «las estimadas en 0 salidas sin potenciómetro → revisar device_watts». A source with a power meter has no
    estimates by design; one without a meter may also lack them because they did not come. The seven alone print the
    same for both; the measured average power, counted last, tells them apart: without a meter = total − measured."""
    stored(g, LIST, 901, start=at(14))  # a power meter: measured power, no estimates
    stored(g, LIST, 902, start=at(15), sport_type='"GravelRide"', device_watts="false")  # no meter: the estimates
    stored(g, LIST, 903, start=at(16), sport_type='"GravelRide"', device_watts="false", average_watts=None,
           kilojoules=None, weighted_average_watts=None, max_watts=None)  # no meter, and no estimate came
    manual(g.owner, 17, average_power_w=Decimal("205"))  # measured, typed by hand
    # Energy, a peak and a weighted power, but no average power: not «measured» (another modality, so nothing offsets it).
    manual(g.owner, 18, sport="virtual_ride", energy_kj=Decimal("650"), max_power_w=Decimal("480"),
           weighted_power_w=Decimal("230"))
    text = coverage(g.owner.pk)
    sources = section(text, SOURCES_HEAD)
    assert sources["estimated_average_power_w"] == "todas 1/3 · gravel_ride 1/2 · mountain_bike_ride 0/1"
    assert sources[MEASURED] == "todas 1/3 · gravel_ride 0/2 · mountain_bike_ride 1/1"
    assert section(text, RIDES_HEAD)[MEASURED] == (
        "todas 2/5 · cycling 1/1 · gravel_ride 0/2 · mountain_bike_ride 1/1 · virtual_ride 0/1")
    assert text.splitlines()[-1] == "Total: 5 salidas y 3 fuentes de Strava activas."


@pytest.mark.django_db
def test_a_possible_duplicate_strava_source_is_still_active(g):
    """«Active» is not withdrawn, as on the Strava page: a second Strava id near a ride makes its own ride, marked as a
    possible duplicate, and both sources count until one is withdrawn."""
    stored(g, LIST, 911, start=at(13))
    stored(g, LIST, 912, start=at(13, 10, 0, 5), sport_type='"GravelRide"', device_watts="false")
    assert strava_source(912).possible_duplicate and not strava_source(911).possible_duplicate
    text = coverage(g.owner.pk)
    assert section(text, SOURCES_HEAD)["estimated_energy_kj"] == "todas 1/2 · gravel_ride 1/1 · mountain_bike_ride 0/1"
    assert text.splitlines()[-1] == "Total: 2 salidas y 2 fuentes de Strava activas."
    withdraw_source(g.owner, strava_source(912).pk)
    assert coverage(g.owner.pk).splitlines()[-1] == "Total: 2 salidas y 1 fuente de Strava activa."


@pytest.mark.django_db
def test_a_constant_number_of_queries(g):
    manual(g.owner, 1, average_cadence_rpm=Decimal("80"))
    stored(g, LIST, 801, start=at(2))
    with CaptureQueriesContext(connection) as few:
        coverage(g.owner.pk)
    for day in range(3, 9):
        manual(g.owner, day, sport=("cycling", "virtual_ride", "", "otra")[day % 4], average_cadence_rpm=Decimal("80"))
        stored(g, LIST, 800 + day, start=at(day, 18), sport_type='"GravelRide"' if day % 2 else '"Ride"')
    with CaptureQueriesContext(connection) as many:
        coverage(g.owner.pk)
    assert len(few) == len(many) <= 3, [query["sql"] for query in many.captured_queries]
