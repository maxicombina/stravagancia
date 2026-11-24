"""garage-051 B15: the screens of sensors, power and energy (spec D6, D10, D26, D30, D33, §6.1 and §6.7 points 4, 6 and 7).

Estadísticas gains «Sensores y potencia», «km/h máxima» in «Ritmo» and the rows «Energía» and «Potencia normalizada» in
«Por salida»; the sheets of a bike and of a piece show the same tiles inside their fold «Medias, máximos y sensores».
"""
import re
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pytest
from django.template.loader import render_to_string
from django.urls import reverse

from test_support import contrast

from .models import Bike, Category, Item, Ride
from .services.installations import create_installation
from .services.ownership import create_inventory
from .services.ride_summary import summarize
from .services.rides import create_manual_ride
from .services.usage import rebuild_usage
from .templatetags import garage_ui
from .test_html import Node, accessible_text, find_all, parse, visible_text
from .tests_mobile_bike import sheet_details
from .tests_mobile_home import at
from .tests_mobile_stats import now, pace_note, pace_of, page_of, pace_tiles, per_ride_of, riders, table_rows  # noqa: F401 (fixtures)
from .tests_ride_summary import row
from .tests_ui_guards import stylesheet

ESTIMATE_NOTE = "≈: estimada por Strava (sin potenciómetro) en {} de {} salidas. No cuenta para el mantenimiento."
PER_RIDE_NOTE = "Media de las salidas con el dato; la máxima lleva a su salida."


def ride(owner, day, km=30, seconds=3600, climb=None, *, sport="cycling", bike=None, estimates=None, **measured):
    """A manual ride `day` days before NOW: km, moving seconds and metres of climb (unknown when None), and the measured values
    given by their field name. Strava's estimates are written as the sync stores them (reading them from Strava is B11's)."""
    known = {"distance_m": None if km is None else Decimal(str(km)) * 1000, "moving_time_s": None if seconds is None else Decimal(str(seconds)),
             "elevation_gain_m": None if climb is None else Decimal(str(climb))}
    known |= {name: Decimal(str(value)) for name, value in measured.items()}
    stored = create_manual_ride(owner, started_at=at(day), bike=bike, name=f"Salida {day}", sport_type=sport,
                                **{name: value for name, value in known.items() if value is not None})
    if estimates:
        Ride.objects.filter(pk=stored.pk).update(**{name: Decimal(str(value)) for name, value in estimates.items()})
    return stored


def sensors_of(html):
    """The section «Sensores y potencia» of Estadísticas, or None."""
    sections = find_all(parse(html), "section", aria_labelledby="sensors-title")
    assert len(sections) <= 1, sections
    return sections[0] if sections else None


def elements(node):
    return [child for child in node.children if isinstance(child, Node)]


def tile_rows_of(node):
    """Each row of tiles as (its classes, [(figure, caption) as the eye reads them]); a tile is its figure and then its caption."""
    rows = []
    for box in find_all(node, "div", cls="stats"):
        tiles = [elements(tile) for tile in elements(box)]
        assert all([part.tag for part in parts] == ["b", "span"] for parts in tiles), tiles
        rows.append((box.attrs["class"], [(visible_text(figure), visible_text(caption)) for figure, caption in tiles]))
    return rows


def tiles_of(node):
    return [tile for _, tiles in tile_rows_of(node) for tile in tiles]


def notes_of(node):
    return [visible_text(note) for note in find_all(node, "p", cls="note")]


def sheet_of(client, owner, url):
    client.force_login(owner)
    response = client.get(url)
    assert response.status_code == 200
    return response.content.decode()


