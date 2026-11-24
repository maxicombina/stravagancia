"""garage-032.3: statistics by period, monthly chart of every ride, split by bike and gear, spending."""
import re
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.template.loader import render_to_string
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from test_support import contrast

from .models import Item, ServiceEvent, ServiceType
from .services.installations import create_installation
from .services.maintenance import save_maintenance
from .services.monthly import monthly_usage
from .services.ownership import InventoryWriteError, create_inventory
from .services.rides import create_manual_ride
from .services.statistics import StatisticMetric, statistics
from .statistics_views import period_bounds
from .test_html import Node, accessible_text, find_all, parse, visible_text
from .tests_mobile_home import NOW, at, garage  # noqa: F401 (fixture)
from .tests_ui_guards import stylesheet

UTC = dt_timezone.utc
MADRID = ZoneInfo("Europe/Madrid")
BUENOS_AIRES = ZoneInfo("America/Argentina/Buenos_Aires")
WRITES = {"INSERT", "UPDATE", "DELETE"}


class TestPeriods:
    def test_bounds_in_the_viewer_zone(self):
        now = datetime(2026, 10, 16, 23, 30, tzinfo=UTC)  # already 17 oct in Madrid, still 16 oct in Buenos Aires
        assert period_bounds("12m", MADRID, now) == (datetime(2025, 11, 1, tzinfo=MADRID), now, (2026, 10), 12)
        assert period_bounds("year", BUENOS_AIRES, now) == (datetime(2026, 1, 1, tzinfo=BUENOS_AIRES), now, (2026, 10), 10)
        assert period_bounds("last", MADRID, now) == (datetime(2025, 1, 1, tzinfo=MADRID), datetime(2026, 1, 1, tzinfo=MADRID), (2025, 12), 12)
        assert period_bounds("all", MADRID, now) == (None, now, (2026, 10), 12)

    def test_year_boundary_is_local(self):
        now = datetime(2026, 12, 31, 23, 30, tzinfo=UTC)  # 1 Jan 2027 in Madrid
        assert period_bounds("12m", MADRID, now)[0] == datetime(2026, 2, 1, tzinfo=MADRID)
        assert period_bounds("year", MADRID, now)[:1] == (datetime(2027, 1, 1, tzinfo=MADRID),)
        assert period_bounds("year", BUENOS_AIRES, now)[0] == datetime(2026, 1, 1, tzinfo=BUENOS_AIRES)


class TestMonthlyAllRides:
    def test_every_ride_with_or_without_bike(self, garage):
        series = monthly_usage(garage.owner, all_rides=True, tz=MADRID, at=NOW)
        assert sum(b.value for b in series.buckets) == Decimal(400000 + 50000 + 92400 + 1000)
        assert [b.partial for b in series.buckets] == [False] * 11 + [True]

    def test_through_a_past_month_has_no_partial_bucket(self, garage):
        series = monthly_usage(garage.owner, all_rides=True, tz=MADRID, at=NOW, through=(2025, 12))
        assert series.buckets[-1].name == "diciembre 2025" and not any(b.partial for b in series.buckets)
        assert all(b.value == 0 for b in series.buckets)

    @pytest.mark.parametrize("case", ["future", "month13", "bool", "text", "two targets", "no target"])
    def test_rejects(self, garage, case):
        kwargs = {"future": {"all_rides": True, "through": (2026, 11)}, "month13": {"all_rides": True, "through": (2026, 13)},
                  "bool": {"all_rides": True, "through": (True, 1)}, "text": {"all_rides": True, "through": "2026-01"},
                  "two targets": {"all_rides": True, "bike": garage.road}, "no target": {}}[case]
        with pytest.raises(InventoryWriteError):
            monthly_usage(garage.owner, tz=MADRID, at=NOW, **kwargs)


class TestReport:
    def test_overall_and_no_bike(self, garage):
        create_manual_ride(garage.owner, started_at=at(2), bike=garage.road, name="Sin distancia")
        report = statistics(garage.owner, started_from=at(160), started_to=NOW)
        km, hours, rides, elevation = report.overall
        assert (km.value, km.missing_values, rides.value) == (Decimal(400000 + 50000 + 92400 + 1000), 1, 8)
        assert (elevation.value, elevation.missing_values) == (None, 8), "no ride has elevation: unknown, never zero"
        assert hours.value == Decimal(4 * 14400 + 9000)
        assert (report.no_bike[0].value, report.no_bike[2].value, report.unknown_bike_rides) == (Decimal(93400), 2, 2)


def get(client, **params):
    with CaptureQueriesContext(connection) as queries:
        response = client.get(reverse("garage:statistics"), params)
    assert response.status_code == 200 and "no-store" in response.headers["Cache-Control"]
    assert not [q for q in queries if q["sql"].lstrip().split()[0].upper() in WRITES]
    return response.content.decode(), len(queries)


