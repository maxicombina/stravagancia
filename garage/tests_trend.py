"""garage-051 B5: the trend of the charts of Estadísticas (spec D24, D25 and §6.6)."""
import dataclasses
import re
from datetime import datetime, time, timedelta, timezone as dt_timezone
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from django.template.loader import render_to_string

from test_support import contrast

from .charts import BASE, LEFT, RIGHT, TOP, line_chart, trend, trend_text
from .models import Bike, Ride
from .services.monthly import MonthBucket
from .services.ownership import create_inventory
from .services.rides import create_manual_ride
from .services.statistics import statistics
from .services.weekly import weekly_buckets
from .test_html import accessible_text, find_all, parse, visible_text
from .tests_mobile_home import at
from .tests_mobile_stats import now, page_of, riders  # noqa: F401 (fixtures)
from .tests_ui_guards import stylesheet

MADRID = ZoneInfo("Europe/Madrid")
UTC = dt_timezone.utc
KM = Decimal(1000)
EARLY = datetime(2000, 1, 1, tzinfo=UTC)  # a first ride long before any of these charts


def table_rows(html):
    """(first cell, second cell) of each row of the chart's accessible table, its header first."""
    tables = find_all(parse(html), "table", cls="sr-only")
    assert len(tables) == 1, tables
    return [tuple(accessible_text(cell) for cell in find_all(row, "th") + find_all(row, "td")) for row in find_all(tables[0], "tr")]


def months(*values, first=(2026, 1)):
    """One MonthBucket per value, from `first` on, with Madrid's bounds; the last one is the month in progress.

    A value is the km of the month (None: unknown, its one ride without the value) or (km, rides without the value).
    """
    buckets, (year, month) = [], first
    for index, value in enumerate(values):
        km, missing = value if isinstance(value, tuple) else (value, 1 if value is None else 0)
        following = (year + 1, 1) if month == 12 else (year, month + 1)
        buckets.append(MonthBucket(datetime(year, month, 1, tzinfo=MADRID), datetime(*following, 1, tzinfo=MADRID), f"m{month}",
                                   f"{month}/{year}", None if km is None else Decimal(str(km)) * KM, missing,
                                   index == len(values) - 1))
        year, month = following
    return buckets


class TestTheLine:
    def test_least_squares_over_complete_periods(self):
        line = trend(months(10, 20, 30, 40, 5), since=EARLY)
        assert (line.slope, line.intercept, line.first, line.last, line.reason) == (Decimal(10000), Decimal(10000), 0, 3, None)
        assert trend_text(line) == "Tendencia: sube 10 km por mes", "the 5 of the month in progress does not count"

    def test_empty_periods_count_as_zero_and_keep_their_place(self):
        # x = 0, 1, 2, 3: b = (4·180 − 6·80) / (4·14 − 6²) = 12 and a = 2. Without the empty month there would be three points.
        four = trend(months(10, 0, 30, 40, 5), since=EARLY)
        assert (four.slope, four.intercept) == (Decimal(12000), Decimal(2000))
        # Five months: 12 and 2 again, where numbering only the months with rides gives 13, and dropping the empty one, 10.
        five = trend(months(10, 0, 30, 40, 50, 5), since=EARLY)
        assert (five.slope, five.intercept, five.first, five.last) == (Decimal(12000), Decimal(2000), 0, 4)

    def test_periods_before_the_first_ride_and_unknown_ones_are_left_out(self):
        # March to December 2026. Off the line: the three months up to the first ride (Saturday 16 May) and the unknown July;
        # on it, 10·i + 10 km.
        buckets = months(90, 90, 90, 40, None, 60, 70, 80, 90, 5, first=(2026, 3))
        line = trend(buckets, since=datetime(2026, 5, 16, 10, tzinfo=MADRID))
        assert (line.slope, line.intercept, line.first, line.last) == (Decimal(10000), Decimal(10000), 3, 8)
        # A first ride at the very first instant of its month: Garage knows that month whole, and it enters.
        assert trend(buckets, since=datetime(2026, 5, 1, tzinfo=MADRID)).first == 2
        assert trend(buckets, since=datetime(2026, 5, 1, 0, 0, 1, tzinfo=MADRID)).first == 3
        # The same with weeks, which start on Monday at 00:00 local time.
        weeks = weekly_buckets([], weeks=8, tz=MADRID, at=datetime(2026, 11, 18, 12, tzinfo=MADRID)).buckets
        monday = datetime.combine(weeks[2].monday, time(), tzinfo=MADRID)
        assert trend(weeks, since=monday).first == 2
        assert trend(weeks, since=monday + timedelta(days=5, hours=10)).first == 3, "a first ride on Saturday leaves its week out"

    def test_periods_with_missing_values_are_left_out(self):
        # 90 km with one ride without its distance is a minimum: left out, the line of the four before it.
        incomplete = trend(months(10, 20, 30, 40, (90, 1), 5), since=EARLY)
        assert (incomplete.slope, incomplete.intercept, incomplete.last) == (Decimal(10000), Decimal(10000), 3)
        # The same 90 km, with every distance known: b = (5·560 − 10·190) / (5·30 − 10²) = 18.
        complete = trend(months(10, 20, 30, 40, 90, 5), since=EARLY)
        assert (complete.slope, complete.last) == (Decimal(18000), 4)

    def test_four_points_are_needed(self):
        assert trend(months(10, 20, 30, 5), since=EARLY).slope is None
        assert trend(months(10, 20, 30, (40, 1), 5), since=EARLY).slope is None
        assert trend(months(10, 20, 30, 40, 5), since=EARLY).slope == Decimal(10000)

    def test_without_rides_there_is_no_line(self):
        # No first ride: Garage knows nothing of any period.
        assert trend(months(0, 0, 0, 0, 0), since=None).reason == "first_ride"


