"""garage-051 B9: the measured sensors by hand and on the ride's own sheet (spec D15, D27, §6.7).

«Corregir salida» corrects the five measured fields (max speed, average and max pulse,
cadence, temperature) and «Nueva salida manual» offers them too; Strava's estimates are
never offered nor shown (D11). Only the temperature may be negative: its own field reads a
comma, a dot and the typographic minus, with the ordinary keyboard. Five left blank when a
ride is created stay to its sources. The ride's sheet paints the ones it has, in a row that
is not there without any. Synthetic values only.
"""
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.urls import reverse

from .history_forms import FORM_FIELDS, ManualRideForm, RideCorrectionForm
from .models import Ride
from .services.rides import create_manual_ride
from .strava_views import merge_warnings
from .test_html import Node, find_all, parse, visible_text
from .tests_ride_sensors import DETAIL, ESTIMATED, MEASURED, SENSORS, TEMPERATURE, store_observed
from .tests_strava_client import at
from .tests_strava_sources import g, strava_source  # noqa: F401 (fixture g)

# D15, with the units of the base like the rest of the form.
LABELS = {"max_speed_mps": "Velocidad máxima (m/s)", "average_heart_rate_bpm": "Pulso medio (ppm)",
          "max_heart_rate_bpm": "Pulso máximo (ppm)", "average_cadence_rpm": "Cadencia media (rpm)",
          "average_temperature_c": "Temperatura media (°C)"}
# §6.7, the ride's sheet: the captions of the new row, in its order.
CAPTIONS = ("km/h máxima", "ppm de pulso medio", "ppm de pulso máximo", "rpm de cadencia", "°C")
OUT_OF_RANGE = "Escribe una temperatura de -100 a 100 °C."
DECIMALS = "El valor exacto admite como máximo 3 decimales."
NOT_A_NUMBER = "Introduce un número."
NEGATIVE = "Escribe un valor positivo o cero, dentro del máximo admitido."
MINUS = "−"  # «−», the typographic minus sign


def manual_form(g, **values):
    return ManualRideForm({"started_at": "2026-03-01T10:00", "time_zone": "UTC", **values}, user=g.owner)


def edit_url(ride):
    return reverse("garage:history-manual-edit", args=[ride.pk])


def correction(**changes):
    data = {name + "_mode": "keep" for name in FORM_FIELDS}
    data.update(time_zone="UTC", confirm_history="on")
    data.update(changes)
    return data


def rows(html):
    """Every row of tiles of a page: (its classes, its aria-label or None, [(figure, caption), …])."""
    found = []
    for box in find_all(parse(html), "div", cls="stats"):
        tiles = [tile for tile in box.children if isinstance(tile, Node)]
        found.append((box.attrs["class"], box.attrs.get("aria-label"),
                      [(visible_text(find_all(tile, "b")[0]), visible_text(find_all(tile, "span")[0])) for tile in tiles]))
    return found


def sensor_rows(html):
    """The rows whose tiles carry a caption of the new row (§6.7)."""
    return [row for row in rows(html) if any(caption in CAPTIONS for _, caption in row[2])]


def pages(client, ride):
    """The ride's own screens that paint its figures: its review and its usage detail."""
    for name in ("ride-review", "usage-ride-detail"):
        response = client.get(reverse("garage:" + name, args=[ride.pk]))
        assert response.status_code == 200, name
        yield name, response.content.decode()


# «Corregir salida» and «Nueva salida manual» (D15) -----------------------------------

@pytest.mark.django_db
def test_the_correction_form_offers_the_five_measured_and_no_estimated(g, client):
    ride = create_manual_ride(g.owner, started_at=at())
    for form in (ManualRideForm(user=g.owner), RideCorrectionForm(user=g.owner, ride=ride)):
        assert {name: form.fields[name].label for name in MEASURED} == LABELS, type(form).__name__
        assert not set(ESTIMATED) & set(form.fields), type(form).__name__
    fields = RideCorrectionForm(user=g.owner, ride=ride).fields
    assert {name + "_mode" for name in MEASURED} <= set(fields)
    assert not {name + "_mode" for name in ESTIMATED} & set(fields)
    # Its action names the field in lowercase, but a unit keeps its own case: «°C», never «°c».
    assert {name: fields[name + "_mode"].label for name in MEASURED} == {
        "max_speed_mps": "Acción para velocidad máxima (m/s)", "average_heart_rate_bpm": "Acción para pulso medio (ppm)",
        "max_heart_rate_bpm": "Acción para pulso máximo (ppm)", "average_cadence_rpm": "Acción para cadencia media (rpm)",
        "average_temperature_c": "Acción para temperatura media (°C)"}
    client.force_login(g.owner)
    for url in (reverse("garage:history-manual-create"), edit_url(ride)):
        html = client.get(url).content.decode()
        for name, label in LABELS.items():
            assert f'name="{name}"' in html and label in html, (url, name)
        assert "estimated" not in html and "estimad" not in html.lower(), url