class TestPage:
    def test_default_period_and_chips(self, garage, client):
        client.force_login(garage.owner)
        html, count = get(client)
        assert count <= 32, count
        assert '<a class="chip-link on" href="?period=12m" aria-current="page">12 meses</a>' in html
        assert "<script>" not in html and ' style="' not in html and "SECRET" not in html
        for text in ("Km por mes", "Por bici", "Material más usado", "Gasto en mantenimiento", "Informe detallado y filtros", "Del 1 "):
            assert text in html, text

    def test_all_period_figures(self, garage, client):
        kind = save_maintenance(garage.owner, ServiceType, name="Lavado")
        save_maintenance(garage.owner, ServiceEvent, bike=garage.road, service_type=kind, performed_at=at(5), amount=Decimal("10.5"), currency="EUR")
        save_maintenance(garage.owner, ServiceEvent, item=garage.chain, service_type=kind, performed_at=at(6), amount=Decimal("4"), currency="EUR")
        save_maintenance(garage.owner, ServiceEvent, item=garage.chain, service_type=kind, performed_at=at(7), amount=Decimal("3"), currency="USD")
        save_maintenance(garage.owner, ServiceEvent, item=garage.helmet, service_type=kind, performed_at=at(8))
        from .services.ownership import update_inventory
        update_inventory(garage.owner, Item, garage.chain.pk, purchase_amount=Decimal("99"), purchase_currency="EUR", acquisition_anchor_at=at(300))
        client.force_login(garage.owner)
        html, _ = get(client, period="all")
        for text in ("Todo lo registrado", "<b>543</b>", "Carretera", "<b>400</b>", "Gravel", "Sin bici",
                     f'href="{reverse("garage:usage-ride-list")}?pending=1"', "Casco", "<b>14,50</b>", "<b>3,00</b>", "USD",
                     "1 sin importe: el gasto real es al menos esto.", "Últimos 12 meses"):
            assert text in html, text
        assert "2 salidas · revisar" in visible_text(parse(html))
        assert "<b>113,50</b>" not in html  # the purchase is never added to the spending

    def test_custom_form_keeps_the_detailed_report(self, garage, client):
        client.force_login(garage.owner)
        html, _ = get(client, time_zone="UTC", started_from="2026-01-01T00:00", started_to="2026-12-01T00:00")
        assert '<span class="chip-link on" aria-current="page">Personalizado</span>' in html and "Km por mes" not in html
        assert '<details class="more" open>' in html and "Uso observado del período" in html
        assert "Del 1 ene 2026 hasta el 1 dic 2026 (sin incluir)" in html

    def test_unbound_form_shows_the_viewer_zone(self, garage, client):
        client.force_login(garage.owner)
        client.cookies["garage_tz"] = "America/Argentina/Buenos_Aires"
        html, _ = get(client, period="year")
        assert 'name="time_zone" value="America/Argentina/Buenos_Aires"' in html and 'type="datetime-local" name="started_from"' in html

    def test_query_count_is_constant(self, garage, client):
        client.force_login(garage.owner)
        get(client, period="all")
        _, before = get(client, period="all")
        for number in range(10):
            create_inventory(garage.owner, Item, name=f"Extra {number}", category=garage.helmet.category)
            create_manual_ride(garage.owner, started_at=at(number + 1), bike=garage.gravel, name=f"E{number}", distance_m=Decimal(1000))
        _, after = get(client, period="all")
        assert after == before, (before, after)

    def test_unknown_period_falls_back(self, garage, client):
        client.force_login(garage.owner)
        html, _ = get(client, period="nope")
        assert 'href="?period=12m" aria-current="page"' in html