class TestItsWords:
    def test_the_reason_without_a_line(self):
        # «Este año» in March: January and February complete, March in progress.
        year = trend(months(10, 20, 5), since=EARLY)
        # «12 meses» in October with the first ride in August, two months ago: only September is whole and known.
        recent = trend(months(0, 0, 0, 0, 0, 0, 0, 0, 0, 30, 40, 5, first=(2025, 11)), since=datetime(2026, 8, 10, tzinfo=MADRID))
        # Eight months, five of them with rides without the value.
        halves = trend(months((300, 1), 200, (300, 1), 250, (100, 2), 400, (50, 1), (10, 1), 5), since=EARLY)
        assert trend_text(year) == "Sin tendencia: el gráfico tiene menos de 4 meses completos."
        assert trend_text(recent) == "Sin tendencia: hacen falta al menos 4 meses completos desde tu primera salida."
        assert trend_text(halves) == "Sin tendencia: hay salidas sin distancia en demasiados meses."
        assert trend_text(halves, unit="m", divisor=Decimal(1), measure="desnivel") == "Sin tendencia: hay salidas sin desnivel en demasiados meses."
        assert trend_text(year, per="semana") == "Sin tendencia: el gráfico tiene menos de 4 semanas completas."
        assert trend_text(recent, per="semana") == "Sin tendencia: hacen falta al menos 4 semanas completas desde tu primera salida."
        assert (trend_text(halves, unit="m", divisor=Decimal(1), per="semana", measure="desnivel")
                == "Sin tendencia: hay salidas sin desnivel en demasiadas semanas.")

    def test_the_first_reason_that_applies_is_the_one_said(self):
        # Three whole months, recent and with rides without the value: the chart is too short, before anything else.
        assert trend(months((10, 1), (20, 1), (30, 1), 5), since=datetime(2026, 1, 1, tzinfo=MADRID)).reason == "periods"
        # Whole months enough, but three of them since the first ride, and those incomplete: the first ride.
        assert trend(months(1, 1, 1, 1, 1, (10, 1), (20, 1), (30, 1), 5), since=datetime(2026, 6, 1, tzinfo=MADRID)).reason == "first_ride"
        # A real series of weeks: the first ride a Saturday two weeks ago.
        rides = [SimpleNamespace(started_at=datetime(2026, 11, 7, 10, tzinfo=MADRID), distance_m=Decimal(20000))]
        weeks = weekly_buckets(rides, weeks=12, tz=MADRID, at=datetime(2026, 11, 18, 12, tzinfo=MADRID)).buckets
        assert trend_text(trend(weeks, since=rides[0].started_at), per="semana") == (
            "Sin tendencia: hacen falta al menos 4 semanas completas desde tu primera salida.")

    @pytest.mark.parametrize("step,text", [("0.4", "Tendencia: estable"), ("-0.4", "Tendencia: estable"),
                                           ("0.5", "Tendencia: sube 1 km por mes"), ("0.6", "Tendencia: sube 1 km por mes"),
                                           ("-0.5", "Tendencia: baja 1 km por mes"), ("-2", "Tendencia: baja 2 km por mes"),
                                           ("1200", "Tendencia: sube 1.200 km por mes")])
    def test_stable_up_and_down(self, step, text):
        # Four whole months on a straight line of slope `step` km a month, half up to a whole km (D30).
        step = Decimal(step)
        values = [step * index if step >= 0 else -step * (3 - index) for index in range(4)]
        assert trend_text(trend(months(*values, 0), since=EARLY)) == text

    @pytest.mark.parametrize("values,slope,intercept,text", [
        (("253.6042", "232.1716", "281.9741", "245.3367"), "2500", "249521.65", "Tendencia: sube 3 km por mes"),
        (("282.7696", "255.1102", "255.9483", "274.1569"), "-2500", "270746.25", "Tendencia: baja 3 km por mes")])
    def test_the_line_is_exact_with_the_metres_of_every_day(self, values, slope, intercept, text):
        # Four whole months of metres with a decimal, not round km, whose exact slope is ±2.500 m a month:
        # b = (−3·y₀ − y₁ + y₂ + 3·y₃) / 10 = ±25.000 / 10. Exact (D24), it is 2,5 km and goes half up to 3 (D30).
        line = trend(months(*values, 0), since=EARLY)
        assert trend_text(line) == text
        assert (line.slope, line.intercept) == (Decimal(slope), Decimal(intercept))

    def test_the_line_is_exact_over_twelve_months_of_millimetres(self):
        # «12 meses»: eleven whole months of metres with the three decimals that Garage keeps, and the month in progress.
        # b = Σ(i − 5)·yᵢ / 110 = 275.000 / 110 = 2.500 m a month exactly: 2,5 km, half up to 3 (D24, D30).
        values = ("200.400685", "415.139806", "221.975051", "212.415617", "322.841786", "394.003752", "269.766403", "356.318534",
                  "313.611689", "210.225906", "317.403732")
        line = trend(months(*values, 0), since=EARLY)
        assert trend_text(line) == "Tendencia: sube 3 km por mes"
        assert (line.slope, line.first, line.last) == (Decimal(2500), 0, 10)

    def test_its_unit_and_its_period(self):
        rising = trend(months(0, 3, 6, 9, 0), since=EARLY)  # 3 km a period
        assert trend_text(rising, per="semana") == "Tendencia: sube 3 km por semana"
        assert trend_text(rising, unit="m", divisor=Decimal(1)) == "Tendencia: sube 3.000 m por mes"
        falling = trend(months(0.09, 0.06, 0.03, 0, 0), since=EARLY)  # 30 m a period, of elevation
        assert trend_text(falling, unit="m", divisor=Decimal(1), per="semana", measure="desnivel") == "Tendencia: baja 30 m por semana"