class TestSensorsInStatistics:
    def test_sensor_cards_with_coverage(self, riders, client, now):
        owner, other = riders(), riders()
        ride(owner, 2, seconds=3600, average_heart_rate_bpm=140, max_heart_rate_bpm=180, average_cadence_rpm=80, average_temperature_c=10)
        ride(owner, 3, seconds=10800, average_heart_rate_bpm=120, max_heart_rate_bpm=170, average_temperature_c=20)
        ride(owner, 4)  # no sensor at all
        ride(other, 2, average_heart_rate_bpm=60, max_heart_rate_bpm=200, average_cadence_rpm=20)  # another owner's
        section = sensors_of(page_of(client, owner, period="12m"))
        assert section is not None
        assert [visible_text(heading) for heading in find_all(section, "h2", id="sensors-title")] == ["Sensores y potencia"]
        # Weighted by the moving time (D7): (140 × 1 h + 120 × 3 h) / 4 h and (10 + 60) / 4 °C; the highest pulse of the rides.
        assert tile_rows_of(section) == [("stats four", [("125", "ppm de pulso medio"), ("180", "ppm de pulso máximo"),
                                                         ("80", "rpm de cadencia media"), ("17,5", "°C de media")])]
        assert all(tile.attrs.get("class") == "card" for box in find_all(section, "div", cls="stats")
                   for tile in box.children if isinstance(tile, Node)), "tiles of Estadísticas (D26)"
        # Only the figures that do not reach every ride; the pulse once, as both its figures cover the same rides.
        assert notes_of(section) == ["Pulso en 2 de 3 salidas; cadencia en 1; temperatura en 2."]
        everywhere = riders()
        ride(everywhere, 2, average_heart_rate_bpm=140, max_heart_rate_bpm=180)
        ride(everywhere, 3, average_heart_rate_bpm=120, max_heart_rate_bpm=170)
        section = sensors_of(page_of(client, everywhere, period="12m"))
        assert tiles_of(section) == [("130", "ppm de pulso medio"), ("180", "ppm de pulso máximo")]
        assert notes_of(section) == [], "every figure from every ride: no note"

    def test_the_pulse_is_named_apart_when_its_figures_cover_different_rides(self, riders, client, now):
        owner = riders()
        ride(owner, 2, average_heart_rate_bpm=140, max_heart_rate_bpm=180)
        ride(owner, 3, seconds=None, average_heart_rate_bpm=150, max_heart_rate_bpm=170)  # no moving time: in no weighted mean
        ride(owner, 4)
        section = sensors_of(page_of(client, owner, period="12m"))
        assert tiles_of(section) == [("140", "ppm de pulso medio"), ("180", "ppm de pulso máximo")]
        assert notes_of(section) == ["Pulso medio en 1 de 3 salidas; pulso máximo en 2."]

    def test_estimated_power_is_marked_and_explained(self, riders, client, now):
        owner = riders()
        ride(owner, 2, seconds=3600, average_power_w=200)
        estimated = ride(owner, 3, seconds=10800, estimates={"estimated_average_power_w": 100})
        section = sensors_of(page_of(client, owner, period="12m"))
        # The measured power of one ride and Strava's estimate of the other, weighted (D10): (200 × 1 h + 100 × 3 h) / 4 h.
        assert tile_rows_of(section) == [("stats two", [("≈ 125", "W de potencia media")])]
        [figure] = find_all(section, "b")
        assert accessible_text(figure) == "≈ 125 (estimada)", "«estimada» for a screen reader (D30)"
        assert notes_of(section) == [ESTIMATE_NOTE.format(1, 2)]
        # The same figures, both measured: neither «≈» nor its note.
        measured = riders()
        ride(measured, 2, seconds=3600, average_power_w=200)
        ride(measured, 3, seconds=10800, average_power_w=100)
        section = sensors_of(page_of(client, measured, period="12m"))
        assert tiles_of(section) == [("125", "W de potencia media")]
        assert notes_of(section) == [] and "≈" not in visible_text(section) and "estimada" not in accessible_text(section)
        # Its own sheet never shows the estimate (D11): neither the 100 W nor a «≈».
        review = parse(client.get(reverse("garage:ride-review", args=[estimated.pk])).content.decode())
        assert "≈" not in accessible_text(review) and "W media" not in accessible_text(review)

    def test_sensor_section_only_with_data(self, riders, client, now):
        pulse, nothing, estimate_only, sensors_only = riders(), riders(), riders(), riders()
        ride(pulse, 2, average_heart_rate_bpm=130)
        ride(pulse, 3)
        section = sensors_of(page_of(client, pulse, period="12m"))
        assert section is not None and tiles_of(section) == [("130", "ppm de pulso medio")]
        assert notes_of(section) == ["Pulso medio en 1 de 2 salidas."]
        ride(nothing, 2)
        ride(nothing, 3, climb=200)
        html = page_of(client, nothing, period="12m")
        assert per_ride_of(html) is not None, "the summary is there"
        assert sensors_of(html) is None, "no sensor, power nor energy: no section, neither «0» nor «—» (D6)"
        for absent in ("Sensores y potencia", "ppm", "rpm", "°C", "kJ", "W de potencia"):
            assert absent not in html, absent
        ride(estimate_only, 2, estimates={"estimated_energy_kj": 540})
        assert tiles_of(sensors_of(page_of(client, estimate_only, period="12m"))) == [("≈ 540", "kJ de energía")]
        ride(sensors_only, 2, km=None, seconds=None, max_heart_rate_bpm=170)  # nothing for «Por salida»
        html = page_of(client, sensors_only, period="12m")
        assert per_ride_of(html) is None and tiles_of(sensors_of(html)) == [("170", "ppm de pulso máximo")]

    def test_max_power_card_only_when_measured(self, riders, client, now):
        owner = riders()
        strongest = ride(owner, 2, seconds=3600, average_power_w=190, max_power_w=812, weighted_power_w=210)
        ride(owner, 3, seconds=10800, estimates={"estimated_average_power_w": 150})
        html = page_of(client, owner, period="12m")
        # The maximum is measured only and takes no «≈» from the estimate of another ride (D10).
        assert tiles_of(sensors_of(html)) == [("≈ 160", "W de potencia media"), ("812", "W de potencia máxima")]
        rows = table_rows(per_ride_of(html))
        assert rows[-1] == ["Potencia normalizada", "210 W", "210 W"], rows
        link = find_all(per_ride_of(html), "a")[-1]
        assert urlsplit(link.attrs["href"]).path == reverse("garage:ride-review", args=[strongest.pk])
        assert "cell-link" in link.attrs["class"].split(), "44 px for a finger, as the other maxima"
        estimated = riders()
        ride(estimated, 2, seconds=3600, estimates={"estimated_average_power_w": 150, "estimated_energy_kj": 540})
        html = page_of(client, estimated, period="12m")
        assert tiles_of(sensors_of(html)) == [("≈ 150", "W de potencia media"), ("≈ 540", "kJ de energía")]
        assert "W de potencia máxima" not in html and "Potencia normalizada" not in html
        assert [label for label, *_ in table_rows(per_ride_of(html))] == ["", "Distancia", "Tiempo en movimiento", "Energía"]

    def test_energy_total_card_and_its_minimum_note(self, riders, client, now):
        owner = riders()
        ride(owner, 2, energy_kj=1200)
        ride(owner, 3, estimates={"estimated_energy_kj": 47000})
        ride(owner, 4)  # without energy
        section = sensors_of(page_of(client, owner, period="12m"))
        assert tiles_of(section) == [("≈ 48.200", "kJ de energía")]  # D33: the sum, measured or else estimated, with «≈»
        assert accessible_text(find_all(section, "b")[0]) == "≈ 48.200 (estimada)"
        assert notes_of(section) == ["Energía en 2 de 3 salidas: el total es un mínimo.", ESTIMATE_NOTE.format(1, 2)]
        complete = riders()
        ride(complete, 2, energy_kj=1200)
        ride(complete, 3, energy_kj=800)
        section = sensors_of(page_of(client, complete, period="12m"))
        assert tiles_of(section) == [("2.000", "kJ de energía")]
        assert notes_of(section) == [], "every ride has its measured energy: neither a minimum nor «≈»"

    def test_rides_out_of_ritmo_count_in_the_sensor_coverage(self, riders, client, now):
        """D1: sensors count every ride, also those «Ritmo» leaves out by their modality, and so does their coverage (§6.1)."""
        owner = riders()
        ride(owner, 2, average_heart_rate_bpm=140, max_heart_rate_bpm=180)
        ride(owner, 3, average_heart_rate_bpm=120, max_heart_rate_bpm=170)
        ride(owner, 4, sport="virtual_ride")  # a trainer ride without a pulse strap
        section = sensors_of(page_of(client, owner, period="12m"))
        assert tiles_of(section) == [("130", "ppm de pulso medio"), ("180", "ppm de pulso máximo")]
        assert notes_of(section) == ["Pulso en 2 de 3 salidas."]

    def test_rides_out_of_ritmo_count_in_the_energy_minimum(self, riders, client, now):
        """D33: the energy total is a minimum when any ride of the set lacks it, one that «Ritmo» leaves out too."""
        owner = riders()
        ride(owner, 2, energy_kj=700)
        ride(owner, 3, energy_kj=800)
        ride(owner, 4, sport="e_bike_ride")  # no energy
        section = sensors_of(page_of(client, owner, period="12m"))
        assert tiles_of(section) == [("1.500", "kJ de energía")]
        assert notes_of(section) == ["Energía en 2 de 3 salidas: el total es un mínimo."]

    def test_estimate_note_names_each_figure_when_their_rides_differ(self, riders, client, now):
        owner = riders()
        ride(owner, 2, seconds=3600, average_power_w=200, energy_kj=720)
        ride(owner, 3, seconds=10800, estimates={"estimated_average_power_w": 100, "estimated_energy_kj": 1080})
        ride(owner, 4, energy_kj=500)  # measured energy, no power
        section = sensors_of(page_of(client, owner, period="12m"))
        assert tiles_of(section) == [("≈ 125", "W de potencia media"), ("≈ 2.300", "kJ de energía")]
        assert notes_of(section) == ["Potencia media en 2 de 3 salidas.",
                                     "≈: estimada por Strava (sin potenciómetro): la potencia media, en 1 de 2 salidas; la energía, en 1 de 3. "
                                     "No cuenta para el mantenimiento."]

    def test_seven_cards_go_in_rows_of_four(self, riders, client, now):
        owner = riders()
        ride(owner, 2, average_heart_rate_bpm=140, max_heart_rate_bpm=180, average_cadence_rpm=85, average_temperature_c="-3.2",
             average_power_w=190, max_power_w=650, energy_kj=684)
        section = sensors_of(page_of(client, owner, period="12m"))
        assert tile_rows_of(section) == [
            ("stats four", [("140", "ppm de pulso medio"), ("180", "ppm de pulso máximo"), ("85", "rpm de cadencia media"), ("-3,2", "°C de media")]),
            ("stats", [("190", "W de potencia media"), ("650", "W de potencia máxima"), ("684", "kJ de energía")])]

    def test_sensors_follow_per_ride_and_only_unfiltered(self, riders, client, now):
        owner = riders()
        bike = create_inventory(owner, Bike, name="Carretera")
        ride(owner, 2, bike=bike, average_heart_rate_bpm=140)
        html = page_of(client, owner, period="12m")
        marks = ['aria-labelledby="pace-title"', 'aria-labelledby="per-ride-title"', 'aria-labelledby="sensors-title"', 'aria-labelledby="bikes-title"']
        places = [html.find(mark) for mark in marks]
        assert -1 not in places and places == sorted(places), dict(zip(marks, places))  # D26
        bounds = {"time_zone": "UTC", "started_from": "2026-01-01T00:00", "started_to": "2026-12-01T00:00"}
        assert sensors_of(page_of(client, owner, **bounds)) is not None
        filtered = page_of(client, owner, bike=str(bike.pk), **bounds)
        assert "Filtrado por bici, categoría u objeto" in filtered and sensors_of(filtered) is None

    def test_the_detailed_report_says_the_power_is_weighted_above(self, riders, client, now):
        owner = riders()
        ride(owner, 2, average_power_w=200)
        report = visible_text(find_all(parse(page_of(client, owner, period="12m")), "details", cls="more")[0])
        assert "La potencia media no se suma entre salidas: arriba va ponderada por el tiempo." in report
        assert "no se muestra aquí" not in report