class TestAnillos:
    """Spec garage-050 F3e-2: the figures as tiles and the sections in cards. The words, the figures and their order stay."""

    @staticmethod
    def figures(html):
        page = parse(html)
        # garage-051 B2 changes this on purpose: «Ritmo» brings tiles of its own, in its section. Today's are the others, still one row.
        pace = [box for section in find_all(page, "section", aria_labelledby="pace-title") for box in find_all(section, "div", cls="stats")]
        boxes = [box for box in find_all(page, "div", cls="stats") if box not in pace]
        assert len(boxes) == 1, boxes
        return boxes[0], [child for child in boxes[0].children if isinstance(child, Node)]

    @staticmethod
    def read(tile):
        return visible_text(find_all(tile, "b")[0]), visible_text(find_all(tile, "span")[0])

    def test_each_figure_is_a_tile_of_its_own(self, garage, client):
        client.force_login(garage.owner)
        html, _ = get(client, period="all")
        box, tiles = self.figures(html)
        assert box.attrs["class"] == "stats", "no ride has elevation: three figures"
        assert [tile.attrs["class"] for tile in tiles] == ["card"] * 3
        assert [self.read(tile) for tile in tiles] == [("543", "km"), ("18,5", "h en movimiento"), ("7", "salidas")]

    def test_the_tile_keeps_the_figure_before_its_caption(self, garage, client):
        client.force_login(garage.owner)
        _, tiles = self.figures(get(client, period="all")[0])
        for tile in tiles:
            assert [child.tag for child in tile.children if isinstance(child, Node)] == ["b", "span"], tile

    def test_elevation_is_a_fourth_tile(self, garage, client):
        create_manual_ride(garage.owner, started_at=at(2), bike=garage.road, name="Con desnivel", distance_m=Decimal(1000), elevation_gain_m=Decimal(1200))
        client.force_login(garage.owner)
        box, tiles = self.figures(get(client, period="all")[0])
        assert box.attrs["class"] == "stats four"
        assert [tile.attrs["class"] for tile in tiles] == ["card"] * 4
        assert self.read(tiles[3]) == ("↑ 1.200", "m de desnivel")

    def test_only_this_screen_has_figures_in_cards(self, garage, client):
        """On Bici the figures already sit in a card: a card in each would be a card in a card."""
        client.force_login(garage.owner)
        html = client.get(reverse("garage:bike-detail", args=[garage.road.pk])).content.decode()
        boxes = find_all(parse(html), "div", cls="stats")
        assert boxes
        assert not [box for box in boxes if find_all(box, cls="card")]

    @pytest.mark.parametrize("title", ["bikes-title", "items-title", "spending-title"])
    def test_each_section_is_a_card(self, garage, client, title):
        client.force_login(garage.owner)
        html, _ = get(client, period="all")
        sections = find_all(parse(html), "section", aria_labelledby=title)
        assert len(sections) == 1 and {"sec", "card"} <= set(sections[0].attrs["class"].split())
        assert find_all(sections[0], "h2", id=title), "its own title, inside it"

    def test_the_chart_keeps_its_panel_and_gets_no_second_card(self, garage, client):
        client.force_login(garage.owner)
        html, _ = get(client, period="all")
        panel = find_all(parse(html), "section", aria_labelledby="chart-title")[0]
        assert panel.attrs["class"] == "panel"

    def test_share_of_a_bike_takes_no_state(self, garage, client):
        """Spec §3.1: no st-* above it, so the bar falls back to --primary. «Sin bici» is to be reviewed, and says so with its color."""
        client.force_login(garage.owner)
        rows = find_all(parse(get(client, period="all")[0]), "section", aria_labelledby="bikes-title")[0]
        entries = find_all(rows, "a", cls="entry")
        names = [visible_text(find_all(entry, cls="entry-name")[0]) for entry in entries]
        assert names == ["Carretera", "Gravel", "Sin bici"]
        assert all(find_all(entry, "svg", cls="bar share") for entry in entries)
        assert [[name for name in entry.attrs["class"].split() if name.startswith("st-")] for entry in entries] == [[], [], ["st-review"]]

    def test_an_empty_section_stays_a_card_with_its_message(self, django_user_model, client):
        client.force_login(django_user_model.objects.create_user("sin-datos", password="x"))
        page = parse(get(client, period="all")[0])
        for title, message in (("bikes-title", "Sin salidas en este período."), ("spending-title", "Sin importes declarados en este período.")):
            section = find_all(page, "section", aria_labelledby=title)[0]
            assert "card" in section.attrs["class"].split() and message in visible_text(section)

    def test_without_a_report_there_are_no_tiles_and_no_cards(self, garage, client, monkeypatch):
        monkeypatch.setattr("django.utils.timezone.now", lambda: datetime(2026, 1, 1, tzinfo=MADRID).astimezone(UTC))
        client.force_login(garage.owner)
        page = parse(get(client, period="year")[0])
        assert not find_all(page, "div", cls="stats") and not find_all(page, "section", cls="sec")

    def test_the_detailed_report_keeps_its_figures(self, garage, client):
        """Spec §5, `statistics_metrics.html`: generic treatment, its structure and its words do not change."""
        client.force_login(garage.owner)
        page = parse(get(client, period="all")[0])
        report = find_all(page, "details", cls="more")[0]
        grid = find_all(report, "div", cls="grid")[0]
        metrics = [child for child in grid.children if isinstance(child, Node)]
        assert metrics and all(find_all(metric, "strong") for metric in metrics)
        assert "Km:" in visible_text(metrics[0])


class TestBoundariesAndConsistency:
    @pytest.fixture
    def edges(self, garage):
        # Local midnights in Madrid: 1 nov 2025 (after the October change), 1 jan 2026.
        for name, instant, km in (("Antes nov", datetime(2025, 10, 31, 23, 30, tzinfo=MADRID), 1000),
                                  ("Nov 00:30", datetime(2025, 11, 1, 0, 30, tzinfo=MADRID), 2000),
                                  ("Nochevieja", datetime(2025, 12, 31, 23, 30, tzinfo=MADRID), 4000),
                                  ("Año nuevo", datetime(2026, 1, 1, 0, 30, tzinfo=MADRID), 8000)):
            create_manual_ride(garage.owner, started_at=instant, bike=garage.gravel, name=name, distance_m=Decimal(km), moving_time_s=Decimal(60))
        return garage

    @pytest.mark.parametrize("period", ["12m", "year", "last"])
    def test_figures_match_the_chart(self, edges, period):
        now = datetime(2026, 10, 16, 12, tzinfo=UTC)
        start, end, through, months = period_bounds(period, MADRID, now)
        report = statistics(edges.owner, started_from=start, started_to=end)
        series = monthly_usage(edges.owner, all_rides=True, tz=MADRID, at=now, months=months, through=through)
        assert sum(b.value for b in series.buckets) == report.overall[0].value
        names = {"12m": 2000 + 4000 + 8000, "year": 8000, "last": 1000 + 2000 + 4000}
        expected = {"12m": Decimal(400000 + 50000 + 92400 + 1000 + names["12m"]), "year": Decimal(400000 + 50000 + 92400 + 1000 + names["year"]),
                    "last": Decimal(names["last"])}[period]
        assert report.overall[0].value == expected

    def test_first_instant_of_the_year_has_no_data_yet(self, garage, client, monkeypatch):
        monkeypatch.setattr("django.utils.timezone.now", lambda: datetime(2026, 1, 1, tzinfo=MADRID).astimezone(UTC))
        client.force_login(garage.owner)
        html, _ = get(client, period="year")
        assert "Aún no hay datos en este período." in html

    def test_missing_times_are_flagged(self, garage, client):
        client.force_login(garage.owner)
        html, _ = get(client, period="all")
        assert "sin tiempo en movimiento: las horas son un mínimo." in html