class TestTheDrawing:
    def test_the_line_stops_at_zero(self):
        # 100, 0, 0, 0: y = 70 − 30·i, which reaches 0 at i = 7/3. The scale tops at 100: y(70) is 140 − 70 / 100 · 120 = 56.
        falling = months(100, 0, 0, 0, 0)
        chart = line_chart(falling, trend=trend(falling, since=EARLY))
        band = float(chart.band)
        assert chart.trend_line == (f"{LEFT + band * 0.5:.2f}", "56.00", f"{LEFT + band * (7 / 3 + 0.5):.2f}", f"{BASE:.2f}")
        # 0, 0, 0, 100: y = 30·i − 20, from i = 2/3 on.
        rising = months(0, 0, 0, 100, 0)
        chart = line_chart(rising, trend=trend(rising, since=EARLY))
        assert chart.trend_line == (f"{LEFT + band * (2 / 3 + 0.5):.2f}", f"{BASE:.2f}", f"{LEFT + band * 3.5:.2f}", "56.00")

    def test_the_line_runs_from_the_first_period_in_it_to_the_last(self):
        # January is before the first ride, February unknown and July a minimum: the line runs from March to June.
        buckets = months(90, None, 20, 30, 40, 50, (60, 1), 5)
        line = trend(buckets, since=datetime(2026, 2, 1, tzinfo=MADRID))
        assert (line.first, line.last) == (2, 5)
        chart = line_chart(buckets, trend=line)
        band = (320 - LEFT - RIGHT) / len(buckets)  # chart.band is rounded to two decimals
        assert (chart.trend_line[0], chart.trend_line[2]) == (f"{LEFT + band * 2.5:.2f}", f"{LEFT + band * 5.5:.2f}")
        assert (chart.trend_line[1], chart.trend_line[3]) == (chart.points[2].y, chart.points[5].y), "on its points: they lie on it"

    def test_the_scale_covers_the_reference_and_the_trend(self):
        # 0, 0, 100, 100: y = 40·i − 10, 110 at its end, above the highest month.
        steps = months(0, 0, 100, 100, 0)
        assert [text for *_, text in line_chart(steps).ticks] == ["0", "25", "50", "75", "100"]
        chart = line_chart(steps, trend=trend(steps, since=EARLY))
        assert [text for *_, text in chart.ticks] == ["0", "50", "100", "150"]
        assert chart.trend_line[3] == f"{BASE - 110 / 150 * (BASE - TOP):.2f}"
        # A goal of 65 km a period over periods of 40.
        flat = months(40, 40, 40, 40, 10)
        assert [text for *_, text in line_chart(flat).ticks] == ["0", "10", "20", "30", "40"]
        assert [text for *_, text in line_chart(flat, reference=[Decimal(65000)] * 5).ticks] == ["0", "20", "40", "60", "80"]

    def test_a_reference_alone_is_not_empty(self):
        zeros = months(*[0] * 12)
        with_goal = line_chart(zeros, reference=[Decimal(65000)] * 12)
        assert not with_goal.empty and with_goal.ticks[-1][2] == "80"
        assert all(point.y == f"{BASE:.2f}" for point in with_goal.points), "twelve zeros on the baseline, under the goal"
        assert line_chart(zeros).empty
        assert line_chart(zeros, reference=[None] * 12).empty, "a period without a goal is no reference"

    def test_a_reference_over_periods_without_data_is_drawn(self):
        # Twelve periods whose rides all lack the distance, with a goal (B5-R1-01): the goal keeps the chart, over twelve
        # periods «sin datos», and nothing is drawn of the data nor said of a maximum that does not exist.
        unknown = months(*[None] * 12)
        chart = line_chart(unknown, reference=[Decimal(65000)] * 12, trend=trend(unknown, since=EARLY))
        assert not chart.empty and chart.ticks[-1][2] == "80"
        assert [point.y for point in chart.points] == [None] * 12
        # B16 on purpose: the tip of a period with a goal says it too.
        assert all(point.tip.replace("\N{NO-BREAK SPACE}", " ").endswith(": sin datos · objetivo 65 km") for point in chart.points)
        assert (chart.solid, chart.areas, chart.dots, chart.dashed, chart.end_point, chart.value_labels) == ((), (), (), None, None, ())
        assert chart.summary == "Km por mes de 1/2026 a 12/2026."
        assert chart.trend_line is None and chart.trend_text == "Sin tendencia: hay salidas sin distancia en demasiados meses."
        html = render_to_string("garage/_chart.html", {"chart": chart, "buckets": unknown, "head": "Mes", "caption": "Km por mes"})
        assert 'aria-label="Km por mes de 1/2026 a 12/2026. Usa las flechas para ver cada mes."' in html
        assert table_rows(html) == [("Mes", "Km")] + [(f"{month}/2026{' (en curso)' if month == 12 else ''}", "sin datos") for month in range(1, 13)]
        # A single period known, at 0: still no maximum.
        one_zero = months(*[None] * 11, 0)
        assert (line_chart(one_zero, reference=[Decimal(65000)] * 12).value_labels,
                line_chart(one_zero, reference=[Decimal(65000)] * 12).summary) == ((), "Km por mes de 1/2026 a 12/2026.")

    def test_a_reference_over_zeros_marks_no_maximum(self):
        # Twelve zeros under a goal: their line lies on the baseline, but a maximum of 0 km is no maximum; neither a «0» over
        # January nor over the period in progress, nor «Máximo en 1/2026 con 0 km» in the summary.
        zeros = months(*[0] * 12)
        chart = line_chart(zeros, reference=[Decimal(65000)] * 12)
        assert chart.solid and chart.end_point is not None, "the zeros are drawn"
        assert chart.value_labels == ()
        assert chart.summary == "Km por mes de 1/2026 a 12/2026."
        mixed = line_chart(months(0, None, 0, 0, 0, None), reference=[Decimal(65000)] * 6)
        assert (mixed.value_labels, mixed.summary) == ((), "Km por mes de 1/2026 a 6/2026."), "zeros and periods without data"
        # With one period above 0 the maximum is back, and the label of the period in progress with it, as without a goal.
        rising = months(*[0] * 10, 30, 0)
        with_goal, without = line_chart(rising, reference=[Decimal(65000)] * 12), line_chart(rising)
        assert [text for *_, text in with_goal.value_labels] == [text for *_, text in without.value_labels] == ["30", "0"]
        assert with_goal.summary == without.summary == "Km por mes de 1/2026 a 12/2026. Máximo en 11/2026 con 30 km."

    def test_an_empty_chart_draws_no_trend(self):
        # Twelve zeros give a flat line on 0; with nothing to draw the chart is the message of an empty one, and no line.
        zeros = months(*[0] * 12)
        chart = line_chart(zeros, trend=trend(zeros, since=EARLY))
        assert chart.empty and chart.trend_line is None
        band = (320 - LEFT - RIGHT) / 12
        # With a goal there is a chart: the line goes from the first month to the eleventh, the last whole one, flat on 0.
        assert line_chart(zeros, reference=[Decimal(65000)] * 12, trend=trend(zeros, since=EARLY)).trend_line == (
            f"{LEFT + band * 0.5:.2f}", f"{BASE:.2f}", f"{LEFT + band * 10.5:.2f}", f"{BASE:.2f}")

    def test_without_a_trend_there_are_neither_line_nor_words(self):
        buckets = months(10, 20, 30, 40, 5)
        assert (line_chart(buckets).trend_line, line_chart(buckets).trend_text) == (None, "")
        short = months(10, 20, 5)
        chart = line_chart(short, trend=trend(short, since=EARLY))
        assert chart.trend_line is None and chart.trend_text == "Sin tendencia: el gráfico tiene menos de 4 meses completos."

    def test_the_chart_passes_its_units_to_the_words(self):
        climbs = months(0, 0.1, 0.2, 0.3, 0)  # 100 m a period
        chart = line_chart(climbs, unit="m", divisor=Decimal(1), title="Desnivel (m)", measure="desnivel", trend=trend(climbs, since=EARLY))
        assert chart.trend_text == "Tendencia: sube 100 m por mes"
        rising = months(0, 3, 6, 9, 0)
        assert line_chart(rising, per="semana", trend=trend(rising, since=EARLY)).trend_text == "Tendencia: sube 3 km por semana"
        halves = months((1, 1), 1, (1, 1), 1, 1, 0)
        chart = line_chart(halves, unit="m", divisor=Decimal(1), per="semana", measure="desnivel", trend=trend(halves, since=EARLY))
        assert chart.trend_text == "Sin tendencia: hay salidas sin desnivel en demasiadas semanas."