class TestTemperatureFigure:
    """D30: one decimal and its sign, half up; a known 0 is painted (D6); a mean that rounds to nothing is «0», never «-0,0»."""

    @pytest.mark.parametrize("temperatures,shown", [
        ((("-3.2", 3600),), "-3,2"),
        ((("-0.2", 3600), ("0", 14400)), "0"),  # (-0,2 × 1 h + 0 × 4 h) / 5 h = -0,04
        ((("-0.25", 3600), ("0", 14400)), "-0,1"),  # -0,05: half up, away from zero
        ((("0", 3600),), "0"),
        ((("6", 3600),), "6"),  # [052]: as every other figure, no «,0»
        ((("0.1", 3600), ("0.2", 3600)), "0,2"),  # 0,15
    ])
    def test_the_mean_temperature(self, temperatures, shown):
        rides = [row(30, seconds, average_temperature_c=value) for value, seconds in temperatures]
        assert [(str(figure), caption) for figure, caption in garage_ui.sensor_cards(summarize(rides))] == [(shown, "°C de media")]

    def test_cards_and_rows_round_half_up_to_whole_units(self):
        """D30: ppm, rpm, W and kJ whole, half up (§6.1); in «Por salida» too, for the energy and the normalized power."""
        summary = summarize([row(30, 3600, average_heart_rate_bpm=140, max_heart_rate_bpm="180.5", average_cadence_rpm=80, average_power_w=200,
                                 max_power_w="700.5", energy_kj="100.25", weighted_power_w=210),
                             row(30, 3600, average_heart_rate_bpm=141, average_cadence_rpm=81, average_power_w=201, energy_kj="100.5",
                                 weighted_power_w=211)])
        assert [(str(figure), caption) for figure, caption in garage_ui.sensor_cards(summary)] == [
            ("141", "ppm de pulso medio"), ("181", "ppm de pulso máximo"), ("81", "rpm de cadencia media"), ("201", "W de potencia media"),
            ("701", "W de potencia máxima"), ("201", "kJ de energía")]  # 200,75 kJ in all
        assert [(label, str(average), str(maximum)) for label, average, maximum, _ in garage_ui.per_ride_rows(summary)][-2:] == [
            ("Energía", "100 kJ", "101 kJ"), ("Potencia normalizada", "211 W", "211 W")]  # 100,375 and 100,5 kJ

    def test_a_negative_mean_on_the_page(self, riders, client, now):
        owner = riders()
        ride(owner, 2, seconds=3600, average_temperature_c="-0.2")
        ride(owner, 3, seconds=14400, average_temperature_c="0")
        assert tiles_of(sensors_of(page_of(client, owner, period="12m"))) == [("0", "°C de media")]


