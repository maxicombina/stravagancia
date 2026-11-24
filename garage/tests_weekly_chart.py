"""garage-051 B6: the chart by week of Estadísticas (spec D20, D28, §6.4, §6.6 and §6.7 point 5)."""
import re
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .charts import line_chart
from .services.monthly import monthly_usage
from .services.rides import create_manual_ride
from .services.weekly import weekly_buckets
from .statistics_views import period_bounds
from .test_html import Node, accessible_text, find_all, parse, visible_text
from .tests_mobile_home import NOW, at, garage  # noqa: F401 (fixture)
from .tests_mobile_stats import get, now, page_of, riders  # noqa: F401 (fixtures)

UTC = dt_timezone.utc
MADRID = ZoneInfo("Europe/Madrid")
KM = Decimal(1000)
# NOW is Friday 16 October 2026: the twelve weeks run from Monday 27 July to the week of Monday 12 October, in progress.
NAMES = ["27 jul – 2 ago 2026", "3–9 ago 2026", "10–16 ago 2026", "17–23 ago 2026", "24–30 ago 2026", "31 ago – 6 sep 2026",
         "7–13 sep 2026", "14–20 sep 2026", "21–27 sep 2026", "28 sep – 4 oct 2026", "5–11 oct 2026", "12–18 oct 2026"]
LABELS = ["27", "ago", "10", "17", "24", "31", "sep", "14", "21", "28", "oct", "12"]
MONDAY = datetime(2026, 7, 27, tzinfo=MADRID)  # local midnight of the first of them
PERIOD_KEYS = ("12m", "year", "last", "all")
PERIOD_NAMES = ("12 meses", "Este año", "Año pasado", "Todo")


def ride(owner, started_at, km=None, climb=None, name="Salida"):
    values = {"distance_m": None if km is None else Decimal(str(km)) * KM, "elevation_gain_m": None if climb is None else Decimal(climb)}
    return create_manual_ride(owner, started_at=started_at, name=name, **{key: value for key, value in values.items() if value is not None})


def chart_panel(html):
    panels = find_all(parse(html), "section", aria_labelledby="chart-title")
    assert len(panels) <= 1, panels
    return panels[0] if panels else None


def chips_of(nav):
    """(text, query of its link as a dict, whether it is the current one) of each chip."""
    return [(visible_text(link), parse_qs(urlsplit(link.attrs["href"]).query),
             "on" in link.attrs["class"].split() and link.attrs.get("aria-current") in ("page", "true"))
            for link in find_all(nav, "a", cls="chip-link")]


def nav_with(node, texts):
    """The one nav of chips whose links read `texts`, or None."""
    navs = [nav for nav in find_all(node, "nav", cls="chips") if [text for text, _, _ in chips_of(nav)] == list(texts)]
    assert len(navs) <= 1, navs
    return navs[0] if navs else None


def group_chips(html):
    nav = nav_with(parse(html), ("Por mes", "Por semana"))
    if nav is not None:
        assert nav.attrs.get("aria-label"), "a nav of chips is named for a screen reader"
    return None if nav is None else chips_of(nav)


def tips(panel):
    return [point.attrs["data-tip"] for point in find_all(panel, "circle", cls="pt")]


def labels(panel):
    return ["".join(child for child in text.children if isinstance(child, str)) for group in find_all(panel, "g", cls="months")
            for text in find_all(group, "text")]


def heading(panel):
    head = find_all(panel, "div", cls="c-head")[0]
    return visible_text(find_all(head, "h2")[0]), visible_text(find_all(head, "span")[0])


def accessible_table(panel):
    """(caption, header cells, body rows as lists of cells) of the chart's sr-only table."""
    tables = find_all(panel, "table", cls="sr-only")
    assert len(tables) == 1, tables
    caption = accessible_text(find_all(tables[0], "caption")[0])
    header = [accessible_text(cell) for cell in find_all(find_all(tables[0], "thead")[0], "th")]
    rows = [[accessible_text(cell) for cell in row.children if isinstance(cell, Node)] for row in find_all(find_all(tables[0], "tbody")[0], "tr")]
    return caption, header, rows


