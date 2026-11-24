"""garage-051 B16: «Esta semana» and the goal in the weekly chart (spec D22, D23, D25, §6.7, §7 and §11.3)."""
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from test_support import contrast

from .charts import line_chart
from .models import Bike, WeeklyGoal
from .services.ownership import create_inventory
from .services.rides import create_manual_ride
from .test_html import find_all, parse, visible_text
from .tests_mobile_home import garage  # noqa: F401 (fixture)
from .tests_mobile_stats import get, now, page_of, riders  # noqa: F401 (fixtures)
from .tests_ui_guards import stylesheet

UTC = dt_timezone.utc
MADRID = ZoneInfo("Europe/Madrid")
KM = Decimal(1000)
# NOW is Friday 16 October 2026, 14:00 in Madrid: the week in progress runs from Monday 12 October, the eleven before it from
# Monday 27 July. In the weekly chart they sit at positions 0 (27 July) to 11 (this week), each 278 / 12 units wide from x = 34.
MONDAY = date(2026, 10, 12)
PERIODS = ("12m", "year", "last", "all")


def week(n):
    """The Monday of the week n weeks before the one in progress (0: this one)."""
    return MONDAY - timedelta(weeks=n)


def day(n, weekday=1, hour=10, minute=0):
    """An instant in Madrid, `weekday` days after the Monday of week n (1: Tuesday)."""
    return datetime.combine(week(n) + timedelta(days=weekday), time(hour, minute), tzinfo=MADRID)


def ride(owner, when, km=None, name="Salida"):
    known = {} if km is None else {"distance_m": Decimal(str(km)) * KM}
    return create_manual_ride(owner, started_at=when, name=name, **known)


def goal(owner, monday, km):
    return WeeklyGoal.objects.create(owner=owner, valid_from=monday, distance_m=None if km is None else Decimal(str(km)) * KM)


def week_panel(html):
    panels = find_all(parse(html), "section", aria_labelledby="week-title")
    assert len(panels) <= 1, panels
    return panels[0] if panels else None


def ring_of(panel):
    """(figure, caption, chip, classes) of the ring of the week, or None without a goal."""
    gauges = find_all(panel, "div", cls="gauge")
    assert len(gauges) <= 1, gauges
    if not gauges:
        return None
    gauge = gauges[0]
    texts = [visible_text(find_all(gauge, "text", cls=name)[0]) for name in ("g-num", "g-lbl")]
    return (*texts, visible_text(find_all(gauge, "span", cls="chip")[0]), set(gauge.attrs["class"].split()))


def arc_of(panel):
    """(filled, whole) of the ring's arc, None when nothing is filled."""
    arcs = find_all(panel, "circle", cls="arc")
    assert len(arcs) <= 1, arcs
    return tuple(float(part) for part in arcs[0].attrs["stroke-dasharray"].split()) if arcs else None


def head_of(panel):
    head = find_all(panel, "div", cls="c-head")[0]
    return visible_text(find_all(head, "h2")[0]), visible_text(find_all(head, "span")[0])


def lines(panel):
    """Each paragraph of the panel, as the eye reads it."""
    return [visible_text(paragraph) for paragraph in find_all(panel, "p")]


def links(panel):
    return [(visible_text(link), link.attrs["href"], {"link", "solo"} <= set(link.attrs.get("class", "").split()))
            for link in find_all(panel, "a")]


def count_lines(panel):
    return [line for line in lines(panel) if line.startswith(("Cumplido en", "Semana anterior", "Semana del")) or "sin saber" in line]


def this_week(client, owner, **params):
    panel = week_panel(page_of(client, owner, **{"period": "12m", **params}))
    assert panel is not None
    return panel


def chart_of(html):
    panels = find_all(parse(html), "section", aria_labelledby="chart-title")
    assert len(panels) == 1, panels
    return panels[0]


def goal_lines(panel):
    return [line.attrs["points"] for line in find_all(panel, "polyline", cls="goal")]


def read(tip):
    """A tip as one reads it: its no-break spaces only choose where the bubble may wrap."""
    return tip.replace("\N{NO-BREAK SPACE}", " ")


def raw_tips(panel):
    return [point.attrs["data-tip"] for point in find_all(panel, "circle", cls="pt")]


def tips(panel):
    return [read(tip) for tip in raw_tips(panel)]


def keys(panel):
    """(classes of the sample's line, words) of each line of the chart's key."""
    return [([line.attrs["class"] for line in find_all(key, "line")], visible_text(key)) for key in find_all(panel, "p", cls="chart-key")]