class TestCustomScope:
    def test_filters_show_only_the_detailed_report(self, garage, client):
        client.force_login(garage.owner)
        html, _ = get(client, time_zone="UTC", item=str(garage.chain.pk))
        assert "Filtrado por bici, categoría u objeto" in html and "Por bici" not in html and "Gasto en mantenimiento" not in html
        assert "Uso observado del período" in html

    def test_dates_follow_the_form_zone(self, garage, client):
        client.force_login(garage.owner)
        client.cookies["garage_tz"] = "Europe/Madrid"
        html, _ = get(client, time_zone="America/Argentina/Buenos_Aires", started_from="2026-01-01T00:00", started_to="2026-12-01T00:00")
        assert "Del 1 ene 2026 hasta el 1 dic 2026 (sin incluir)" in html


class TestBudgetWithEverything:
    def test_query_count_is_constant(self, garage, client):
        from .services.baselines import record_baseline
        from .services.installations import create_installation
        from .models import Bike
        client.force_login(garage.owner)
        get(client, period="12m")
        _, before = get(client, period="12m")
        kind = save_maintenance(garage.owner, ServiceType, name="Lavado")
        for number in range(6):
            bike = create_inventory(garage.owner, Bike, name=f"Bici {number}")
            item = create_inventory(garage.owner, Item, name=f"Pieza {number}", category=garage.helmet.category)
            create_installation(garage.owner, item=item, bike=bike, parent_item=None, started_at=at(40), ended_at=None, slot=None)
            create_manual_ride(garage.owner, started_at=at(number + 1), bike=bike, name=f"B{number}", distance_m=Decimal(1000))
            save_maintenance(garage.owner, ServiceEvent, item=item, service_type=kind, performed_at=at(3), amount=Decimal(2), currency="EUR")
            record_baseline(garage.owner, item=item, metric="distance_m", scope="lifetime", cut_at=at(50), value=Decimal(100), source="manual")
        _, after = get(client, period="12m")
        assert after == before, (before, after)

    def test_open_end_and_exact_bounds(self, garage, client):
        client.force_login(garage.owner)
        client.cookies["garage_tz"] = "Europe/Madrid"
        html, _ = get(client, time_zone="Europe/Madrid", started_from="2026-01-01T07:30")
        assert "Del <time" in html and "1 ene 2026, 7:30</time> hasta hoy" in html


SECONDS = datetime(2026, 10, 17, 10, 7, 30, 123456, tzinfo=UTC)  # 12:07:30,123456 in Madrid: a `now()` with seconds and microseconds
MICROSECONDS = re.compile(r"\d:\d{2}:\d{2},\d{6}")


def detailed_report(client, **params):
    reports = find_all(parse(get(client, **params)[0]), "details", cls="more")
    assert len(reports) == 1
    return reports[0]


def fold_headings(report, summary):
    """The headings of every fold of the report with that summary («Montajes en el período»…), row after row."""
    return [visible_text(heading) for fold in find_all(report, "details") if visible_text(find_all(fold, "summary")[0]) == summary
            for heading in find_all(fold, "h4")]