class TestPaceAndPerRide:
    def test_max_speed_card_and_energy_row(self, riders, client, now):
        owner = riders()
        ride(owner, 2, 10, 1800, 500, max_speed_mps=15, energy_kj=720)
        fastest = ride(owner, 3, 90, 10800, 900, max_speed_mps=19, energy_kj=1080)
        ride(owner, 4, 30, 3600, 100, sport="virtual_ride", max_speed_mps=30)  # left out of «Ritmo» (D1): its 108 km/h are not the top
        html = page_of(client, owner, period="12m")
        box, tiles = pace_tiles(pace_of(html))
        assert tiles == [("28,6", "km/h media"), ("68,4", "km/h máxima"), ("1,4 %", "de subida · 14 m/km"), ("400", "m de subida por hora")]
        assert box.attrs["class"] == "stats four"
        assert pace_note(pace_of(html)) == "1 salida de rodillo o e-bike (por su modalidad) no cuenta aquí."
        section = per_ride_of(html)
        rows = table_rows(section)
        assert rows[-1] == ["Energía", "900 kJ", "1.080 kJ"], rows
        link = find_all(section, "a")[-1]
        assert urlsplit(link.attrs["href"]).path == reverse("garage:ride-review", args=[fastest.pk])
        assert parse_qs(urlsplit(link.attrs["href"]).query) == {"next": [reverse("garage:statistics") + "?period=12m"]}
        assert "cell-link" in link.attrs["class"].split()
        assert notes_of(section) == [PER_RIDE_NOTE], "a measured maximum: nothing to say about its sheet"
        # The coverage of the top speed counts the rides of «Ritmo», as the other figures of the group.
        partial = riders()
        ride(partial, 2, 10, 1800, 500, max_speed_mps=15)
        ride(partial, 3, 90, 10800, 900, max_speed_mps=19)
        ride(partial, 4, 20, 3600, 100)
        ride(partial, 5, 30, 3600, 100, sport="virtual_ride", max_speed_mps=30)
        assert pace_note(pace_of(page_of(client, partial, period="12m"))) == (
            "Velocidad máxima en 2 de 3 salidas. 1 salida de rodillo o e-bike (por su modalidad) no cuenta aquí.")

    def test_an_estimated_maximum_says_the_ride_page_does_not_show_it(self, riders, client, now):
        owner = riders()
        ride(owner, 2, seconds=3600, energy_kj=720)
        estimated = ride(owner, 3, seconds=10800, estimates={"estimated_energy_kj": 1080})
        html = page_of(client, owner, period="12m")
        section = per_ride_of(html)
        rows = table_rows(section)
        assert rows[-1] == ["Energía", "≈ 900 kJ", "≈ 1.080 kJ"], rows
        link = find_all(section, "a")[-1]
        assert urlsplit(link.attrs["href"]).path == reverse("garage:ride-review", args=[estimated.pk]), "it still says which ride it was"
        assert accessible_text(link) == "≈ 1.080 kJ (estimada) · Salida del 13 oct 2026"
        assert notes_of(section) == [PER_RIDE_NOTE + " ≈: estimada por Strava; la ficha de la salida no la muestra."]
        sheet = accessible_text(parse(client.get(link.attrs["href"]).content.decode()))
        assert "1.080" not in sheet and "kJ" not in sheet and "≈" not in sheet, "the sheet of the ride does not show the estimate (D11)"
        # A measured maximum beside an estimated ride: the average keeps its «≈», the maximum and the note do not.
        measured = riders()
        ride(measured, 2, seconds=3600, energy_kj=1500)
        ride(measured, 3, seconds=10800, estimates={"estimated_energy_kj": 1080})
        section = per_ride_of(page_of(client, measured, period="12m"))
        assert table_rows(section)[-1] == ["Energía", "≈ 1.290 kJ", "1.500 kJ"]
        assert notes_of(section) == [PER_RIDE_NOTE]

    def test_without_a_summary_the_sensors_paint_nothing(self):
        assert render_to_string("garage/_ride_summary.html", {"part": "sensors", "summary": None}).strip() == ""