class TestThisWeek:
    def test_this_week_with_a_goal(self, riders, client, now):
        owner, other = riders(), riders()
        goal(owner, MONDAY, 65)
        ride(owner, day(0, 1), 20)
        ride(owner, day(0, 2), 22)
        ride(owner, day(1, 6, 23, 30), 30, name="Domingo anterior")  # 23:30 of last Sunday in Madrid: the week before
        ride(other, day(0, 1), 50, name="De otro")
        html = page_of(client, owner, period="12m")
        panel = week_panel(html)
        assert panel is not None and "panel" in panel.attrs["class"].split()
        assert head_of(panel) == ("Esta semana", "lun 12 – dom 18 oct")
        assert ring_of(panel)[:3] == ("42", "de 65 km", "64 %")
        assert find_all(panel, "svg", role="img")[0].attrs["aria-label"] == "42 de 65 km esta semana: 64 %."
        filled, whole = arc_of(panel)
        assert 0 < filled < whole
        assert "Quedan 23 km; la semana acaba el domingo 18." in lines(panel)
        assert "Objetivo cumplido" not in visible_text(panel) and "sin distancia" not in visible_text(panel)
        assert links(panel) == [("Cambiar objetivo", reverse("garage:statistics-goal"), True)]
        # At the top of Estadísticas, before the chips of the period: it does not depend on them.
        assert html.index('id="week-title"') < html.index('aria-label="Período"')

    def test_an_empty_week_with_a_goal(self, riders, client, now):
        owner = riders()
        goal(owner, MONDAY, 65)
        panel = this_week(client, owner)
        assert ring_of(panel)[:3] == ("0", "de 65 km", "0 %")
        assert arc_of(panel) is None
        assert "Quedan 65 km; la semana acaba el domingo 18." in lines(panel)

    def test_this_week_with_rides_without_distance_is_a_minimum(self, riders, client, now):
        known, lacking, met = riders(), riders(), riders()
        for owner in (known, lacking, met):
            goal(owner, MONDAY, 65)
        for owner in (known, lacking):
            ride(owner, day(0, 1), 20)
            ride(owner, day(0, 2), 22)
        ride(lacking, day(0, 3), None, name="Sin distancia")
        ride(met, day(0, 1), 66)
        ride(met, day(0, 2), None, name="Sin distancia")
        note = "1 sin distancia: los km son un mínimo."
        panel = this_week(client, lacking)
        assert ring_of(panel)[:3] == ("≥ 42", "de 65 km", "≥ 64 %")
        assert "Quedan como mucho 23 km; la semana acaba el domingo 18." in lines(panel) and note in lines(panel)
        panel = this_week(client, known)
        assert ring_of(panel)[:3] == ("42", "de 65 km", "64 %")
        text = visible_text(panel)
        assert "≥" not in text and "como mucho" not in text and note not in lines(panel)
        # The known sum already reaches the goal: met, and the rides without distance are still said.
        panel = this_week(client, met)
        assert ring_of(panel)[:3] == ("≥ 66", "de 65 km", "≥ 101 %")
        assert "Objetivo cumplido." in lines(panel) and note in lines(panel) and "Quedan" not in visible_text(panel)

    def test_rounding_never_says_met_too_early(self, riders, client, now):
        short, exact = riders(), riders()
        for owner, km in ((short, "64.96"), (exact, "65")):
            goal(owner, MONDAY, 65)
            ride(owner, day(0, 2), km)
        panel = this_week(client, short)
        assert ring_of(panel)[:3] == ("64,9", "de 65 km", "99 %")
        assert "Quedan 0,1 km; la semana acaba el domingo 18." in lines(panel)
        assert "Objetivo cumplido" not in visible_text(panel)
        filled, whole = arc_of(panel)
        assert filled < whole
        panel = this_week(client, exact)
        assert ring_of(panel)[:3] == ("65", "de 65 km", "100 %")
        assert "Objetivo cumplido." in lines(panel) and "Quedan" not in visible_text(panel)
        filled, whole = arc_of(panel)
        assert filled == whole

    def test_the_goal_is_shown_as_set(self, riders, client, now):
        # The goal page takes one decimal and confirms «Objetivo semanal: 150,5 km desde esta semana.»: the ring says that same goal,
        # never a whole km rounded half up (B16-R1-02), so «de 151 km» never stands by «Objetivo cumplido.» with 150,5 ridden.
        met, short, large = riders(), riders(), riders()
        for owner, target, km in ((met, "150.5", "150.5"), (short, "120.3", "120.2"), (large, 1500, 10)):
            goal(owner, MONDAY, target)
            ride(owner, day(0, 2), km)
        panel = this_week(client, met)
        assert ring_of(panel)[:3] == ("150", "de 150,5 km", "100 %") and "Objetivo cumplido." in lines(panel)
        assert find_all(panel, "svg", role="img")[0].attrs["aria-label"] == "150 de 150,5 km esta semana: 100 %."
        panel = this_week(client, short)
        assert ring_of(panel)[:3] == ("120", "de 120,3 km", "99 %")
        assert "Quedan 0,1 km; la semana acaba el domingo 18." in lines(panel) and "Objetivo cumplido" not in visible_text(panel)
        assert ring_of(this_week(client, large))[:3] == ("10", "de 1.500 km", "0 %")

    def test_one_km_left_is_singular(self, riders, client, now):
        owner = riders()
        goal(owner, MONDAY, "65.5")
        ride(owner, day(0, 2), "64.5")
        panel = this_week(client, owner)
        assert ring_of(panel)[:3] == ("64,5", "de 65,5 km", "98 %")
        assert "Queda 1 km; la semana acaba el domingo 18." in lines(panel)

    @pytest.mark.parametrize(("km", "chip", "deeper"), [("72.8", "112 %", set()), ("97.43", "149 %", set()), ("97.5", "150 %", {"over-150"}),
                                                       ("129.99", "199 %", {"over-150"}), ("130", "200 %", {"over-200"})])
    def test_goal_met_and_past_150_and_200(self, riders, client, now, km, chip, deeper):
        owner = riders()
        goal(owner, MONDAY, 65)
        ride(owner, day(0, 2), km)
        panel = this_week(client, owner)
        *_, shown, classes = ring_of(panel)
        assert shown == chip and "Objetivo cumplido." in lines(panel)
        # Full at 100 %; deeper only past 150 % and 200 % of the percent shown, as the rings of maintenance; never a warning's color.
        assert classes == {"gauge", "goal-ring"} | deeper
        filled, whole = arc_of(panel)
        assert filled == whole
        assert not [node for node in find_all(panel) if any(name.startswith("st-") for name in node.attrs.get("class", "").split())]

    def test_the_ring_takes_the_brand_and_its_deeper_tones(self):
        css = stylesheet()
        assert contrast.declared(css, ".goal-ring") == {"--c": "var(--primary)", "--soft": "var(--primary-soft)"}
        assert contrast.declared(css, ".goal-ring.over-150") == {"--c": "var(--primary-150)"}
        assert contrast.declared(css, ".goal-ring.over-200") == {"--c": "var(--primary-200)"}
        tones = [contrast.theme_tokens(contrast.token_blocks(css), theme) for theme in contrast.THEMES]
        for tokens in tones:
            assert len({tokens["--primary"], tokens["--primary-150"], tokens["--primary-200"]}) == 3, "three tones of the brand"
        # An arc on its card, on the page and on its track; the goal's line on its card and on the page: 3:1 at least, in both themes.
        pairs = [(tone, background, contrast.GRAPHIC, "anillo del objetivo") for tone in ("--primary-150", "--primary-200")
                 for background in ("--surface", "--bg", "--primary-soft")]
        pairs += [("--goal", background, contrast.GRAPHIC, "línea del objetivo") for background in ("--surface", "--bg")]
        checks = contrast.check(css, pairs=pairs)
        assert len(checks) == 2 * len(pairs) and all(check.passed for check in checks), [check for check in checks if not check.passed]

    def test_without_goal_it_offers_to_define_one(self, riders, client, now):
        owner, single, removed, framed = riders(), riders(), riders(), riders()
        for index, km in enumerate((10, 12, 20)):
            ride(owner, day(0, 2, 8 + index), km)
        ride(single, day(0, 2), 12)
        goal(removed, week(3), 50)
        goal(removed, MONDAY, None)  # removed from this week on: the earlier weeks keep theirs
        goal(framed, MONDAY, 65)
        panel = this_week(client, owner)
        assert ring_of(panel) is None
        assert "42 km esta semana · 3 salidas" in lines(panel) and "Sin objetivo semanal." in lines(panel)
        assert links(panel) == [("Definir objetivo semanal", reverse("garage:statistics-goal"), True)]
        assert "12 km esta semana · 1 salida" in lines(this_week(client, single))
        panel = this_week(client, removed)
        assert ring_of(panel) is None and "0 km esta semana · 0 salidas" in lines(panel) and "Sin objetivo semanal." in lines(panel)
        assert links(panel) == [("Definir objetivo semanal", reverse("garage:statistics-goal"), True)]
        # With a goal, the other link, as tall.
        panel = this_week(client, framed)
        assert "Sin objetivo semanal." not in lines(panel)
        assert links(panel) == [("Cambiar objetivo", reverse("garage:statistics-goal"), True)]

    def test_the_count_of_earlier_weeks_only_with_a_goal_this_week(self, riders, client, now):
        # §6.7: without a goal the panel is «… km esta semana · N salidas», «Sin objetivo semanal.» and «Definir objetivo semanal»; the
        # count of the weeks before goes under the ring, with «Cambiar objetivo» (D22). The same weeks, the goal kept or removed this week.
        kept, removed = riders(), riders()
        for owner, now_goal in ((kept, []), (removed, [(MONDAY, None)])):
            season(owner, first=(day(8, 0, 0), 60), weeks={7: [60], 6: [40], 5: [60], 4: [60]}, goals=[(week(8), 50)] + now_goal)
        assert count_lines(this_week(client, kept)) == ["Cumplido en 4 de las 8 semanas anteriores."]
        panel = this_week(client, removed)
        assert ring_of(panel) is None
        assert lines(panel) == ["0 km esta semana · 0 salidas", "Sin objetivo semanal.", "Definir objetivo semanal"]

    def test_without_goal_a_ride_without_distance_makes_a_minimum(self, riders, client, now):
        owner = riders()
        for index, km in enumerate((10, 12, 20, None)):
            ride(owner, day(0, 2, 8 + index), km)
        panel = this_week(client, owner)
        assert "≥ 42 km esta semana · 4 salidas" in lines(panel) and "1 sin distancia: los km son un mínimo." in lines(panel)

    def test_the_ride_count_keeps_the_bounds_of_the_week(self, riders, client, now):
        # §7: a week is half-open, [Monday 00:00, next Monday), and the one in progress ends at `at`. A ride at 00:00:00 of this
        # Monday is of this week, for its km and its count alike; one at 23:59:59 of the Sunday before, or one starting right at
        # `at`, is in neither (B16-R2-02).
        owner = riders()
        ride(owner, datetime(2026, 10, 12, 0, 0, tzinfo=MADRID), 5, name="Lunes 00:00")
        ride(owner, datetime(2026, 10, 11, 23, 59, 59, tzinfo=MADRID), 7, name="Domingo 23:59:59")
        ride(owner, now, 9, name="Ahora mismo")
        assert lines(this_week(client, owner))[0] == "5 km esta semana · 1 salida"

    def test_the_week_is_the_one_of_the_viewer(self, riders, client, monkeypatch):
        # Monday 12 October, 00:30 in Madrid: still Sunday 11 in UTC and in Buenos Aires (19:30).
        monkeypatch.setattr("django.utils.timezone.now", lambda: datetime(2026, 10, 12, 0, 30, tzinfo=MADRID).astimezone(UTC))
        owner = riders()
        ride(owner, datetime(2026, 10, 11, 23, tzinfo=MADRID), 10, name="Domingo")
        ride(owner, datetime(2026, 10, 12, 0, 10, tzinfo=MADRID), 5, name="Lunes")
        panel = this_week(client, owner)
        assert head_of(panel) == ("Esta semana", "lun 12 – dom 18 oct")
        assert "5 km esta semana · 1 salida" in lines(panel)
        client.cookies["garage_tz"] = "America/Argentina/Buenos_Aires"
        panel = this_week(client, owner)
        assert head_of(panel) == ("Esta semana", "lun 5 – dom 11 oct")
        assert "15 km esta semana · 2 salidas" in lines(panel)

    def test_a_week_across_two_months(self, riders, client, monkeypatch):
        monkeypatch.setattr("django.utils.timezone.now", lambda: datetime(2026, 9, 30, 12, tzinfo=MADRID).astimezone(UTC))
        owner = riders()
        goal(owner, date(2026, 9, 28), 65)
        panel = this_week(client, owner)
        assert head_of(panel) == ("Esta semana", "lun 28 sep – dom 4 oct")
        assert "Quedan 65 km; la semana acaba el domingo 4." in lines(panel)

    @pytest.mark.parametrize("period", PERIODS)
    def test_this_week_shows_in_last_year_too(self, riders, client, now, period):
        owner = riders()
        goal(owner, MONDAY, 65)
        ride(owner, day(0, 1), 20)
        ride(owner, day(0, 2), 22)
        ride(owner, datetime(2025, 6, 1, 10, tzinfo=MADRID), 100, name="Año pasado")
        assert ring_of(this_week(client, owner, period=period))[:3] == ("42", "de 65 km", "64 %")

    def test_custom_shows_it_only_without_a_filter(self, riders, client, now):
        owner = riders()
        bike = create_inventory(owner, Bike, name="Carretera")
        goal(owner, MONDAY, 65)
        ride(owner, day(0, 1), 42)
        client.force_login(owner)
        unfiltered = week_panel(get(client, started_from="2026-01-01T00:00", time_zone="Europe/Madrid")[0])
        assert unfiltered is not None and ring_of(unfiltered)[:3] == ("42", "de 65 km", "64 %")
        assert week_panel(get(client, bike=str(bike.pk), time_zone="Europe/Madrid")[0]) is None
        assert week_panel(get(client, bike=str(bike.pk), started_from="2026-01-01T00:00", time_zone="Europe/Madrid")[0]) is None

    def test_a_long_figure_takes_a_smaller_type_in_the_ring(self, riders, client, now):
        # As the maintenance rings: 36 px hold five characters inside the ring; «≥ 64,9» has six.
        short, lacking = riders(), riders()
        for owner in (short, lacking):
            goal(owner, MONDAY, 65)
            ride(owner, day(0, 2), "64.96")
        ride(lacking, day(0, 3), None, name="Sin distancia")
        gauge = find_all(this_week(client, lacking), "div", cls="gauge")[0]
        assert [(visible_text(text), text.attrs["class"]) for text in find_all(gauge, "text", cls="g-num")] == [("≥ 64,9", "g-num long")]
        gauge = find_all(this_week(client, short), "div", cls="gauge")[0]
        assert [(visible_text(text), text.attrs["class"]) for text in find_all(gauge, "text", cls="g-num")] == [("64,9", "g-num")]

    def test_a_custom_zone_does_not_move_the_week(self, riders, client, monkeypatch):
        # The zone of «Personalizado» is for its bounds; the week is still the viewer's (D19): at 00:30 of Monday in Madrid, Monday's.
        monkeypatch.setattr("django.utils.timezone.now", lambda: datetime(2026, 10, 12, 0, 30, tzinfo=MADRID).astimezone(UTC))
        owner = riders()
        ride(owner, datetime(2026, 10, 11, 23, tzinfo=MADRID), 10, name="Domingo")
        client.force_login(owner)
        panel = week_panel(get(client, started_from="2026-01-01T00:00", time_zone="America/Argentina/Buenos_Aires")[0])
        assert head_of(panel) == ("Esta semana", "lun 12 – dom 18 oct") and "0 km esta semana · 0 salidas" in lines(panel)

    def test_no_report_no_week(self, riders, client, monkeypatch):
        # The very first instant of the year: «Este año» has no report (statistics_views), so neither this panel.
        monkeypatch.setattr("django.utils.timezone.now", lambda: datetime(2027, 1, 1, tzinfo=MADRID).astimezone(UTC))
        owner = riders()
        goal(owner, date(2026, 12, 28), 65)
        assert week_panel(page_of(client, owner, period="year")) is None
        assert week_panel(page_of(client, owner, period="12m")) is not None