@pytest.mark.django_db
def test_the_temperature_field_accepts_negatives_and_a_comma(g):
    for typed in ("-3,5", MINUS + "3,5", "-3.5", " -3,5 ", "-3,500"):
        form = manual_form(g, average_temperature_c=typed)
        assert form.is_valid(), (typed, form.errors)
        assert str(form.cleaned_data[TEMPERATURE]) == "-3.500", typed
    for typed, exact in (("-100", "-100.000"), ("100,000", "100.000"), ("0", "0.000"), ("-0", "0.000"),
                         (MINUS + "0,001", "-0.001"), ("12", "12.000"), ("+4,25", "4.250"), ("", "None")):
        form = manual_form(g, average_temperature_c=typed)
        assert form.is_valid(), (typed, form.errors)
        assert str(form.cleaned_data[TEMPERATURE]) == exact, typed
    for typed, error in (("-100,001", OUT_OF_RANGE), ("100,001", OUT_OF_RANGE), (MINUS + "101", OUT_OF_RANGE),
                         ("3,5555", DECIMALS), (MINUS + "3,5555", DECIMALS), ("tres", NOT_A_NUMBER)):
        form = manual_form(g, average_temperature_c=typed)
        assert not form.is_valid(), typed
        assert form.errors == {TEMPERATURE: [error]}, typed


@pytest.mark.django_db
def test_a_dot_before_three_digits_is_a_temperature_decimal(g):
    """D15: «coma o punto, hasta tres decimales ... de −100 a 100». In that range a dot never groups
    thousands (1.000 °C is already out of it), so «21.500» is 21,5 °C, as «12.500» is 12,5 m/s in the
    speed box of the same form; the «¿Miles o decimales?» hint, whose «3000» this field refuses, never
    shows here (B9 review, round 1)."""
    for typed, exact in (("-3.500", "-3.500"), (MINUS + "3.500", "-3.500"), ("21.500", "21.500"),
                         ("12.345", "12.345"), ("1.000", "1.000"), ("100.000", "100.000"),
                         (MINUS + "100.000", "-100.000"), ("+4.250", "4.250"), (" 21.500 ", "21.500")):
        form = manual_form(g, average_temperature_c=typed)
        assert form.is_valid(), (typed, form.errors)
        assert str(form.cleaned_data[TEMPERATURE]) == exact, typed
    for typed, error in (("100.001", OUT_OF_RANGE), (MINUS + "100.001", OUT_OF_RANGE), ("1.000,5", OUT_OF_RANGE),
                         ("1.000.000", NOT_A_NUMBER), ("-1.000.000", NOT_A_NUMBER)):
        form = manual_form(g, average_temperature_c=typed)
        assert form.errors == {TEMPERATURE: [error]}, typed
    # The speed box beside it reads the same dot the same way.
    form = manual_form(g, max_speed_mps="12.500", average_temperature_c="12.500")
    assert form.is_valid(), form.errors
    assert (str(form.cleaned_data["max_speed_mps"]), str(form.cleaned_data[TEMPERATURE])) == ("12.500", "12.500")


@pytest.mark.django_db
def test_the_four_sensors_refuse_negatives_like_the_other_measures(g):
    for name in SENSORS:
        form = manual_form(g, **{name: "-1"})
        assert form.errors == {name: [NEGATIVE]}, name
        form = manual_form(g, **{name: "15.2"})
        assert form.is_valid() and str(form.cleaned_data[name]) == "15.200", name


@pytest.mark.django_db
def test_a_correction_typed_in_the_form_is_saved_exact_and_manual(g, client):
    ride = create_manual_ride(g.owner, started_at=at())
    client.force_login(g.owner)
    response = client.post(edit_url(ride), correction(average_temperature_c_mode="set", average_temperature_c=MINUS + "3,5",
                                                     max_speed_mps_mode="set", max_speed_mps="12.5"))
    assert response.status_code == 302
    ride.refresh_from_db()
    assert (ride.average_temperature_c, ride.max_speed_mps) == (Decimal("-3.500"), Decimal("12.500"))
    assert (ride.manual_overrides[TEMPERATURE], ride.manual_overrides["max_speed_mps"]) == ("-3.500", "12.500")
    assert {ride.field_provenance[name]["kind"] for name in (TEMPERATURE, "max_speed_mps")} == {"manual"}
    response = client.post(edit_url(ride), correction(average_temperature_c_mode="set", average_temperature_c="-100,001"))
    assert response.status_code == 200 and response.context["form"].errors[TEMPERATURE] == [OUT_OF_RANGE]
    ride.refresh_from_db()
    assert ride.average_temperature_c == Decimal("-3.500")
    # What the page shows, sent back as it is, keeps the same exact values (the temperature is shown with a comma).
    shown = {node.attrs["name"]: node.attrs.get("value") for node in find_all(parse(client.get(edit_url(ride)).content.decode()),
                                                                             "input", name=True)}
    assert (shown[TEMPERATURE], shown["max_speed_mps"]) == ("-3,500", "12.500")
    response = client.post(edit_url(ride), correction(average_temperature_c_mode="set", average_temperature_c=shown[TEMPERATURE],
                                                     max_speed_mps_mode="set", max_speed_mps=shown["max_speed_mps"]))
    assert response.status_code == 302
    ride.refresh_from_db()
    assert (ride.average_temperature_c, ride.max_speed_mps) == (Decimal("-3.500"), Decimal("12.500"))