class TestDetailedReportFormats:
    """garage-047 F22 (D16): Spanish figures in the detailed report, and its «now» to the minute."""

    @pytest.fixture
    def seconds(self, monkeypatch):
        monkeypatch.setattr("django.utils.timezone.now", lambda: SECONDS)
        return SECONDS

    def test_statistics_detail_has_no_microseconds(self, garage, client, seconds):
        """The period, the totals and the headings of the two folds end at the «now» of the report: «12:07», not «12:07:30,123456»."""
        kind = save_maintenance(garage.owner, ServiceType, name="Lavado")
        # An intervention and a mount that start with seconds: in a heading they also read to the minute (exact in `datetime`).
        save_maintenance(garage.owner, ServiceEvent, item=garage.chain, service_type=kind, performed_at=at(30) + timedelta(seconds=42))
        create_installation(garage.owner, item=garage.light, bike=garage.gravel, parent_item=None,
                            started_at=at(5) + timedelta(seconds=15, microseconds=250000), ended_at=None, slot=None)
        client.force_login(garage.owner)
        report = detailed_report(client, period="all")
        text = visible_text(report)
        assert "Período observado: Todo lo registrado → 17 oct 2026, 12:07." in text
        totals = [visible_text(heading) for heading in find_all(report, "h3") if visible_text(heading).startswith("Totales acumulados")]
        assert totals and set(totals) == {"Totales acumulados a 17 oct 2026, 12:07"}
        mounts, services = fold_headings(report, "Montajes en el período"), fold_headings(report, "Períodos entre intervenciones")
        assert "Montaje en Gravel · 11 oct 2026, 14:00 → 17 oct 2026, 12:07" in mounts
        assert services == ["Lavado · 16 sep 2026, 14:00 → 17 oct 2026, 12:07"]
        assert all(heading.endswith(" → 17 oct 2026, 12:07") for heading in mounts), mounts
        assert not MICROSECONDS.search(text) and not re.search(r"\d:\d{2}:\d{2}", text), "no seconds in the report"
        for exact in ("2026-10-17T10:07:30.123456Z", "2026-10-11T12:00:15.250000Z", "2026-09-16T12:00:42Z"):
            assert find_all(report, "time", datetime=exact), exact

    @pytest.mark.parametrize("name,value,shown", [
        ("distance_m", Decimal(2795000), "Km: 2.795"),  # the demo: «Km: 2795.000»
        ("moving_time_s", Decimal("387003.6"), "Horas en movimiento: 108"),  # «107.501»
        ("ride_count", Decimal(39), "Salidas: 39"),  # «39.000»
        ("elevation_gain_m", Decimal("12345.6"), "Desnivel (m): 12.346"),
        ("distance_m", Decimal(92440), "Km: 92,4"),
        ("moving_time_s", Decimal(0), "Horas en movimiento: 0"),
        ("distance_m", None, "Km: Desconocido"),
    ])
    def test_statistics_detail_uses_spanish_figures(self, name, value, shown):
        html = render_to_string("garage/statistics_metrics.html", {"metrics": [StatisticMetric(name, value)], "user_tz": MADRID})
        assert visible_text(parse(html)).startswith(f"{shown} · Histórico parcial"), visible_text(parse(html))

    def test_the_detailed_report_of_the_page_uses_spanish_figures(self, garage, client):
        client.force_login(garage.owner)
        report = detailed_report(client, period="all")
        road = [card for card in find_all(report, "article", cls="card") if visible_text(find_all(card, "h2")[0]) == "Carretera"]
        assert len(road) == 1
        observed = find_all(road[0], "div", cls="grid")[0]
        figures = [visible_text(child).split(" · ")[0] for child in observed.children if isinstance(child, Node)]
        assert figures == ["Km: 400", "Horas en movimiento: 16", "Salidas: 4", "Desnivel (m): Desconocido"]

    def test_costs_use_a_decimal_comma(self, garage, client, seconds):
        from .services.baselines import record_baseline
        from .services.ownership import update_inventory
        kind = save_maintenance(garage.owner, ServiceType, name="Lavado")
        save_maintenance(garage.owner, ServiceEvent, bike=garage.road, service_type=kind, performed_at=at(5), amount=Decimal("1234.5"), currency="EUR")
        # The chain's cost per km since it was bought can be worked out: a reading of its whole use since then, at the end of the report.
        update_inventory(garage.owner, Item, garage.chain.pk, purchase_amount=Decimal("1234.5"), purchase_currency="EUR", acquisition_anchor_at=at(300))
        record_baseline(garage.owner, item=garage.chain, metric="distance_m", scope="acquisition", cut_at=SECONDS, value=Decimal(400000), source="manual")
        client.force_login(garage.owner)
        html, _ = get(client, period="all")
        assert "1.234,50 EUR · Intervenciones del período; distancia observada del período<br>Coste/km no calculable" in html
        # 1.234,50 EUR over 400 km: 3,08625 EUR/km, to four decimals.
        assert "1.234,50 EUR · Compra e intervenciones registradas desde adquisición; uso total adquisición, todas las bicis<br>3,0863 EUR/km (costes declarados)." in html
        assert "1234.50" not in html and "3.0863" not in html


# garage-051 B2: «Ritmo» and «Por salida» (spec D1–D6, D26, D30, §6.1, §6.7 points 4 and 6) ---------------------------

def ride_of(owner, day, km=None, seconds=None, climb=None, *, sport="cycling", bike=None):
    """A manual ride `day` days before NOW: km, moving seconds and metres of climb, left unknown when None."""
    values = {"distance_m": None if km is None else Decimal(str(km)) * 1000, "moving_time_s": None if seconds is None else Decimal(seconds),
              "elevation_gain_m": None if climb is None else Decimal(climb)}
    return create_manual_ride(owner, started_at=at(day), bike=bike, name=f"Salida {day}", sport_type=sport,
                              **{key: value for key, value in values.items() if value is not None})


def example(owner, **kwargs):
    """The set of spec §6.1: 100 km in 3,5 h with 1.400 m (28,571… km/h, 1,4 %, 14 m/km and 400 m/h)."""
    return [ride_of(owner, 2, 10, 1800, 500, **kwargs), ride_of(owner, 3, 90, 10800, 900, **kwargs)]


def pace_of(html):
    """The «Ritmo» section, or None."""
    sections = find_all(parse(html), "section", aria_labelledby="pace-title")
    assert len(sections) <= 1, sections
    return sections[0] if sections else None


def pace_tiles(section):
    boxes = find_all(section, "div", cls="stats")
    assert len(boxes) == 1, boxes
    return boxes[0], [(visible_text(find_all(tile, "b")[0]), visible_text(find_all(tile, "span")[0]))
                      for tile in boxes[0].children if isinstance(tile, Node)]


def pace_note(section):
    notes = find_all(section, "p", cls="note")
    assert len(notes) <= 1, notes
    return visible_text(notes[0]) if notes else None


def per_ride_of(html):
    """The «Por salida» section, or None."""
    sections = find_all(parse(html), "section", aria_labelledby="per-ride-title")
    assert len(sections) <= 1, sections
    return sections[0] if sections else None