def svg_label(panel):
    svgs = find_all(panel, "svg", role="group")
    assert len(svgs) == 1, svgs
    return svgs[0].attrs["aria-label"]


def view_of(html):
    """The raw HTML of the period chips and of the chart's panel: what the view by month or by week decides."""
    chips = re.search(r'<nav class="chips" aria-label="Período">.*?</nav>', html, re.S)
    panel = re.search(r'<section class="panel" aria-labelledby="chart-title">.*?</section>', html, re.S)
    assert chips and panel
    return chips.group(0), panel.group(0)


def follow(client, html, texts, text):
    """The page that the chip `text`, in the nav of chips reading `texts`, leads to."""
    nav = nav_with(parse(html), texts)
    assert nav is not None, texts
    [query] = [query for name, query, _ in chips_of(nav) if name == text]
    return get(client, **{key: values[0] for key, values in query.items()})[0]


def empty_text(panel):
    messages = find_all(panel, "p", cls="empty")
    assert len(messages) <= 1, messages
    return visible_text(messages[0]) if messages else None


class TestChips:
    @pytest.mark.parametrize("chart", ["km", "elevation"])
    @pytest.mark.parametrize("period", ["12m", "year", "all"])
    def test_group_chips_and_their_links(self, garage, client, now, period, chart):
        client.force_login(garage.owner)
        kept = {"period": [period], **({"chart": [chart]} if chart != "km" else {})}
        for group in (None, "week"):
            html, _ = get(client, period=period, **({"chart": chart} if chart != "km" else {}), **({"group": group} if group else {}))
            chips = group_chips(html)
            assert chips is not None, (period, chart, group)
            assert [(text, query) for text, query, _ in chips] == [("Por mes", kept), ("Por semana", {**kept, "group": ["week"]})]
            assert [current for _, _, current in chips] == ([True, False] if group is None else [False, True]), (period, chart, group)
            assert len(find_all(chart_panel(html), "nav", cls="chips")) == 2, "inside the chart, with «Km · Desnivel»"

    @pytest.mark.parametrize("chart", ["km", "elevation"])
    def test_every_chip_keeps_the_weekly_view(self, garage, client, now, chart):
        client.force_login(garage.owner)
        extra = {"chart": [chart]} if chart != "km" else {}
        params = {"chart": chart} if chart != "km" else {}
        for group in ("week", None):
            html, _ = get(client, period="year", **params, **({"group": group} if group else {}))
            page = parse(html)
            weekly = {"group": ["week"]} if group else {}
            periods = find_all(page, "nav", cls="chips", aria_label="Período")
            assert len(periods) == 1
            assert [query for _, query, _ in chips_of(periods[0])] == [{"period": [key], **extra, **weekly} for key in PERIOD_KEYS], group
            metrics = nav_with(chart_panel(html), ("Km", "Desnivel"))
            assert [query for _, query, _ in chips_of(metrics)] == [{"period": ["year"], **weekly},
                                                                   {"period": ["year"], "chart": ["elevation"], **weekly}], group
            assert metrics.attrs["aria-label"] == ("Qué se suma por semana" if group else "Qué se suma por mes")

    def test_weekly_chips_only_for_periods_that_end_now(self, garage, client, now):
        client.force_login(garage.owner)
        seen = {}
        for period in ("12m", "year", "all"):
            html, _ = get(client, period=period, group="week")
            assert group_chips(html) is not None, period
            panel = chart_panel(html)
            assert heading(panel)[0] == "Km por semana", period
            seen[period] = tips(panel)
        assert len(seen["12m"]) == 12 and seen["12m"] == seen["year"] == seen["all"], "the same twelve weeks, whatever the period"
        # «Año pasado» only has months: no chips, and ?group=week is ignored there, but for the links that carry it on.
        by_month, _ = get(client, period="last")
        asked, _ = get(client, period="last", group="week")
        assert group_chips(by_month) is None and group_chips(asked) is None
        assert heading(chart_panel(asked)) == ("Km por mes", "Año 2025")
        assert "group=week" not in "".join(view_of(by_month))
        assert "".join(view_of(asked)).count("&amp;group=week") == 6, "the four chips of period and the two of «Km · Desnivel»"
        assert tuple(part.replace("&amp;group=week", "") for part in view_of(asked)) == view_of(by_month), \
            "the chips and the chart of «Año pasado» are the same"

    @pytest.mark.parametrize("chart", ["km", "elevation"])
    def test_a_detour_through_last_year_keeps_the_weekly_view(self, garage, client, now, chart):
        # «Año pasado» only has months, but a visit there does not lose the view by week: back on a period
        # that ends now, by week again, as `chart` comes back (D20). By month, back by month.
        client.force_login(garage.owner)
        title = {"km": "Km", "elevation": "Desnivel"}[chart]
        other = "Km" if chart == "elevation" else "Desnivel"
        for group, per in (("week", "semana"), (None, "mes")):
            html, _ = get(client, period="12m", **({"chart": chart} if chart != "km" else {}), **({"group": group} if group else {}))
            last = follow(client, html, PERIOD_NAMES, "Año pasado")
            assert heading(chart_panel(last)) == (f"{title} por mes", "Año 2025") and group_chips(last) is None, group
            for name in ("12 meses", "Este año", "Todo"):
                assert heading(chart_panel(follow(client, last, PERIOD_NAMES, name)))[0] == f"{title} por {per}", (group, name)
            # Through the other figure of «Año pasado», too.
            switched = follow(client, last, ("Km", "Desnivel"), other)
            assert heading(chart_panel(switched)) == (f"{other} por mes", "Año 2025") and group_chips(switched) is None, group
            assert heading(chart_panel(follow(client, switched, PERIOD_NAMES, "12 meses")))[0] == f"{other} por {per}", group

    def test_the_custom_report_carries_the_view_on_as_it_carries_the_figure(self, garage, client, now):
        # «Personalizado» has no chart, nor chips of its own, but its period chips carry on what the address asked for:
        # `group=week` as `chart` (D20). Back on «12 meses», the chart by week of elevation.
        client.force_login(garage.owner)
        form = {"time_zone": "UTC", "started_from": "2026-01-01T00:00", "started_to": "2026-12-01T00:00"}
        html, _ = get(client, **form, chart="elevation", group="week")
        assert '<span class="chip-link on" aria-current="page">Personalizado</span>' in html
        assert chart_panel(html) is None and group_chips(html) is None and "Desnivel por" not in html
        periods = nav_with(parse(html), PERIOD_NAMES)
        assert [query for _, query, _ in chips_of(periods)] == [{"period": [key], "chart": ["elevation"], "group": ["week"]}
                                                                for key in PERIOD_KEYS]
        assert heading(chart_panel(follow(client, html, PERIOD_NAMES, "12 meses"))) == (
            "Desnivel por semana", "Últimas 12 semanas · la actual, en curso")
        # Without it, or with a value that is not a view, nothing to carry on: by month, as before.
        for group in (None, "nope", "WEEK"):
            html, _ = get(client, **form, **({"group": group} if group else {}))
            assert [query for _, query, _ in chips_of(nav_with(parse(html), PERIOD_NAMES))] == [{"period": [key]} for key in PERIOD_KEYS], group

    def test_an_unknown_group_is_by_month(self, garage, client, now):
        client.force_login(garage.owner)
        by_month = view_of(get(client, period="12m")[0])
        assert view_of(get(client, period="12m", group="nope")[0]) == view_of(get(client, period="12m", group="month")[0]) == by_month
        assert heading(chart_panel(get(client, period="12m", group="nope")[0]))[0] == "Km por mes"