def season(owner, *, first, weeks, goals):
    """`first` is the first ride (with its km), `weeks` the km of each earlier week (n: list of km, None for a ride without distance)."""
    ride(owner, first[0], first[1], name="Primera")
    for n, distances in weeks.items():
        for index, km in enumerate(distances):
            ride(owner, day(n, 2, 10 + index), km, name=f"Semana {n}")
    for monday, km in goals:
        goal(owner, monday, km)


# Week 11 holds the first ride; 10, 7, 4 and 2 are met (50 km exactly and a known sum that reaches it, the rides without distance
# aside), 9, 6 (49,999 km) and 5 (no ride) are not, 8 lacks a distance and is short: «sin saber»; 3 has no goal; this one is met already.
WEEKS = {10: [60], 9: [40], 8: [30, None], 7: [50], 6: ["49.999"], 5: [], 4: [60, None], 3: [100], 2: [55], 1: [10], 0: [60]}
GOALS = [(week(20), 50), (week(3), None), (week(2), 50)]


class TestTheWeeksBefore:
    @pytest.mark.parametrize(("first", "count"), [(day(11, 5), "Cumplido en 4 de las 9 semanas anteriores."),
                                                  (day(11, 0, 0), "Cumplido en 5 de las 10 semanas anteriores."),
                                                  (day(30, 3), "Cumplido en 4 de las 10 semanas anteriores.")])
    def test_weeks_met_count_only_complete_weeks_with_a_goal(self, riders, client, now, first, count):
        # A first ride on a Saturday: of the days before it Garage knows nothing, so its week does not count. On a Monday at 00:00
        # its week counts, as every week after a first ride months before.
        owner = riders()
        season(owner, first=(first, 100), weeks=WEEKS, goals=GOALS)
        panel = this_week(client, owner)
        assert "Objetivo cumplido." in lines(panel), "this week is met, and still it does not count"
        assert count_lines(panel) == [f"{count} 1 sin saber: hay salidas sin distancia."]

    @pytest.mark.parametrize(("distances", "line"), [([60], "Semana anterior: cumplido."), ([40], "Semana anterior: no cumplido."),
                                                     ([40, None], "Semana anterior: sin saber (hay salidas sin distancia).")])
    def test_the_count_texts_for_one(self, riders, client, now, distances, line):
        owner = riders()
        season(owner, first=(day(2, 2), 10), weeks={1: distances}, goals=[(week(5), 50)])
        assert count_lines(this_week(client, owner)) == [line]

    @pytest.mark.parametrize(("distances", "line"), [([60], "Semana del 28 sep: cumplido."), ([40], "Semana del 28 sep: no cumplido."),
                                                     ([40, None], "Semana del 28 sep: sin saber (hay salidas sin distancia).")])
    def test_one_week_that_is_not_the_previous_one_is_named(self, riders, client, now, distances, line):
        # The goal removed last week and set again this one: the only week that counts is the one before last, so «Semana anterior»
        # would speak of last week, which had no goal and 10 km (B16-R1-03). That week is named by its Monday instead.
        owner = riders()
        season(owner, first=(day(2, 0, 0), 0), weeks={2: distances, 1: [10]}, goals=[(week(2), 50), (week(1), None), (MONDAY, 50)])
        assert count_lines(this_week(client, owner)) == [line]

    def test_a_goal_without_any_ride_counts_no_week(self, riders, client, now):
        # D23, §7: the weeks before the first ride do not count, so without any ride none does (B16-R1-05). With one ride long ago, all do.
        idle, early = riders(), riders()
        for owner in (idle, early):
            goal(owner, week(5), 50)
        ride(early, day(30), 10, name="Hace mucho")
        panel = this_week(client, idle)
        assert ring_of(panel)[:3] == ("0", "de 50 km", "0 %") and count_lines(panel) == []
        assert count_lines(this_week(client, early)) == ["Cumplido en 0 de las 11 semanas anteriores."]

    def test_the_count_texts_for_two_and_none(self, riders, client, now):
        two, previous, current = riders(), riders(), riders()
        season(two, first=(day(3, 2), 10), weeks={2: [60], 1: [40]}, goals=[(week(5), 50)])
        assert count_lines(this_week(client, two)) == ["Cumplido en 1 de las 2 semanas anteriores."]
        # The first ride last week or this one: no week to count, no line.
        season(previous, first=(day(1, 2), 60), weeks={}, goals=[(week(5), 50)])
        season(current, first=(day(0, 1), 60), weeks={}, goals=[(week(5), 50)])
        for owner in (previous, current):
            panel = this_week(client, owner)
            assert count_lines(panel) == [] and ring_of(panel) is not None

    def test_the_first_goal_covers_earlier_weeks(self, riders, client, now):
        owner = riders()
        # Set this week, the first one ever: it holds for the eleven weeks before as well (P2).
        season(owner, first=(day(30), 10), weeks={n: [60 if n % 2 else 30] for n in range(1, 12)}, goals=[(MONDAY, 50)])
        assert count_lines(this_week(client, owner)) == ["Cumplido en 6 de las 11 semanas anteriores."]
        chart = chart_of(page_of(client, owner, period="12m", group="week"))
        assert len(goal_lines(chart)) == 1
        points = goal_lines(chart)[0].split()
        assert (points[0].split(",")[0], points[-1].split(",")[0]) == ("34.00", "312.00"), "across the twelve weeks"
        assert len({point.split(",")[1] for point in points}) == 1
        assert all(tip.endswith(" · objetivo 50 km") for tip in tips(chart)) and len(tips(chart)) == 12