# What line_chart gave, field by field, for the data of the charts' tests of the sheets (tests_mobile_item.py) and for one
# chart of elevation, saved before garage-051 B5: without a trend or a reference it gives the same.
def bucket(label, value, partial=False):
    return MonthBucket(None, None, label, label + " 2026", None if value is None else Decimal(value), 0, partial)


BEFORE_B5 = {
    "scale": (([bucket("mar", 180000), bucket("abr", 414000), bucket("may", None), bucket("jun", 300000), bucket("jul", 130000, partial=True)], {}),
              (320, 170, 312, 157, (("140.00", "143.70", "0"), ("100.00", "103.70", "200"), ("60.00", "63.70", "400"), ("20.00", "23.70", "600")),
               ((0, "61.80", "104.00", "mar", "mar 2026: 180 km", False), (1, "117.40", "57.20", "abr", "abr 2026: 414 km", False),
                (2, "173.00", None, "may", "may 2026: sin datos", False), (3, "228.60", "80.00", "jun", "jun 2026: 300 km", False),
                (4, "284.20", "114.00", "jul", "jul 2026 (en curso): 130 km", True)),
               ("61.80,104.00 117.40,57.20", "228.60,80.00"),
               ("M61.80 140L61.80 104.00L117.40 57.20L117.40 140Z", "M228.60 140L228.60 80.00L228.60 140Z"),
               ("228.60", "80.00", "284.20", "114.00"), (("117.40", "49.20", "414"), ("284.20", "106.00", "130")),
               (4, "284.20", "114.00", "jul", "jul 2026 (en curso): 130 km", True), (), "55.60",
               "Km por mes de mar 2026 a jul 2026. Máximo en abr 2026 con 414 km.", False)),
    "small": (([bucket("a", 400), bucket("b", 1000, partial=True)], {}),
              (320, 170, 312, 157, (("140.00", "143.70", "0"), ("110.00", "113.70", "0,25"), ("80.00", "83.70", "0,5"), ("50.00", "53.70", "0,75"),
                                    ("20.00", "23.70", "1")),
               ((0, "103.50", "92.00", "a", "a 2026: 0,4 km", False), (1, "242.50", "20.00", "b", "b 2026 (en curso): 1 km", True)),
               ("103.50,92.00",), ("M103.50 140L103.50 92.00L103.50 140Z",), ("103.50", "92.00", "242.50", "20.00"), (("242.50", "12.00", "1"),),
               (1, "242.50", "20.00", "b", "b 2026 (en curso): 1 km", True), (), "139.00", "Km por mes de a 2026 a b 2026. Máximo en b 2026 con 1 km.",
               False)),
    "isolated": (([bucket("a", 1000), bucket("b", None), bucket("c", 3000), bucket("d", None), bucket("e", 2000, partial=True)], {}),
                 (320, 170, 312, 157, (("140.00", "143.70", "0"), ("100.00", "103.70", "1"), ("60.00", "63.70", "2"), ("20.00", "23.70", "3")),
                  ((0, "61.80", "100.00", "a", "a 2026: 1 km", False), (1, "117.40", None, "b", "b 2026: sin datos", False),
                   (2, "173.00", "20.00", "c", "c 2026: 3 km", False), (3, "228.60", None, "d", "d 2026: sin datos", False),
                   (4, "284.20", "60.00", "e", "e 2026 (en curso): 2 km", True)),
                  ("61.80,100.00", "173.00,20.00"), ("M61.80 140L61.80 100.00L61.80 140Z", "M173.00 140L173.00 20.00L173.00 140Z"), None,
                  (("173.00", "12.00", "3"), ("284.20", "52.00", "2")), (4, "284.20", "60.00", "e", "e 2026 (en curso): 2 km", True),
                  ((0, "61.80", "100.00", "a", "a 2026: 1 km", False), (2, "173.00", "20.00", "c", "c 2026: 3 km", False)), "55.60",
                  "Km por mes de a 2026 a e 2026. Máximo en c 2026 con 3 km.", False)),
    "empty": (([bucket("a", 0), bucket("b", None, partial=True)], {}),
              (320, 170, 312, 157, (), ((0, "103.50", None, "a", "a 2026: 0 km", False), (1, "242.50", None, "b", "b 2026: sin datos", True)),
               (), (), None, (), None, (), "139.00", "Aún no hay salidas en estos meses.", True)),
    "locale": (([bucket("a", 1234), bucket("b", 5678, partial=True)], {}),
               (320, 170, 312, 157, (("140.00", "143.70", "0"), ("100.00", "103.70", "2"), ("60.00", "63.70", "4"), ("20.00", "23.70", "6")),
                ((0, "103.50", "115.32", "a", "a 2026: 1,2 km", False), (1, "242.50", "26.44", "b", "b 2026 (en curso): 5,7 km", True)),
                ("103.50,115.32",), ("M103.50 140L103.50 115.32L103.50 140Z",), ("103.50", "115.32", "242.50", "26.44"), (("242.50", "18.44", "5,7"),),
                (1, "242.50", "26.44", "b", "b 2026 (en curso): 5,7 km", True), (), "139.00",
                "Km por mes de a 2026 a b 2026. Máximo en b 2026 con 5,7 km.", False)),
    "elevation": (([bucket("jun", 0), bucket("jul", None), bucket("ago", 750), bucket("sep", 1200), bucket("oct", 800, partial=True)],
                   {"unit": "m", "divisor": Decimal(1), "title": "Desnivel (m)"}),
                  (320, 170, 312, 157, (("140.00", "143.70", "0"), ("100.00", "103.70", "500"), ("60.00", "63.70", "1.000"), ("20.00", "23.70", "1.500")),
                   ((0, "61.80", "140.00", "jun", "jun 2026: 0 m", False), (1, "117.40", None, "jul", "jul 2026: sin datos", False),
                    (2, "173.00", "80.00", "ago", "ago 2026: 750 m", False), (3, "228.60", "44.00", "sep", "sep 2026: 1.200 m", False),
                    (4, "284.20", "76.00", "oct", "oct 2026 (en curso): 800 m", True)),
                   ("61.80,140.00", "173.00,80.00 228.60,44.00"), ("M61.80 140L61.80 140.00L61.80 140Z", "M173.00 140L173.00 80.00L228.60 44.00L228.60 140Z"),
                   ("228.60", "44.00", "284.20", "76.00"), (("228.60", "36.00", "1.200"), ("284.20", "68.00", "800")),
                   (4, "284.20", "76.00", "oct", "oct 2026 (en curso): 800 m", True), ((0, "61.80", "140.00", "jun", "jun 2026: 0 m", False),), "55.60",
                   "Desnivel (m) por mes de jun 2026 a oct 2026. Máximo en sep 2026 con 1.200 m.", False)),
}
# The svg that _chart.html drew for "scale", saved before garage-051 B5.
SVG_BEFORE_B5 = (
    '<svg viewBox="0 0 320 170" role="group" aria-label="Km por mes de mar 2026 a jul 2026. Máximo en abr 2026 con 414 km. Usa las flechas para ver '
    'cada mes." tabindex="0" data-left="34" data-band="55.60">\n'
    '      <g class="grid"><line x1="34" x2="312" y1="140.00" y2="140.00" class="base"/><line x1="34" x2="312" y1="100.00" y2="100.00"/>'
    '<line x1="34" x2="312" y1="60.00" y2="60.00"/><line x1="34" x2="312" y1="20.00" y2="20.00"/></g>\n'
    '      <g class="ticks"><text x="28" y="143.70">0</text><text x="28" y="103.70">200</text><text x="28" y="63.70">400</text>'
    '<text x="28" y="23.70">600</text></g>\n'
    '      <path class="area" d="M61.80 140L61.80 104.00L117.40 57.20L117.40 140Z"/><path class="area" d="M228.60 140L228.60 80.00L228.60 140Z"/>\n'
    '      <polyline class="line" points="61.80,104.00 117.40,57.20"/><polyline class="line" points="228.60,80.00"/>\n'
    '      <line class="line dash" x1="228.60" y1="80.00" x2="284.20" y2="114.00"/>\n'
    '      <line class="hl" x1="0" x2="0" y1="20" y2="140"/>\n'
    '      <g class="pts"><circle class="pt" cx="61.80" cy="104.00" r="4" data-tip="mar 2026: 180 km" data-y="104.00"/>'
    '<circle class="pt" cx="117.40" cy="57.20" r="4" data-tip="abr 2026: 414 km" data-y="57.20"/>'
    '<circle class="pt" cx="173.00" cy="140" r="4" data-tip="may 2026: sin datos"/>'
    '<circle class="pt" cx="228.60" cy="80.00" r="4" data-tip="jun 2026: 300 km" data-y="80.00"/>'
    '<circle class="pt" cx="284.20" cy="114.00" r="4" data-tip="jul 2026 (en curso): 130 km" data-y="114.00"/></g>\n'
    '      \n'
    '      <circle class="dot" cx="284.20" cy="114.00" r="4"/>\n'
    '      <g class="months"><text x="61.80" y="157">mar</text><text x="117.40" y="157">abr</text><text x="173.00" y="157">may</text>'
    '<text x="228.60" y="157">jun</text><text x="284.20" y="157">jul</text></g>\n'
    '      <text class="val" x="117.40" y="49.20">414</text><text class="val" x="284.20" y="106.00">130</text>\n'
    '    </svg>')