def table_rows(section):
    tables = find_all(section, "table")
    assert len(tables) == 1, tables
    return [[visible_text(cell) for cell in row.children if isinstance(cell, Node)] for row in find_all(tables[0], "tr")]


@pytest.fixture
def now(monkeypatch):
    """The page's «now» is NOW: «12 meses» holds the rides of the last days, whatever day the tests run."""
    monkeypatch.setattr("django.utils.timezone.now", lambda: NOW)
    return NOW


@pytest.fixture
def riders(django_user_model):
    """Fresh users, each with only the rides a test gives them."""
    names = iter(range(100))
    return lambda: django_user_model.objects.create_user(f"ritmo-{next(names)}", password="test-only-password")


def page_of(client, owner, **params):
    client.force_login(owner)
    return get(client, **params)[0]


class TestPace:
    def test_pace_cards_show_speed_climb_and_climb_per_hour(self, riders, client, now):
        owner, other = riders(), riders()
        example(owner)
        ride_of(owner, 500, 50, 1000, 3000)  # before the 12 months: out of the period
        ride_of(other, 2, 1, 3600, 1000)  # another owner's
        section = pace_of(page_of(client, owner, period="12m"))
        assert section is not None
        assert [visible_text(heading) for heading in find_all(section, "h2")] == [""]  # hidden from the eye…
        assert [accessible_text(heading) for heading in find_all(section, "h2", cls="sr-only")] == ["Ritmo"]  # …named for a screen reader
        box, tiles = pace_tiles(section)
        assert tiles == [("28,6", "km/h media"), ("1,4 %", "de subida · 14 m/km"), ("400", "m de subida por hora")]
        assert [tile.attrs["class"] for tile in box.children if isinstance(tile, Node)] == ["card"] * 3, "tiles of Estadísticas"

    def test_a_known_flat_ride_is_zero_climb_not_unknown(self, riders, client, now):
        owner = riders()
        ride_of(owner, 2, 20, 3600, 0)
        _, tiles = pace_tiles(pace_of(page_of(client, owner, period="12m")))
        assert tiles == [("20", "km/h media"), ("0 %", "de subida · 0 m/km"), ("0", "m de subida por hora")]

    def test_tiles_round_as_d30_says(self, riders, client, now):
        """D30: km/h and % with one decimal, m/km and m/h whole, half up (§6.1). The example of §6.1 gives exact figures; these are not."""
        owner = riders()
        ride_of(owner, 2, 30, 4320, 430)
        ride_of(owner, 3, 30, 4320, 440)
        # 60 km in 8.640 s with 870 m: 25 km/h, 1,45 % (14,5 m/km) and 362,5 m/h. Each climb figure falls on a half: half up,
        # neither down nor to the even figure (1,4 %, 14 m/km, 362).
        _, tiles = pace_tiles(pace_of(page_of(client, owner, period="12m")))
        assert tiles == [("25", "km/h media"), ("1,5 %", "de subida · 15 m/km"), ("363", "m de subida por hora")]

    def test_pace_card_appears_only_with_qualifying_rides(self, riders, client, now):
        timed, untimed = riders(), riders()
        for owner, seconds in ((timed, 1800), (untimed, None)):
            ride_of(owner, 2, 10, seconds)
            ride_of(owner, 3, 90, None if seconds is None else 10800)
        assert ("28,6", "km/h media") in pace_tiles(pace_of(page_of(client, timed, period="12m")))[1]
        html = page_of(client, untimed, period="12m")
        assert pace_of(html) is None, "the same rides without times: no «Ritmo», neither a «0» nor a «—»"
        for absent in ("km/h", "de subida", "Ritmo"):
            assert absent not in html, absent
        # Nothing at all to compute, not even an elevation: a ride of 0 km in 0 s (no division by zero either).
        nothing = riders()
        ride_of(nothing, 2, 0, 0)
        assert pace_of(page_of(client, nothing, period="12m")) is None

    @pytest.mark.parametrize("count,classes", [(4, "stats four"), (3, "stats"), (2, "stats"), (1, "stats two")])
    def test_the_grid_rule_of_d26(self, count, classes):
        from .templatetags.garage_ui import stats_class
        assert stats_class(count) == classes

    def test_pace_grid_class_follows_the_number_of_cards(self, riders, client, now):
        three, two, one = riders(), riders(), riders()
        example(three)
        ride_of(two, 2, 10, None, 500)  # climb over its distance only
        ride_of(two, 3, None, 1800, 300)  # climb over its time only
        ride_of(one, 2, 10, 1800)  # speed only
        for owner, classes, captions in ((three, "stats", ["km/h media", "de subida · 14 m/km", "m de subida por hora"]),
                                         (two, "stats", ["de subida · 50 m/km", "m de subida por hora"]),
                                         (one, "stats two", ["km/h media"])):
            box, tiles = pace_tiles(pace_of(page_of(client, owner, period="12m")))
            assert box.attrs["class"] == classes, (classes, tiles)
            assert [caption for _, caption in tiles] == captions

    def test_coverage_note_names_only_partial_figures(self, riders, client, now):
        def note(*rides):
            owner = riders()
            for args, kwargs in rides:
                ride_of(owner, *args, **kwargs)
            return pace_note(pace_of(page_of(client, owner, period="12m")))

        full = ((2, 10, 1800, 500), {}), ((3, 90, 10800, 900), {})
        assert note(*full) is None, "every figure from every ride: no note"
        assert note(((2, 10, 1800), {}), ((3, 90, 10800), {}), ((4, 20, None), {})) == "Velocidad media de 2 de 3 salidas."
        # Each partial figure, in the order of the tiles; the complete ones are not named.
        assert note(*full, ((4, 20, None, 300), {})) == "Velocidad media de 2 de 3 salidas; subida por hora en 2."
        assert note(((2, 10, 1800, 500), {}), ((3, 90, 10800), {})) == "% de subida en 1 de 2 salidas; subida por hora en 1."
        assert note(((2, 10, None, 500), {}), ((3, None, 1800, 300), {}), ((4, 20, 3600), {})) == (
            "Velocidad media de 1 de 3 salidas; % de subida en 1; subida por hora en 1.")
        # D1 (P3): left out by their modality, and only those; the coverage counts the rides that do count.
        assert note(*full, ((4, 30, 3600), {"sport": "virtual_ride"})) == "1 salida de rodillo o e-bike (por su modalidad) no cuenta aquí."
        assert note(*full, ((4, 30, 3600), {"sport": "virtual_ride"}), ((5, 40, 3600), {"sport": "e_bike_ride"}), ((6, 10, None, 100), {})) == (
            "Velocidad media de 2 de 3 salidas; subida por hora en 2. 2 salidas de rodillo o e-bike (por su modalidad) no cuentan aquí.")
        assert note(*full, ((4, 30, 3600, 100), {"sport": ""})) is None, "an empty modality counts, and here it has every figure"

    def test_only_rides_left_out_by_their_modality_say_why(self, riders, client, now):
        owner = riders()
        ride_of(owner, 2, 30, 3600, 100, sport="virtual_ride")
        section = pace_of(page_of(client, owner, period="12m"))
        assert section is not None and not find_all(section, "div", cls="stats"), "no figure: no tile"
        assert pace_note(section) == "1 salida de rodillo o e-bike (por su modalidad) no cuenta aquí."

    def test_the_summary_is_shown_unfiltered_and_hidden_filtered(self, riders, client, now):
        owner = riders()
        from .models import Bike
        bike = create_inventory(owner, Bike, name="Carretera")
        example(owner, bike=bike)
        bounds = {"time_zone": "UTC", "started_from": "2026-01-01T00:00", "started_to": "2026-12-01T00:00"}
        html = page_of(client, owner, **bounds)
        assert '<span class="chip-link on" aria-current="page">Personalizado</span>' in html
        assert pace_tiles(pace_of(html))[1][0] == ("28,6", "km/h media") and per_ride_of(html) is not None
        filtered = page_of(client, owner, bike=str(bike.pk), **bounds)
        assert "Filtrado por bici, categoría u objeto" in filtered
        assert pace_of(filtered) is None and per_ride_of(filtered) is None

    def test_sections_follow_the_order_of_d26(self, riders, client, now):
        owner = riders()
        example(owner)
        html = page_of(client, owner, period="12m")
        # Today's tiles, «Ritmo», the chart, «Por salida», then «Por bici», «Material más usado» and the detailed report.
        marks = ["<span>salidas</span>", 'aria-labelledby="pace-title"', 'aria-labelledby="chart-title"', 'aria-labelledby="per-ride-title"',
                 'aria-labelledby="bikes-title"', 'aria-labelledby="items-title"', '<details class="more"']
        places = [html.find(mark) for mark in marks]
        assert -1 not in places and places == sorted(places), dict(zip(marks, places))