class TestTheWeeklyChart:
    def test_the_weekly_chart_has_twelve_weeks_ending_now(self, riders, client, now):
        owner = riders()
        ride(owner, MONDAY - timedelta(minutes=30), 7)  # Sunday 26 July, 23:30: the week before the twelve
        ride(owner, MONDAY, 5)  # Monday 27 July at 00:00: the first one
        ride(owner, datetime(2026, 10, 11, 23, 59, 59, tzinfo=MADRID), 20)  # Sunday 11 October: the week before this one
        ride(owner, datetime(2026, 10, 12, tzinfo=MADRID), 12)  # Monday 12 October at 00:00: this one
        ride(owner, NOW - timedelta(hours=1), 3)
        panel = chart_panel(page_of(client, owner, period="12m", group="week"))
        assert heading(panel) == ("Km por semana", "Últimas 12 semanas · la actual, en curso")
        expected = {0: 5, 10: 20, 11: 15}
        assert tips(panel) == [f"{name}{' (en curso)' if index == 11 else ''}: {expected.get(index, 0)} km" for index, name in enumerate(NAMES)]
        assert labels(panel) == LABELS
        dashed = find_all(panel, "line", cls="line dash")
        assert len(dashed) == 1, "the week in progress, dashed as the month in progress"

    def test_the_viewers_zone_decides_the_week(self, riders, client, now):
        owner = riders()
        ride(owner, datetime(2026, 10, 12, 0, 30, tzinfo=MADRID), 10)  # Monday in Madrid, still Sunday 11 October in Buenos Aires
        madrid = tips(chart_panel(page_of(client, owner, period="12m", group="week")))
        assert madrid[-2:] == ["5–11 oct 2026: 0 km", "12–18 oct 2026 (en curso): 10 km"]
        client.cookies["garage_tz"] = "America/Argentina/Buenos_Aires"
        buenos_aires = tips(chart_panel(page_of(client, owner, period="12m", group="week")))
        assert buenos_aires[-2:] == ["5–11 oct 2026: 10 km", "12–18 oct 2026 (en curso): 0 km"]

    def test_the_weekly_table_and_aria_say_week(self, riders, client, now):
        owner = riders()
        ride(owner, at(2), 30, 300)  # Wednesday 14 October: this week
        ride(owner, at(30), 20, 200)  # Wednesday 16 September
        values = {11: ("30", "300 m"), 7: ("20", "200 m")}
        for chart, caption, column, figure in (("km", "Km por semana", "Km", 0), ("elevation", "Desnivel por semana (m)", "Desnivel", 1)):
            panel = chart_panel(page_of(client, owner, period="12m", group="week", chart=chart))
            assert heading(panel) == (column + " por semana", "Últimas 12 semanas · la actual, en curso"), chart
            assert accessible_table(panel) == (caption, ["Semana", column], [
                [f"{name}{' (en curso)' if index == 11 else ''}", values[index][figure] if index in values else ("0" if figure == 0 else "0 m")]
                for index, name in enumerate(NAMES)]), chart
            label = svg_label(panel)
            title = "Km" if chart == "km" else "Desnivel (m)"
            assert label.startswith(f"{title} por semana de 27 jul – 2 ago 2026 a 12–18 oct 2026. Máximo en 12–18 oct 2026 con "), label
            assert label.endswith(" Usa las flechas para ver cada semana."), label
        # In pair: by month the same rides read «Mes» and «cada mes», as before.
        monthly = chart_panel(page_of(client, owner, period="12m"))
        caption, header, rows = accessible_table(monthly)
        assert (caption, header, len(rows)) == ("Km por mes", ["Mes", "Km"], 12)
        assert svg_label(monthly).startswith("Km por mes de ") and svg_label(monthly).endswith(" Usa las flechas para ver cada mes.")

    def test_the_weekly_empty_texts_say_weeks(self, riders, client, now):
        nobody = riders()
        assert empty_text(chart_panel(page_of(client, nobody, period="12m", group="week"))) == "Aún no hay salidas en estas semanas."
        owner = riders()
        ride(owner, at(100), 40)  # 8 July: inside the twelve months, before the twelve weeks
        monthly = chart_panel(page_of(client, owner, period="12m"))
        assert empty_text(monthly) is None and find_all(monthly, "div", cls="chart"), "by month it has its chart"
        weekly = chart_panel(page_of(client, owner, period="12m", group="week"))
        assert empty_text(weekly) == "Aún no hay salidas en estas semanas." and not find_all(weekly, "div", cls="chart")
        ride(owner, at(5), 30)  # in the twelve weeks, without elevation
        assert empty_text(chart_panel(page_of(client, owner, period="12m", group="week"))) is None
        weekly = chart_panel(page_of(client, owner, period="12m", group="week", chart="elevation"))
        assert empty_text(weekly) == "Aún no hay desnivel registrado en estas semanas."
        monthly = chart_panel(page_of(client, owner, period="12m", chart="elevation"))
        assert empty_text(monthly) == "Aún no hay desnivel registrado en estos meses.", "the months keep their words"

    def test_the_weekly_elevation_note_counts_the_rides_of_its_weeks(self, riders, client, now):
        owner = riders()
        ride(owner, at(100), 40)  # without elevation, in the months but not in the weeks
        ride(owner, at(20), 30)
        ride(owner, at(10), 30)
        ride(owner, at(5), 30, 400)
        weekly = chart_panel(page_of(client, owner, period="12m", group="week", chart="elevation"))
        notes = [visible_text(note) for note in find_all(weekly, "p", cls="note") if "chart-key" not in note.attrs["class"].split()]
        assert len(notes) == 1 and notes[0].startswith("2 salidas de estas semanas no registran desnivel: lo mostrado es un mínimo."), notes
        monthly = chart_panel(page_of(client, owner, period="12m", chart="elevation"))
        notes = [visible_text(note) for note in find_all(monthly, "p", cls="note") if "chart-key" not in note.attrs["class"].split()]
        assert len(notes) == 1 and notes[0].startswith("3 salidas de estos meses no registran desnivel: lo mostrado es un mínimo."), notes

    def test_the_weekly_chart_draws_its_trend_per_week(self, riders, client, now):
        owner, recent = riders(), riders()
        # The first ride on Monday 27 July at 00:00: its week enters. 10 km more each whole week, and 100 m.
        for week in range(11):
            ride(owner, MONDAY + timedelta(weeks=week, days=2 if week else 0), 10 * (week + 1), 100 * (week + 1))
        ride(owner, at(1), 1, 10)
        panel = chart_panel(page_of(client, owner, period="12m", group="week"))
        assert [visible_text(key) for key in find_all(panel, "p", cls="chart-key")] == ["Tendencia: sube 10 km por semana"]
        assert len(find_all(find_all(panel, "div", cls="chart")[0], "line", cls="trend")) == 1
        panel = chart_panel(page_of(client, owner, period="12m", group="week", chart="elevation"))
        assert [visible_text(key) for key in find_all(panel, "p", cls="chart-key")] == ["Tendencia: sube 100 m por semana"]
        # The first ride two weeks ago: only one whole week that Garage knows.
        ride(recent, at(12), 30)
        ride(recent, at(5), 30)
        panel = chart_panel(page_of(client, recent, period="12m", group="week"))
        assert [visible_text(key) for key in find_all(panel, "p", cls="chart-key")] == [
            "Sin tendencia: hacen falta al menos 4 semanas completas desde tu primera salida."]

    def test_weeks_outside_the_period_still_count_their_rides(self, riders, client, monkeypatch):
        # Thursday 14 January 2027: «Este año» starts on the 1st, the twelve weeks in October 2026.
        monkeypatch.setattr("django.utils.timezone.now", lambda: datetime(2027, 1, 14, 12, tzinfo=UTC))
        owner = riders()
        ride(owner, datetime(2026, 12, 21, 10, tzinfo=MADRID), 30)
        ride(owner, datetime(2026, 12, 30, 10, tzinfo=MADRID), 10)
        ride(owner, datetime(2027, 1, 2, 10, tzinfo=MADRID), 5)
        ride(owner, datetime(2027, 1, 12, 10, tzinfo=MADRID), 8)
        html = page_of(client, owner, period="year", group="week")
        assert "<b>13</b><span>km</span>" in html and "<b>2</b><span>salidas</span>" in html, "the figures are those of the period"
        weeks = tips(chart_panel(html))
        assert len(weeks) == 12 and weeks[0].startswith("26 oct – 1 nov 2026: ")
        assert weeks[-4:] == ["21–27 dic 2026: 30 km", "28 dic 2026 – 3 ene 2027: 15 km", "4–10 ene 2027: 0 km", "11–17 ene 2027 (en curso): 8 km"]