FIELDS_BEFORE_B5 = ("width", "height", "x_end", "month_y", "ticks", "points", "solid", "areas", "dashed", "value_labels", "end_point", "dots",
                    "band", "summary", "empty")


class TestTheChartsOfToday:
    @pytest.mark.parametrize("case", sorted(BEFORE_B5))
    def test_a_chart_without_trend_or_reference_is_unchanged(self, case):
        (buckets, options), before = BEFORE_B5[case]
        chart = line_chart(buckets, **options)
        fields = dataclasses.asdict(chart)
        assert tuple(dataclasses.astuple(chart)[:len(FIELDS_BEFORE_B5)]) == before
        assert [name for name in fields][:len(FIELDS_BEFORE_B5)] == list(FIELDS_BEFORE_B5)
        # B16 adds the goal's lines and words on purpose: without a reference they are empty, as the trend's without a trend.
        assert {name: value for name, value in fields.items() if name not in FIELDS_BEFORE_B5} == {"trend_line": None, "trend_text": "",
                                                                                               "reference_lines": (), "reference_text": ""}

    def test_the_svg_of_a_sheet_is_unchanged_and_has_no_key(self):
        (buckets, options), _ = BEFORE_B5["scale"]
        html = render_to_string("garage/_chart.html", {"chart": line_chart(buckets, **options), "buckets": buckets, "head": "Mes",
                                                       "caption": "Km por mes"})
        assert re.search(r"<svg.*</svg>", html, re.S).group(0) == SVG_BEFORE_B5
        assert "chart-key" not in html and "trend" not in html
        assert table_rows(html) == [("Mes", "Km"), ("mar 2026", "180"), ("abr 2026", "414"), ("may 2026", "sin datos"), ("jun 2026", "300"),
                                    ("jul 2026 (en curso)", "130")], "the sheet's accessible table, with its months"