class TestPerRide:
    def test_per_ride_table_and_its_links(self, riders, client, now):
        owner = riders()
        longest = ride_of(owner, 5, "152.34", 10800, 500, sport="virtual_ride")  # left out of «Ritmo», never of «Por salida»
        slowest = ride_of(owner, 4, 10, 12000, 900)
        ride_of(owner, 3)  # nothing known: in none of the rows
        html = page_of(client, owner, period="12m")
        section = per_ride_of(html)
        assert section is not None and {"sec", "card"} <= set(section.attrs["class"].split())
        assert [visible_text(heading) for heading in find_all(section, "h2", id="per-ride-title")] == ["Por salida"]
        # km with one decimal also from 100 km on (D30, §6.1), where the tiles of today round to whole km.
        assert table_rows(section) == [["", "Media", "Máxima"], ["Distancia", "81,2 km", "152,3 km"],
                                       ["Tiempo en movimiento", "3 h 10", "3 h 20"], ["Desnivel", "↑ 700 m", "↑ 900 m"]]
        assert "Media de las salidas con el dato; la máxima lleva a su salida." in [visible_text(note) for note in find_all(section, "p", cls="note")]
        links = find_all(section, "a")
        assert [urlsplit(link.attrs["href"]).path for link in links] == [reverse("garage:ride-review", args=[ride.pk]) for ride in (longest, slowest, slowest)]
        assert all(parse_qs(urlsplit(link.attrs["href"]).query) == {"next": [reverse("garage:statistics") + "?period=12m"]} for link in links), links
        assert [accessible_text(link) for link in links] == ["152,3 km · Salida del 11 oct 2026", "3 h 20 · Salida del 12 oct 2026",
                                                             "↑ 900 m · Salida del 12 oct 2026"]
        # Each link of the column «Máxima» takes a finger: 44 px high (garage-047), which a table cell does not give by itself.
        assert all("cell-link" in link.attrs.get("class", "").split() for link in links), links
        declared = contrast.declared(stylesheet(), ".cell-link")
        assert (declared.get("display"), declared.get("min-height")) == ("inline-flex", "44px")
        assert "1 salida de rodillo o e-bike (por su modalidad) no cuenta aquí." in visible_text(pace_of(html))

    def test_the_figures_align_right_and_never_part(self):
        """Spec §6.7: the label at the left, two figures at the right; at 320 px a label may take two lines, a figure not."""
        css = stylesheet()
        figures = contrast.declared(css, ".per-ride :is(th, td):not(:first-child)")
        assert (figures.get("text-align"), figures.get("white-space")) == ("right", "nowrap")
        # The 44 px of a maximum reach into the 8 px of padding of its cell, as `.sec-h > .link` does: a row stays as low as its text.
        assert contrast.declared(css, ".page td").get("padding") == "8px 10px 8px 0"
        assert contrast.declared(css, ".per-ride .cell-link").get("margin-block") == "-8px"

    def test_per_ride_elevation_row_only_with_elevation(self, riders, client, now):
        climbed, flat_unknown = riders(), riders()
        ride_of(climbed, 2, 10, 1800, 500)
        ride_of(climbed, 3, 90, 10800)
        ride_of(flat_unknown, 2, 10, 1800)
        ride_of(flat_unknown, 3, 90, 10800)
        labels = [row[0] for row in table_rows(per_ride_of(page_of(client, climbed, period="12m")))]
        assert labels == ["", "Distancia", "Tiempo en movimiento", "Desnivel"]
        labels = [row[0] for row in table_rows(per_ride_of(page_of(client, flat_unknown, period="12m")))]
        assert labels == ["", "Distancia", "Tiempo en movimiento"], "no ride with elevation: no row, neither «0» nor «—»"

    def test_climb_rounds_to_whole_metres(self, riders, client, now):
        """D30, §6.1: «↑ 640 m», whole metres half up; an average of two rides may fall on half a metre."""
        owner = riders()
        ride_of(owner, 2, 30, 3700, 436)
        ride_of(owner, 3, 30, 3700, 437)
        rows = table_rows(per_ride_of(page_of(client, owner, period="12m")))
        assert rows[3] == ["Desnivel", "↑ 437 m", "↑ 437 m"], rows  # 436,5 on average

    def test_time_is_painted_as_the_sheet_of_its_ride(self, riders, client, now):
        """D30: the time as `duration`, as a ride's own sheet paints it; §6.1: the maximum is painted as the average («igual»).

        One ride is one figure in both columns and on its sheet, also 0,4 s short of the hour: neither column rounds it up alone.
        """
        owner = riders()
        ride = ride_of(owner, 2, 10, "3599.6")
        rows = table_rows(per_ride_of(page_of(client, owner, period="12m")))
        sheet = parse(client.get(reverse("garage:ride-review", args=[ride.pk])).content.decode())
        moving = [visible_text(find_all(tile, "b")[0]) for tile in find_all(sheet, "div")
                  if [visible_text(caption) for caption in find_all(tile, "span")] == ["en movimiento"]]
        assert moving == ["59 min"], moving
        assert rows[2] == ["Tiempo en movimiento", *moving, *moving], rows

    def test_each_row_only_with_its_figure(self, riders, client, now):
        owner = riders()
        ride_of(owner, 2, None, 1800)
        rows = table_rows(per_ride_of(page_of(client, owner, period="12m")))
        assert rows == [["", "Media", "Máxima"], ["Tiempo en movimiento", "30 min", "30 min"]]

    @pytest.mark.parametrize("part", ["pace", "per_ride"])
    def test_without_a_summary_the_partial_paints_nothing(self, part):
        """An item whose usage is not calculated has no summary (statistics(), garage-051 D28): neither part paints anything."""
        assert render_to_string("garage/_ride_summary.html", {"part": part, "summary": None}).strip() == ""

    def test_no_ride_no_section(self, riders, client, now):
        owner = riders()
        html = page_of(client, owner, period="12m")
        assert pace_of(html) is None and per_ride_of(html) is None and "Por salida" not in html
        ride_of(owner, 2, 10, 1800)
        html = page_of(client, owner, period="12m")
        assert pace_of(html) is not None and per_ride_of(html) is not None


class TestPaceBudget:
    """Spec §6.8: the page measured before B2 (N₀ = 29 with the `garage` fixture, «12 meses» and «Todo»), as a ceiling."""

    @pytest.mark.parametrize("period", ["12m", "all"])
    def test_statistics_query_bound(self, garage, client, now, period):
        client.force_login(garage.owner)
        get(client, period=period)
        _, before = get(client, period=period)
        # garage-051 B16 raises it on purpose by one: the weekly goals, read for «Esta semana» in the snapshot of statistics().
        assert before <= 30, before
        from .models import Bike
        for number in range(8):
            bike = create_inventory(garage.owner, Bike, name=f"Más {number}")
            create_inventory(garage.owner, Item, name=f"Otra {number}", category=garage.helmet.category)
            ride_of(garage.owner, number + 1, 10 + number, 1800 + number, 100 + number, bike=bike)
            ride_of(garage.owner, number + 30, 20, 3600, sport="virtual_ride")
        _, after = get(client, period=period)
        assert after == before, (before, after)