class TestSensorsOnTheSheets:
    def test_bike_and_item_sensor_details(self, riders, client, now):
        owner = riders()
        road, gravel = create_inventory(owner, Bike, name="Carretera"), create_inventory(owner, Bike, name="Gravel")
        ride(owner, 2, seconds=3600, bike=road, average_heart_rate_bpm=140, max_heart_rate_bpm=180, average_power_w=200, max_power_w=700,
             energy_kj=720)
        ride(owner, 3, seconds=10800, bike=road, estimates={"estimated_average_power_w": 100, "estimated_energy_kj": 1080})
        ride(owner, 4, bike=gravel, average_heart_rate_bpm=60, max_heart_rate_bpm=200, max_power_w=1500, energy_kj=9000)  # the other bike's
        details = sheet_details(sheet_of(client, owner, reverse("garage:bike-detail", args=[road.pk])))
        assert details is not None and "open" not in details.attrs
        assert [visible_text(heading) for heading in find_all(details, "h3", cls="sub-h")] == ["Por salida", "Sensores y potencia"]
        assert tile_rows_of(details) == [
            ("stats four", [("140", "ppm de pulso medio"), ("180", "ppm de pulso máximo"), ("≈ 125", "W de potencia media"),
                            ("700", "W de potencia máxima")]),
            ("stats two", [("≈ 1.800", "kJ de energía")])]
        assert not find_all(details, cls="card"), "the tiles of a sheet are no cards (D26)"
        assert notes_of(details) == [PER_RIDE_NOTE + " ≈: estimada por Strava; la ficha de la salida no la muestra.",
                                     "Pulso en 1 de 2 salidas; potencia máxima en 1.", ESTIMATE_NOTE.format(1, 2)]
        assert table_rows(details)[-1] == ["Energía", "≈ 900 kJ", "≈ 1.080 kJ"]
        # A piece: only the rides while it was mounted.
        category = create_inventory(owner, Category, name="Cadenas")
        chain = create_inventory(owner, Item, name="Cadena", category=category)
        create_installation(owner, item=chain, bike=gravel, parent_item=None, started_at=at(30), ended_at=None, slot="chain")
        rebuild_usage(owner)
        details = sheet_details(sheet_of(client, owner, reverse("garage:item-detail", args=[chain.pk])))
        assert details is not None and "open" not in details.attrs
        assert [visible_text(heading) for heading in find_all(details, "h3", cls="sub-h")] == ["Por salida", "Sensores y potencia"]
        assert tile_rows_of(details) == [("stats four", [("60", "ppm de pulso medio"), ("200", "ppm de pulso máximo"),
                                                         ("1.500", "W de potencia máxima"), ("9.000", "kJ de energía")])]
        assert not find_all(details, cls="card") and notes_of(details) == [PER_RIDE_NOTE]

    def test_a_fold_with_sensors_only(self, riders, client, now):
        owner = riders()
        bike = create_inventory(owner, Bike, name="Carretera")
        chain = create_inventory(owner, Item, name="Cadena", category=create_inventory(owner, Category, name="Cadenas"))
        create_installation(owner, item=chain, bike=bike, parent_item=None, started_at=at(30), ended_at=None, slot="chain")
        ride(owner, 2, km=None, seconds=None, bike=bike, max_heart_rate_bpm=170)
        rebuild_usage(owner)
        for url in (reverse("garage:bike-detail", args=[bike.pk]), reverse("garage:item-detail", args=[chain.pk])):
            details = sheet_details(sheet_of(client, owner, url))
            assert details is not None, ("a figure of sensors is reason enough to fold", url)
            assert [visible_text(heading) for heading in find_all(details, "h3", cls="sub-h")] == ["Sensores y potencia"], url
            assert not find_all(details, "table") and tiles_of(details) == [("170", "ppm de pulso máximo")], url

    def test_in_the_fold_rows_and_notes_stand_apart(self, riders, client, now):
        """A fold is no grid: two rows of tiles and the notes under them would touch. As far apart as the tiles of a row,
        and the notes as far from the tiles as from the table (B3)."""
        owner = riders()
        bike = create_inventory(owner, Bike, name="Carretera")
        ride(owner, 2, bike=bike, average_heart_rate_bpm=140, max_heart_rate_bpm=180, average_cadence_rpm=85, average_temperature_c=10,
             average_power_w=190)
        ride(owner, 3, bike=bike, estimates={"estimated_energy_kj": 500})
        details = sheet_details(sheet_of(client, owner, reverse("garage:bike-detail", args=[bike.pk])))
        children = [child for child in details.children if isinstance(child, Node)]
        assert [child.tag for child in children] == ["summary", "h3", "table", "p", "h3", "div", "div", "p", "p"], children
        # The coverage and the minimum of the energy in one paragraph; the estimate in another, «salida» for one.
        assert notes_of(details)[1:] == [
            "Pulso en 1 de 2 salidas; cadencia en 1; temperatura en 1; potencia media en 1. Energía en 1 de 2 salidas: el total es un mínimo.",
            "≈: estimada por Strava (sin potenciómetro) en 1 de 1 salida. No cuenta para el mantenimiento."]
        css = stylesheet()
        assert contrast.declared(css, "details.more > .stats + .stats").get("margin-top") == contrast.declared(css, ".stats").get("gap")
        assert contrast.declared(css, "details.more > .stats + .note").get("margin-top") == "var(--s3)"
        assert contrast.declared(css, "details.more > .note + .note").get("margin-top") == "var(--s2)"