class TestTheGoalLine:
    def test_the_goal_line_steps_and_a_week_without_goal_has_none(self, riders, client, now):
        stepped, broken = riders(), riders()
        for owner in (stepped, broken):
            season(owner, first=(day(30), 10), weeks={n: [10] for n in range(0, 12)}, goals=[])
        goal(stepped, week(6), 120)
        goal(stepped, week(2), 140)
        # 120 from position 0 (the first goal holds backwards) to 8, 140 from 9 (week 2) on; 140 is the top, of a scale to 150.
        chart = chart_of(page_of(client, stepped, period="12m", group="week"))
        assert goal_lines(chart) == ["34.00,44.00 242.50,44.00 242.50,28.00 312.00,28.00"]
        assert [tip.rpartition(" · ")[2] for tip in tips(chart)] == ["objetivo 120 km"] * 9 + ["objetivo 140 km"] * 3
        for monday, km in ((week(20), 60), (week(5), None), (week(3), 80)):
            goal(broken, monday, km)
        # Weeks 5 and 4 (positions 6 and 7) have no goal: no line there; 80 is the top of a scale to 80.
        chart = chart_of(page_of(client, broken, period="12m", group="week"))
        assert goal_lines(chart) == ["34.00,50.00 173.00,50.00", "219.33,20.00 312.00,20.00"]
        assert ["objetivo" in tip for tip in tips(chart)] == [True] * 6 + [False] * 2 + [True] * 4
        assert keys(chart)[0] == (["goal"], "Objetivo: 80 km")

    def test_the_goal_line_only_on_weekly_km(self, riders, client, now):
        owner = riders()
        season(owner, first=(day(30), 10), weeks={n: [30] for n in range(0, 12)}, goals=[(week(20), 65)])
        chart = chart_of(page_of(client, owner, period="12m", group="week"))
        assert len(goal_lines(chart)) == 1 and ("goal", "Objetivo: 65 km") in [(" ".join(names), words) for names, words in keys(chart)]
        assert tips(chart)[-1] == "12–18 oct 2026 (en curso): 30 km · objetivo 65 km"
        for params in ({}, {"chart": "elevation", "group": "week"}, {"chart": "elevation"}):
            chart = chart_of(page_of(client, owner, period="12m", **params))
            assert goal_lines(chart) == [] and not find_all(chart, cls="goal"), params
            assert not [tip for tip in tips(chart) if "objetivo" in tip] and "Objetivo" not in visible_text(chart), params

    def test_the_goal_line_says_the_goal_as_set(self, riders, client, now):
        # One decimal, as the goal page takes it and confirms it, from 100 km up too (B16-R1-02).
        owner = riders()
        season(owner, first=(day(30), 10), weeks={n: [10] for n in range(0, 12)}, goals=[(week(20), "150.5")])
        chart = chart_of(page_of(client, owner, period="12m", group="week"))
        assert tips(chart)[-1] == "12–18 oct 2026 (en curso): 10 km · objetivo 150,5 km"
        assert keys(chart)[0] == (["goal"], "Objetivo: 150,5 km")

    def test_beside_its_goal_a_week_never_reads_as_met_before_it_is(self, riders, client, now):
        # D22, D30, §7 «Redondeos del objetivo»: beside its goal, what is done rounds down, so the chart says what the panel and the
        # count say: 64,96 of 65 and 139,6 of 140 are not met. With a ride without distance it is a minimum, «≥», as «sin saber»
        # says; 65,000 of 65 is met and reads so (B16-R2-01).
        current, last, unknown, met = riders(), riders(), riders(), riders()
        season(current, first=(day(30), 10), weeks={}, goals=[(MONDAY, 65)])
        ride(current, day(0, 2), "64.96")
        season(last, first=(day(1, 0, 0), "139.6"), weeks={}, goals=[(week(5), 140)])
        season(unknown, first=(day(1, 0, 0), 40), weeks={1: [None]}, goals=[(week(5), 50)])
        season(met, first=(day(30), 10), weeks={}, goals=[(MONDAY, 65)])
        ride(met, day(0, 2), "65.000")

        def seen(owner):
            html = page_of(client, owner, period="12m", group="week")
            chart, panel = chart_of(html), week_panel(html)
            summary = [svg.attrs["aria-label"] for svg in find_all(chart, "svg") if svg.attrs.get("role") == "group"][0]
            return panel, tips(chart), [visible_text(label) for label in find_all(chart, "text", cls="val")], summary

        panel, shown, labels, summary = seen(current)
        assert ring_of(panel)[:3] == ("64,9", "de 65 km", "99 %") and "Objetivo cumplido." not in lines(panel)
        assert shown[-1] == "12–18 oct 2026 (en curso): 64,9 km · objetivo 65 km"
        assert labels == ["64,9"] and "Máximo en 12–18 oct 2026 con 64,9 km." in summary
        panel, shown, labels, summary = seen(last)
        assert count_lines(panel) == ["Semana anterior: no cumplido."]
        assert shown[-2:] == ["5–11 oct 2026: 139 km · objetivo 140 km", "12–18 oct 2026 (en curso): 0 km · objetivo 140 km"]
        assert labels == ["139", "0"] and "Máximo en 5–11 oct 2026 con 139 km." in summary
        panel, shown, labels, summary = seen(unknown)
        assert count_lines(panel) == ["Semana anterior: sin saber (hay salidas sin distancia)."]
        assert shown[-2] == "5–11 oct 2026: ≥ 40 km · objetivo 50 km" and labels[0] == "≥ 40"
        panel, shown, labels, summary = seen(met)
        assert ring_of(panel)[:3] == ("65", "de 65 km", "100 %") and "Objetivo cumplido." in lines(panel)
        assert shown[-1] == "12–18 oct 2026 (en curso): 65 km · objetivo 65 km" and labels == ["65"]

    def test_a_tip_wraps_before_the_goal_and_never_past_the_chart(self, riders, client, now):
        # At 320 px «23–29 nov 2026 (en curso): 42 km · objetivo 140 km» is wider than the chart and ran off the page (B16-R1-01).
        # garage.js keeps a bubble 2 px inside each side of its chart, which it can only when the bubble is no wider than the chart
        # less those 4 px: so it may wrap, and keeps its single line while that fits.
        tip = contrast.declared(stylesheet(), ".tip")
        assert (tip.get("white-space"), tip.get("width"), tip.get("max-width")) == (None, "max-content", "calc(100% - 4px)")
        # When it wraps, «objetivo 140 km» goes whole to the next line and «·» ends the first: no space of the goal's part can break
        # but the one after «·».
        owner = riders()
        season(owner, first=(day(30), 10), weeks={n: [10] for n in range(1, 12)}, goals=[(week(20), 140)])
        chart = chart_of(page_of(client, owner, period="12m", group="week"))
        assert tips(chart)[-1] == "12–18 oct 2026 (en curso): 0 km · objetivo 140 km"
        assert [tip.split(" ")[-2:] for tip in raw_tips(chart)] == [["km\N{NO-BREAK SPACE}·", "objetivo\N{NO-BREAK SPACE}140\N{NO-BREAK SPACE}km"]] * 12

    def test_twelve_empty_weeks_with_a_goal_keep_the_chart(self, riders, client, now):
        owner = riders()
        goal(owner, MONDAY, 65)
        chart = chart_of(page_of(client, owner, period="12m", group="week"))
        assert not find_all(chart, "p", cls="empty")
        assert goal_lines(chart) == ["34.00,42.50 312.00,42.50"], "y(65) on a scale to 80"

    def test_goal_trend_and_current_week_have_distinct_styles(self, riders, client, now):
        css = stylesheet()
        dashes = {name: contrast.declared(css, f".chart .{name}").get("stroke-dasharray") for name in ("goal", "trend", "dash")}
        assert dashes == {"goal": "6 4", "trend": "0 5", "dash": "3 4"}
        strokes = {name: contrast.declared(css, f".chart .{name}").get("stroke") for name in ("goal", "trend", "line")}
        assert strokes == {"goal": "var(--goal)", "trend": "var(--ink-2)", "line": "var(--primary)"}
        assert contrast.declared(css, ".chart-key .goal").get("stroke-dasharray") == "6 4", "the key's sample, the same mark"
        # In the page: the goal's line, the trend's and the week in progress, and a key with a sample of the goal and of the trend.
        owner = riders()
        season(owner, first=(day(30), 10), weeks={n: [10 * (12 - n)] for n in range(0, 12)}, goals=[(week(20), 65)])
        chart = chart_of(page_of(client, owner, period="12m", group="week"))
        assert [len(find_all(chart, cls=name)) for name in ("goal", "trend", "dash")] == [2, 2, 1], "the trend and the goal with their sample"
        assert keys(chart) == [(["goal"], "Objetivo: 65 km"), (["trend"], "Tendencia: sube 10 km por semana")]
        assert all(svg.attrs.get("aria-hidden") == "true" for key in find_all(chart, "p", cls="chart-key") for svg in find_all(key, "svg"))