def attributes(html):
    """Each text box of a form page by its name, without what is only its own (name, id, the id of its help, value)."""
    return {node.attrs["name"]: {key: value for key, value in node.attrs.items()
                                 if key not in ("name", "id", "aria-describedby", "value")}
            for node in find_all(parse(html), "input", name=True)}


@pytest.mark.django_db
def test_the_temperature_input_has_a_minus_sign_keyboard(g, client):
    ride = create_manual_ride(g.owner, started_at=at())
    client.force_login(g.owner)
    for url in (reverse("garage:history-manual-create"), edit_url(ride)):
        boxes = attributes(client.get(url).content.decode())
        temperature = boxes[TEMPERATURE]
        assert temperature["type"] == "text" and "inputmode" not in temperature, (url, temperature)
        assert not {"min", "max", "step"} & set(temperature), (url, temperature)
        for name in SENSORS:  # the other four, like the boxes of today
            assert boxes[name] == boxes["distance_m"], (url, name)


@pytest.mark.django_db
def test_a_new_manual_ride_leaves_blank_new_fields_to_its_sources(g, client):
    client.force_login(g.owner)
    blank = {name: "" for name in MEASURED}
    response = client.post(reverse("garage:history-manual-create"),
                           {"started_at": "2026-03-01T10:00", "time_zone": "UTC", "name": "A mano", "distance_m": "", **blank})
    assert response.status_code == 302
    empty = Ride.objects.get(owner=g.owner, name="A mano")
    assert not set(MEASURED) & set(empty.manual_overrides)
    assert empty.manual_overrides["distance_m"] is None and empty.manual_overrides["elevation_gain_m"] is None, \
        "the fields of today stay explicit unknowns (§1.7)"
    response = client.post(reverse("garage:history-manual-create"),
                           {"started_at": "2026-03-02T10:00", "time_zone": "UTC", "name": "Con pulso",
                            **blank, "average_heart_rate_bpm": "141.5", "average_cadence_rpm": "0"})
    assert response.status_code == 302
    typed = Ride.objects.get(owner=g.owner, name="Con pulso")
    assert {name: typed.manual_overrides[name] for name in MEASURED if name in typed.manual_overrides} == \
        {"average_heart_rate_bpm": "141.500", "average_cadence_rpm": "0.000"}, "what is typed is kept, a known 0 too"
    # Strava then joins each one (same start within the window, unknown distance, unknown sport).
    store_observed(g, 60, start=at(1) + timedelta(seconds=20), **DETAIL)
    store_observed(g, 61, start=at(2) + timedelta(seconds=20), **DETAIL)
    empty.refresh_from_db()
    typed.refresh_from_db()
    assert (strava_source(60).ride_id, strava_source(61).ride_id) == (empty.pk, typed.pk)
    assert {name: getattr(empty, name) for name in MEASURED} == {name: DETAIL[name] for name in MEASURED}
    assert {empty.field_provenance[name]["kind"] for name in MEASURED} == {"strava"}
    assert empty.distance_m is None and empty.field_provenance["distance_m"]["kind"] == "manual", "today's blanks still win"
    assert (typed.average_heart_rate_bpm, typed.average_cadence_rpm) == (Decimal("141.500"), Decimal("0.000"))
    assert {typed.field_provenance[name]["kind"] for name in ("average_heart_rate_bpm", "average_cadence_rpm")} == {"manual"}
    rest = ("max_speed_mps", "max_heart_rate_bpm", TEMPERATURE)
    assert {name: getattr(typed, name) for name in rest} == {name: DETAIL[name] for name in rest}
    assert {typed.field_provenance[name]["kind"] for name in rest} == {"strava"}