class TestTheReport:
    def test_the_report_knows_the_first_ride(self, db, riders):
        owner, other = riders(), riders()
        empty = statistics(owner)
        assert (empty.first_start, empty.rides) == (None, ())
        Ride.objects.create(owner=owner, started_at=None, distance_m=Decimal(1000))  # without a start: no place in time
        unplaced = statistics(owner)
        assert (unplaced.first_start, unplaced.rides) == (None, ())
        create_manual_ride(other, started_at=datetime(2020, 1, 1, tzinfo=UTC), name="De otro")
        first = create_manual_ride(owner, started_at=datetime(2024, 3, 9, 8, tzinfo=UTC), name="Primera")
        inside = create_manual_ride(owner, started_at=datetime(2026, 10, 1, 8, tzinfo=UTC), name="Dentro")
        after = create_manual_ride(owner, started_at=datetime(2026, 11, 5, 8, tzinfo=UTC), name="Después")
        report = statistics(owner, started_from=datetime(2026, 9, 1, tzinfo=UTC), started_to=datetime(2026, 11, 1, tzinfo=UTC))
        assert report.first_start == first.started_at, "before the period, it is still the first ride"
        assert {ride.pk for ride in report.rides} == {first.pk, inside.pk, after.pk}, "every ride with a start, whatever the period"
        bike = create_inventory(owner, Bike, name="Otra")
        filtered = statistics(owner, bike=bike, started_to=datetime(2026, 11, 1, tzinfo=UTC))
        assert (filtered.first_start, {ride.pk for ride in filtered.rides}) == (first.started_at, {first.pk, inside.pk, after.pk})