class TestTheChart:
    """line_chart with a reference (D25): pure, no queries."""

    @staticmethod
    def buckets(values, *, partial=True, missing=()):
        """`missing`, the rides without the value of each period (0 when not given)."""
        missing = tuple(missing) + (0,) * (len(values) - len(missing))
        return [SimpleNamespace(value=None if value is None else Decimal(value) * KM, name=f"s{index}", label=str(index),
                                missing=missing[index], partial=partial and index == len(values) - 1, start=None)
                for index, value in enumerate(values)]

    def test_beside_its_goal_a_value_rounds_down_and_a_minimum_says_so(self):
        # D22, D30: with its goal, a period's value rounds down wherever the chart writes it (its tip, its label and the summary's
        # maximum), and with rides lacking it, it is a minimum, «≥», kept whole with its figure. A period without a goal reads as
        # before: to the nearest and without «≥», as in every chart without a goal (B16-R2-01).
        buckets = self.buckets(["139.6", "64.96", 40, "64.96"], missing=(0, 0, 1, 1))
        chart = line_chart(buckets, per="semana", reference=[140 * KM, 65 * KM, 50 * KM, None])
        assert [read(point.tip) for point in chart.points] == ["s0: 139 km · objetivo 140 km", "s1: 64,9 km · objetivo 65 km",
                                                               "s2: ≥ 40 km · objetivo 50 km", "s3 (en curso): 65 km"]
        assert chart.points[2].tip.startswith("s2: ≥\N{NO-BREAK SPACE}40 km")
        assert [text for _, _, text in chart.value_labels] == ["139", "65"]
        assert chart.summary == "Km por semana de s0 a s3. Máximo en s0 con 139 km."
        plain = line_chart(buckets, per="semana")
        assert [point.tip for point in plain.points] == ["s0: 140 km", "s1: 65 km", "s2: 40 km", "s3 (en curso): 65 km"]
        assert [text for _, _, text in plain.value_labels] == ["140", "65"]
        assert plain.summary == "Km por semana de s0 a s3. Máximo en s0 con 140 km."
        # A minimum as the maximum: the label and the summary say so too; the label of the week in progress rounds down as well.
        lacking = line_chart(self.buckets(["99.96", "9.96"], missing=(2, 0)), per="semana", reference=[100 * KM, 100 * KM])
        assert [text for _, _, text in lacking.value_labels] == ["≥\N{NO-BREAK SPACE}99,9", "9,9"]
        assert lacking.summary.endswith("Máximo en s0 con ≥\N{NO-BREAK SPACE}99,9 km.")

    def test_the_reference_draws_steps_and_breaks(self):
        chart = line_chart(self.buckets([10, 20, 30, 40]), per="semana", reference=[None, 50 * KM, 50 * KM, 60 * KM])
        # Four weeks of 69,5 units from x = 34; a scale to 60: y(50) = 40 and y(60) = 20.
        assert chart.reference_lines == ("103.50,40.00 242.50,40.00 242.50,20.00 312.00,20.00",)
        assert [read(point.tip) for point in chart.points] == ["s0: 10 km", "s1: 20 km · objetivo 50 km", "s2: 30 km · objetivo 50 km",
                                                               "s3 (en curso): 40 km · objetivo 60 km"]
        assert chart.reference_text == "Objetivo: 60 km"
        broken = line_chart(self.buckets([10, None, 30, 40]), per="semana", reference=[Decimal("65500"), None, 60 * KM, None])
        # A scale to 80: y(65,5) = 41,75 and y(60) = 50.
        assert broken.reference_lines == ("34.00,41.75 103.50,41.75", "173.00,50.00 242.50,50.00")
        assert [read(point.tip) for point in broken.points] == ["s0: 10 km · objetivo 65,5 km", "s1: sin datos", "s2: 30 km · objetivo 60 km",
                                                                "s3 (en curso): 40 km"]
        assert broken.reference_text == "Objetivo: 60 km", "the last goal the line shows"

    def test_without_any_reference_the_chart_is_the_one_of_before(self):
        buckets = self.buckets([10, 20, 30, 40])
        plain = line_chart(buckets, per="semana")
        assert line_chart(buckets, per="semana", reference=[None] * 4) == plain
        assert (plain.reference_lines, plain.reference_text) == ((), "")