def test_merge_warning_names_a_sensor_correction_in_spanish():
    effects = SimpleNamespace(deletes_ride=False, corrections=["average_heart_rate_bpm", TEMPERATURE], overrides=0,
                              other_sources=False, loses_start=False)
    assert ("La salida actual tiene correcciones manuales (Pulso medio (ppm), Temperatura media (°C)): se conserva con ellas; "
            "no se copian a la elegida.") in merge_warnings(effects)


# The ride's own sheet (D27) ------------------------------------------------------------

def test_sensor_figures_paint_what_the_ride_has_half_up():
    from .presentation import sensor_figures
    ride = SimpleNamespace(max_speed_mps=Decimal("13.875"), average_heart_rate_bpm=Decimal("141.5"), max_heart_rate_bpm=None,
                           average_cadence_rpm=Decimal("0"), average_temperature_c=Decimal("-0.05"),
                           estimated_average_power_w=Decimal("160"), estimated_energy_kj=Decimal("845"))
    # 13,875 m/s are 49,95 km/h; a known 0 is painted; −0,05 °C rounds away from zero.
    assert sensor_figures(ride) == (("50", "km/h máxima"), ("142", "ppm de pulso medio"), ("0", "rpm de cadencia"), ("-0,1", "°C"))
    assert sensor_figures(SimpleNamespace(average_temperature_c=Decimal("-0.04"))) == (("0", "°C"),)
    assert sensor_figures(SimpleNamespace(estimated_average_power_w=Decimal("160"), estimated_energy_kj=Decimal("845"))) == ()
    assert sensor_figures(SimpleNamespace()) == ()


@pytest.mark.django_db
def test_the_ride_review_shows_measured_sensors_not_estimated(g, client):
    store_observed(g, 70, start=at(5), **DETAIL)  # all seven, the estimates too
    full = strava_source(70).ride
    store_observed(g, 71, start=at(6), estimated_average_power_w=DETAIL["estimated_average_power_w"],
                   estimated_energy_kj=DETAIL["estimated_energy_kj"])
    estimated = strava_source(71).ride
    cold = create_manual_ride(g.owner, started_at=at(7), distance_m=Decimal(20000), average_temperature_c=Decimal("0"))
    pulse = create_manual_ride(g.owner, started_at=at(8), average_heart_rate_bpm=Decimal("150"), max_heart_rate_bpm=Decimal("181.5"))
    plain = create_manual_ride(g.owner, started_at=at(9), distance_m=Decimal(20000), moving_time_s=Decimal(3600))
    client.force_login(g.owner)
    for name, html in pages(client, full):
        # 15,2 m/s are 54,72 km/h; 141,5 ppm round up. Five tiles: rows of up to four (D26), one is half a row.
        assert [(classes, tiles) for classes, _, tiles in sensor_rows(html)] == [
            ("stats four", [("54,7", "km/h máxima"), ("142", "ppm de pulso medio"), ("178", "ppm de pulso máximo"),
                            ("84", "rpm de cadencia")]),
            ("stats two", [("-3,5", "°C")])], name
        assert all(label for _, label, _ in sensor_rows(html)), "each row says what it is to a screen reader"
        shown = " ".join(figure for _, _, tiles in rows(html) for figure, _ in tiles)
        assert "162" not in shown and "845" not in shown and "≈" not in shown, (name, shown)
        today = rows(html)[0]  # Strava's elevation (12,3 m) gives it its fourth tile
        assert (today[0], [caption for _, caption in today[2]]) == ("stats four", ["km", "en movimiento", "km/h media", "m de desnivel"]), \
            "today's row does not change"
    for name, html in pages(client, cold):
        assert [(classes, tiles) for classes, _, tiles in sensor_rows(html)] == [("stats two", [("0", "°C")])], name
    for name, html in pages(client, pulse):
        assert [(classes, tiles) for classes, _, tiles in sensor_rows(html)] == [
            ("stats", [("150", "ppm de pulso medio"), ("182", "ppm de pulso máximo")])], name
    for ride in (estimated, plain):
        for name, html in pages(client, ride):
            assert sensor_rows(html) == [], (name, ride.pk)
            assert len(rows(html)) == 1, "only today's row: an estimate is never painted, not even as power or energy"
            assert not any(caption in html for caption in CAPTIONS[1:]), name


@pytest.mark.django_db
def test_the_average_speed_tile_keeps_its_dash(g, client):
    """Guard (D27): without a moving time today's tile still says «—»; the new row hides, this one does not."""
    ride = create_manual_ride(g.owner, started_at=at(4), distance_m=Decimal(20000))
    client.force_login(g.owner)
    for name, html in pages(client, ride):
        assert rows(html) == [("stats", None, [("20", "km"), ("—", "en movimiento"), ("—", "km/h media")])], name