class TestTheMarkStaysWithItsFigure:
    """D30: «≈» goes before its figure, and a line never parts them. An ordinary space is where a line can part: at 320, 360 and
    390 px the tile «kJ de energía» of Estadísticas had «≈» alone on one line and «53.352» on the next (B15-R1-01), as rows had
    with «≥» before garage-047 (`TestFiguresStayWhole`)."""

    # Between the mark and its figure, a space where a line can part: any but the no-break ones (U+00A0, U+202F, U+2007; UAX #14 «GL»).
    BREAK = re.compile(r"≈[\u00a0\u202f\u2007]*[^\S\u00a0\u202f\u2007]")

    @classmethod
    def raw_text(cls, node):
        """The text of a node as written, spaces and all (`visible_text` turns every space into a normal one)."""
        return "".join(child if isinstance(child, str) else cls.raw_text(child) for child in node.children)

    def assert_whole(self, node, shown):
        marked = [figure for figure in find_all(node, "b") if "≈" in visible_text(figure)]
        assert [visible_text(figure) for figure in marked] == shown
        css = stylesheet()
        for figure in marked:
            assert not self.BREAK.search(self.raw_text(figure)), visible_text(figure)
            assert accessible_text(figure).endswith(" (estimada)"), accessible_text(figure)
            # `.stats span` paints every span of a tile as its caption (smaller, in --ink-2): none may hold a part of the figure.
            assert contrast.declared(css, ".stats span").get("font-size") == "12px"
            seen = [visible_text(span) for span in find_all(figure, "span") if "sr-only" not in span.attrs.get("class", "").split()]
            assert seen == [], (visible_text(figure), seen)

    def test_in_estadisticas_and_on_a_sheet(self, riders, client, now):
        owner = riders()
        bike = create_inventory(owner, Bike, name="Gravel")
        ride(owner, 2, seconds=3600, bike=bike, max_power_w=650, energy_kj=720)
        ride(owner, 3, seconds=10800, bike=bike, estimates={"estimated_average_power_w": 154, "estimated_energy_kj": 52632})
        # Three tiles in a row, the energy a third of it, with the figure of the demo: where it parted.
        expected = [("stats", [("≈ 154", "W de potencia media"), ("650", "W de potencia máxima"), ("≈ 53.352", "kJ de energía")])]
        section = sensors_of(page_of(client, owner, period="12m"))
        assert tile_rows_of(section) == expected
        self.assert_whole(section, ["≈ 154", "≈ 53.352"])
        details = sheet_details(sheet_of(client, owner, reverse("garage:bike-detail", args=[bike.pk])))
        assert tile_rows_of(details) == expected
        self.assert_whole(details, ["≈ 154", "≈ 53.352"])