def chart_panel(html):
    panels = find_all(parse(html), "section", aria_labelledby="chart-title")
    assert len(panels) == 1, panels
    return panels[0]


def trend_of(panel):
    """(lines of class trend in the chart's svg, the words of its key or None)."""
    charts = find_all(panel, "div", cls="chart")
    assert len(charts) == 1, charts
    keys = find_all(panel, "p", cls="chart-key")
    assert len(keys) <= 1, keys
    return find_all(charts[0], "line", cls="trend"), visible_text(keys[0]) if keys else None


class TestEstadisticas:
    def test_the_monthly_chart_draws_its_trend(self, riders, client, now):
        owner = riders()
        # NOW is 16 Oct 2026: «12 meses» runs from November 2025 to October, in progress. The first ride, in November, leaves
        # November out with its 500 km; from December to September the months rise by 10 km and 100 m.
        create_manual_ride(owner, started_at=datetime(2025, 11, 20, 10, tzinfo=MADRID), name="Primera", distance_m=Decimal(500000),
                           elevation_gain_m=Decimal(5000))
        for index, (year, month) in enumerate([(2025, 12)] + [(2026, month) for month in range(1, 10)]):
            create_manual_ride(owner, started_at=datetime(year, month, 15, 10, tzinfo=MADRID), name=f"Salida {index}",
                               distance_m=Decimal(10000 * (index + 1)), elevation_gain_m=Decimal(100 * (index + 1)))
        panel = chart_panel(page_of(client, owner, period="12m"))
        lines, words = trend_of(panel)
        assert len(lines) == 1 and words == "Tendencia: sube 10 km por mes"
        key = find_all(panel, "p", cls="chart-key")[0]
        marks = find_all(key, "svg")
        assert len(marks) == 1 and marks[0].attrs.get("aria-hidden") == "true" and find_all(marks[0], "line", cls="trend"), "its mark, unread"
        lines, words = trend_of(chart_panel(page_of(client, owner, period="12m", chart="elevation")))
        assert len(lines) == 1 and words == "Tendencia: sube 100 m por mes"

    def test_without_a_line_the_chart_says_why(self, riders, client, now):
        recent, patchy = riders(), riders()
        # The first ride in August, two months before NOW: only September is a whole month that Garage knows.
        for day in (60, 40, 20, 5):
            create_manual_ride(recent, started_at=at(day), name=f"Salida {day}", distance_m=Decimal(30000), elevation_gain_m=Decimal(300))
        panel = chart_panel(page_of(client, recent, period="12m"))
        lines, words = trend_of(panel)
        assert lines == [] and words == "Sin tendencia: hacen falta al menos 4 meses completos desde tu primera salida."
        assert find_all(find_all(panel, "p", cls="chart-key")[0], "svg") == [], "no mark for a line that is not there"
        # A ride every month for a year and more, but its elevation only in three: a line of km, none of elevation.
        for day in range(15, 420, 30):
            create_manual_ride(patchy, started_at=at(day), name=f"Salida {day}", distance_m=Decimal(30000),
                               **({"elevation_gain_m": Decimal(400)} if day in (45, 75, 105) else {}))
        lines, words = trend_of(chart_panel(page_of(client, patchy, period="12m")))
        assert len(lines) == 1 and words == "Tendencia: estable"
        lines, words = trend_of(chart_panel(page_of(client, patchy, period="12m", chart="elevation")))
        assert lines == [] and words == "Sin tendencia: hay salidas sin desnivel en demasiados meses."


class TestItsStyle:
    def test_the_trend_is_dotted_apart_from_the_line_and_the_month_in_progress(self):
        css = stylesheet()
        for selector in (".chart .trend", ".chart-key .trend"):
            declared = contrast.declared(css, selector)
            assert declared.get("stroke-dasharray") == "0 5" and declared.get("stroke-linecap") == "round", selector
            assert declared.get("fill") == "none"
            # A pair already checked for text on a card (--ink-2 on --surface, 4,5:1 or more), and another than the data line's.
            assert declared.get("stroke") == "var(--ink-2)" != contrast.declared(css, ".chart .line").get("stroke")
        assert contrast.declared(css, ".chart .dash").get("stroke-dasharray") == "3 4"