class TestItsQueries:
    def test_the_weekly_chart_needs_no_monthly_query(self, garage, client, now):
        client.force_login(garage.owner)
        get(client, period="12m")
        _, monthly = get(client, period="12m")
        _, weekly = get(client, period="12m", group="week")
        _, end, through, months = period_bounds("12m", MADRID, NOW)
        with CaptureQueriesContext(connection) as queries:
            monthly_usage(garage.owner, all_rides=True, tz=MADRID, at=NOW, months=months, through=through)
        assert len(queries) > 0 and weekly == monthly - len(queries), (monthly, weekly, len(queries))
        # As many as before with more rides, in every one of the twelve weeks and before them, and with elevation.
        for number in range(14):
            create_manual_ride(garage.owner, started_at=at(7 * number + 1), bike=garage.gravel, name=f"Semana {number}",
                               distance_m=Decimal(1000 + number), elevation_gain_m=Decimal(10 * number))
        assert get(client, period="12m", group="week")[1] == weekly
        assert get(client, period="all", group="week", chart="elevation")[1] == weekly


class TestTheSheets:
    @pytest.mark.parametrize("sheet", ["bike", "item"])
    def test_the_detail_charts_keep_their_accessible_table(self, garage, client, now, sheet):
        client.force_login(garage.owner)
        url = reverse("garage:bike-detail", args=[garage.road.pk]) if sheet == "bike" else reverse("garage:item-detail", args=[garage.chain.pk])
        response = client.get(url)
        assert response.status_code == 200
        panel = chart_panel(response.content.decode())
        caption, header, rows = accessible_table(panel)
        assert (caption, header, len(rows)) == ("Km por mes", ["Mes", "Km"], 12)
        assert rows[0][0] == "noviembre 2025" and rows[-1][0] == "octubre 2026 (en curso)"
        assert [name for name, _ in rows].count("octubre 2026 (en curso)") == 1 and sum("(en curso)" in name for name, _ in rows) == 1
        # The road bike's four rides of 100 km, and the chain on it all along.
        assert {name: value for name, value in rows if value != "0"} == {"mayo 2026": "100", "julio 2026": "100", "agosto 2026": "100",
                                                                          "octubre 2026 (en curso)": "100"}
        assert svg_label(panel).endswith(" Usa las flechas para ver cada mes.")


class TestTheWords:
    def test_line_chart_names_its_period(self):
        buckets = weekly_buckets([], weeks=3, tz=MADRID, at=NOW).buckets
        assert line_chart(buckets, per="semana").summary == "Aún no hay salidas en estas semanas."
        assert line_chart(buckets).summary == "Aún no hay salidas en estos meses.", "by default, by month as before"
        rides = [SimpleNamespace(started_at=NOW - timedelta(days=8), distance_m=Decimal(42000))]
        buckets = weekly_buckets(rides, weeks=3, tz=MADRID, at=NOW).buckets
        assert line_chart(buckets, per="semana").summary == "Km por semana de 28 sep – 4 oct 2026 a 12–18 oct 2026. Máximo en 5–11 oct 2026 con 42 km."
        assert line_chart(buckets).summary.startswith("Km por mes de 28 sep – 4 oct 2026 a "), "by default, by month as before"