class TestQueries:
    @pytest.mark.parametrize("group", ["month", "week"])
    def test_statistics_queries_plus_one_and_constant(self, garage, client, now, group):
        """Spec §6.8: the goals are read once, in the snapshot of statistics(); B2 and B6 measured 29 by month and 24 by week."""
        client.force_login(garage.owner)
        params = {"period": "12m", **({"group": "week"} if group == "week" else {})}
        get(client, **params)
        _, before = get(client, **params)
        assert before == {"month": 30, "week": 25}[group], before
        # More goals, more weeks with rides, and rides without distance: as many.
        for n in range(14):
            goal(garage.owner, week(n), 50 + n)
            ride(garage.owner, day(n, 2), 10 + n, name=f"Semana {n}")
            ride(garage.owner, day(n, 3), None, name=f"Sin distancia {n}")
        assert get(client, **params)[1] == before
        assert get(client, **{**params, "period": "all", "chart": "elevation"})[1] == before

    def test_the_goals_are_read_once_and_not_with_a_filter(self, riders, client, now):
        owner = riders()
        bike = create_inventory(owner, Bike, name="Carretera")
        goal(owner, MONDAY, 65)
        client.force_login(owner)
        for params, reads in (({"period": "12m"}, 1), ({"period": "last", "group": "week"}, 1), ({"time_zone": "Europe/Madrid"}, 1),
                              ({"bike": str(bike.pk), "time_zone": "Europe/Madrid"}, 0)):
            with CaptureQueriesContext(connection) as queries:
                client.get(reverse("garage:statistics"), params)
            assert sum('FROM "garage_weeklygoal"' in query["sql"] for query in queries) == reads, params
