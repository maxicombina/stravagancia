"""garage-032.2: the mobile bike screen and the ride list filtered by bike."""
import re
from decimal import Decimal
from itertools import product
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from test_support import contrast

from .models import Bike, Item, MaintenanceRule, ServiceEvent, ServiceType
from .presentation import STATES
from .services.installations import create_installation
from .services.maintenance import save_maintenance
from .services.ownership import create_inventory
from .services.rides import create_manual_ride
from .services.snoozes import snooze_rule
from .test_html import accessible_text, find_all, parse, visible_text
from .tests_mobile_home import at, days_ago, garage, on_bike  # noqa: F401 (fixture)
from .tests_mobile_stats import example, now, pace_note, pace_of, page_of, pace_tiles, per_ride_of, ride_of, riders, table_rows  # noqa: F401 (fixtures)
from .tests_ui_guards import stylesheet

WRITES = {"INSERT", "UPDATE", "DELETE"}


def page(client, bike):
    with CaptureQueriesContext(connection) as queries:
        response = client.get(reverse("garage:bike-detail", args=[bike.pk]))
    assert response.status_code == 200
    assert not [q for q in queries if q["sql"].lstrip().split()[0].upper() in WRITES]
    return response.content.decode(), len(queries)


class TestBikeScreen:
    def test_page(self, garage, client):
        kind = save_maintenance(garage.owner, ServiceType, name="Lavado")
        save_maintenance(garage.owner, ServiceEvent, bike=garage.road, service_type=kind, performed_at=at(2), amount=Decimal("5"), currency="EUR")
        create_manual_ride(garage.owner, started_at=at(1), bike=garage.road, name="Sin distancia")
        client.force_login(garage.owner)
        html, count = page(client, garage.road)
        assert count <= 34, count  # garage-034: snoozes in the due snapshot; garage-036: the bike's rides for usage between interventions
        assert "<script>" not in html and ' style="' not in html
        for text in ("<h1>Carretera</h1>", "Registrado en Garage", "<b>400</b>", "<b>5</b>", "1 sin distancia: los km son un mínimo.",
                     "Requiere atención", "Cadena 11v", "Revisar", "Km por mes", "Montado ahora", "chain · desde el",
                     "Últimas salidas", "Sin distancia", "Ruta 10", f'href="{reverse("garage:usage-ride-list")}?bike={garage.road.pk}"',
                     "Intervenciones en la bici", "Lavado", "5,00 EUR", f'href="{reverse("garage:service-event-create")}?bike={garage.road.pk}"',
                     "Fotos privadas", "Historial de montajes directos en la bici", 'aria-label="Volver a Garaje"', "<b>16</b>"):
            assert text in html, text
        rides = [row for row in find_all(parse(html), "a", cls="entry compact") if row.attrs["href"].startswith("/garage/rides/")]
        assert len(rides) == 5  # last five rides only
        for absent in ("SECRET", "Pista", "Calas"):
            assert absent not in html, absent

    def test_nested_mount_and_its_wear(self, garage, client):
        create_installation(garage.owner, item=garage.shoes, bike=garage.road, parent_item=None, started_at=at(1), ended_at=None, slot=None)
        client.force_login(garage.owner)
        html, _ = page(client, garage.road)
        assert any("Sobre Zapatillas" in visible_text(row) for row in find_all(parse(html), "a", cls="entry compact nested"))
        assert "Calas" in html and "Vencido" in html and "Calas · sobre Zapatillas" in html
        assert "Cambio de cadena · Carretera" not in html and "Cambio de cadena</span>" in html
        other, _ = page(client, garage.gravel)
        assert "Calas" not in other and "Nada montado" in other

    def test_query_count_is_constant(self, garage, client):
        client.force_login(garage.owner)
        page(client, garage.road)
        _, before = page(client, garage.road)
        for number in range(8):
            item = create_inventory(garage.owner, Item, name=f"Pieza {number}", category=garage.helmet.category)
            create_installation(garage.owner, item=item, bike=garage.road, parent_item=None, started_at=at(5), ended_at=None, slot=f"s{number}")
            save_maintenance(garage.owner, MaintenanceRule, item=item, service_type=save_maintenance(garage.owner, ServiceType, name=f"T{number}"),
                             calendar_days=10, anchor_at=at(30))
            create_manual_ride(garage.owner, started_at=at(2 + number), bike=garage.road, name=f"Extra {number}", distance_m=Decimal(1000))
        html, after = page(client, garage.road)
        assert after == before, (before, after)
        assert "Pieza 7" in html

    def test_retired_parts_and_missing_time(self, garage, client):
        from .services.ownership import retire_inventory
        create_manual_ride(garage.owner, started_at=at(1), bike=garage.road, name="Sin tiempo", distance_m=Decimal(1000))
        retire_inventory(garage.owner, Item, garage.chain.pk, at=at(0))
        client.force_login(garage.owner)
        html, _ = page(client, garage.road)
        assert "Cadena 11v" not in html.split("Km por mes")[0] and "1 sin tiempo en movimiento: las horas son un mínimo." in html

    def test_retired_foreign_and_empty(self, garage, client):
        client.force_login(garage.owner)
        html, _ = page(client, garage.retired)
        assert "Retirada el" in html and "Sin salidas con esta bici." in html and "Aún no hay salidas con esta bici" in html
        foreign = Bike.objects.get(name="SECRET bike")
        assert client.get(reverse("garage:bike-detail", args=[foreign.pk])).status_code == 404


def classes(node):
    return node.attrs.get("class", "").split()


def uses(node):
    return [use.attrs["href"] for use in find_all(node, "use")]


class TestHeaderBadge:
    """Spec F3b, §4.6 and D17: the same badge as on the bike's row in Garaje."""

    def badge(self, client, g, bike):
        client.force_login(g.owner)
        header = find_all(parse(page(client, bike)[0]), "header", cls="bike-hero")[0]
        chips = find_all(header, "span", cls="chip")
        assert len(chips) == 1, chips
        return chips[0]

    def test_counts_with_the_icon_of_the_gravest(self, garage, client):
        on_bike(garage, garage.gravel, "soon")
        on_bike(garage, garage.gravel, "due")
        badge = self.badge(client, garage, garage.gravel)
        assert visible_text(badge) == "2 avisos" and "st-due" in classes(badge)
        assert uses(badge) == ["#i-octagon"] and len(find_all(badge, "svg", aria_hidden="true")) == 1

    def test_the_gravest_is_heard_and_not_seen(self, garage, client):
        on_bike(garage, garage.gravel, "soon")
        on_bike(garage, garage.gravel, "due")
        badge = self.badge(client, garage, garage.gravel)
        assert accessible_text(badge) == "2 avisos, el más grave: Vencido"
        assert "el más grave" not in visible_text(badge)

    def test_takes_icon_and_word_from_states(self, garage, client):
        on_bike(garage, garage.gravel, "soon")
        on_bike(garage, garage.gravel, "review")
        badge = self.badge(client, garage, garage.gravel)
        word, icon = STATES["review"]
        assert "st-review" in classes(badge) and uses(badge) == [f"#i-{icon}"]
        assert accessible_text(badge) == f"2 avisos, el más grave: {word}"

    def test_one_alert_has_nothing_to_be_the_gravest_of(self, garage, client):
        on_bike(garage, garage.gravel, "due")
        badge = self.badge(client, garage, garage.gravel)
        assert visible_text(badge) == "1 aviso" and accessible_text(badge) == "1 aviso: Vencido"

    def test_no_alerts_is_a_neutral_chip(self, garage, client):
        badge = self.badge(client, garage, garage.gravel)
        assert visible_text(badge) == accessible_text(badge) == "Sin avisos"
        assert classes(badge) == ["chip"] and not find_all(badge, "svg")

    def test_a_snoozed_rule_does_not_count(self, garage, client):
        snooze_rule(garage.owner, on_bike(garage, garage.gravel, "due"), calendar_days=3)
        assert visible_text(self.badge(client, garage, garage.gravel)) == "1 aviso pospuesto"  # garage-053 D16: no longer «Sin avisos»

    def test_all_snoozed_is_the_snoozed_chip(self, garage, client):
        """garage-053 D16: nothing needs attention, but something is postponed."""
        snooze_rule(garage.owner, on_bike(garage, garage.gravel, "due"), calendar_days=3)
        badge = self.badge(client, garage, garage.gravel)
        assert visible_text(badge) == accessible_text(badge) == "1 aviso pospuesto"
        assert classes(badge) == ["chip", "st-snoozed"] and uses(badge) == ["#i-clock"]
        assert len(find_all(badge, "svg", aria_hidden="true")) == len(find_all(badge, "svg")) == 1

    def test_two_snoozed_are_plural(self, garage, client):
        snooze_rule(garage.owner, on_bike(garage, garage.gravel, "due"), calendar_days=3)
        snooze_rule(garage.owner, on_bike(garage, garage.gravel, "soon", name="Otra"), calendar_days=3)
        badge = self.badge(client, garage, garage.gravel)
        assert visible_text(badge) == accessible_text(badge) == "2 avisos pospuestos" and "st-snoozed" in classes(badge)

    def test_what_needs_attention_wins_over_what_is_snoozed(self, garage, client):
        snooze_rule(garage.owner, on_bike(garage, garage.gravel, "due"), calendar_days=3)
        on_bike(garage, garage.gravel, "soon", name="Otra")
        badge = self.badge(client, garage, garage.gravel)
        assert visible_text(badge) == "1 aviso" and accessible_text(badge) == "1 aviso: Próximo"
        assert "st-soon" in classes(badge) and "st-snoozed" not in classes(badge)

    @pytest.mark.parametrize("case", ["ahead_of_time", "used_up"])
    def test_a_snooze_that_hides_nothing_is_not_the_snoozed_chip(self, garage, client, case):
        if case == "ahead_of_time":
            snooze_rule(garage.owner, on_bike(garage, garage.gravel, "current"), calendar_days=30)
            expected = "Sin avisos"
        else:
            snooze_rule(garage.owner, on_bike(garage, garage.gravel, "due"), calendar_days=3, at=days_ago(5))
            expected = "1 aviso"
        badge = self.badge(client, garage, garage.gravel)
        assert visible_text(badge) == expected and "st-snoozed" not in classes(badge)

    def test_a_snoozed_piece_inside_a_mounted_piece_counts(self, garage, client):
        create_installation(garage.owner, item=garage.shoes, bike=garage.gravel, parent_item=None, started_at=at(1), ended_at=None, slot=None)
        snooze_rule(garage.owner, MaintenanceRule.objects.get(owner=garage.owner, item=garage.cleats), calendar_days=3)
        assert visible_text(self.badge(client, garage, garage.gravel)) == "1 aviso pospuesto"

    def test_the_snoozed_chip_says_the_same_as_the_row_in_garaje(self, garage, client):
        snooze_rule(garage.owner, on_bike(garage, garage.gravel, "due"), calendar_days=3)
        snooze_rule(garage.owner, on_bike(garage, garage.gravel, "review", name="Otra"), calendar_days=3)
        create_installation(garage.owner, item=garage.shoes, bike=garage.gravel, parent_item=None, started_at=at(1), ended_at=None, slot=None)
        snooze_rule(garage.owner, MaintenanceRule.objects.get(owner=garage.owner, item=garage.cleats), calendar_days=3)
        badge = self.badge(client, garage, garage.gravel)
        section = find_all(parse(client.get(reverse("garage:index")).content.decode()), "section", aria_labelledby="bikes-title")[0]
        row = find_all(section, "a", href=reverse("garage:bike-detail", args=[garage.gravel.pk]))[0]
        other = find_all(row, "span", cls="chip")[0]
        assert accessible_text(badge) == accessible_text(other) == "3 avisos pospuestos"
        assert (classes(badge), uses(badge)) == (classes(other), uses(other))

    def test_no_data_and_calm_rules_do_not_count(self, garage, client):
        on_bike(garage, garage.gravel, "nodata")
        on_bike(garage, garage.gravel, "current")
        assert visible_text(self.badge(client, garage, garage.gravel)) == "Sin avisos"

    def test_a_piece_inside_a_mounted_piece_counts(self, garage, client):
        create_installation(garage.owner, item=garage.shoes, bike=garage.gravel, parent_item=None, started_at=at(1), ended_at=None, slot=None)
        assert accessible_text(self.badge(client, garage, garage.gravel)) == "1 aviso: Vencido"

    def test_it_says_the_same_as_the_row_in_garaje(self, garage, client):
        on_bike(garage, garage.gravel, "soon")
        on_bike(garage, garage.gravel, "due")
        create_installation(garage.owner, item=garage.shoes, bike=garage.gravel, parent_item=None, started_at=at(1), ended_at=None, slot=None)
        badge = self.badge(client, garage, garage.gravel)
        section = find_all(parse(client.get(reverse("garage:index")).content.decode()), "section", aria_labelledby="bikes-title")[0]
        row = find_all(section, "a", href=reverse("garage:bike-detail", args=[garage.gravel.pk]))[0]
        other = find_all(row, "span", cls="chip")[0]
        assert accessible_text(badge) == accessible_text(other) == "3 avisos, el más grave: Vencido"
        assert (classes(badge), uses(badge)) == (classes(other), uses(other))


class TestMountedNow:
    """Spec F3b: the ring of a piece with a rule, with what gives its state without color beside it."""

    def row(self, client, g, item, bike=None):
        client.force_login(g.owner)
        section = find_all(parse(page(client, bike or g.road)[0]), "section", aria_labelledby="mounted-title")[0]
        rows = find_all(section, "a", cls="entry compact", href=reverse("garage:item-detail", args=[item.pk]))
        assert len(rows) == 1, rows
        return rows[0]

    def rule(self, g, item, days_past=None, **amounts):
        amounts = amounts or dict(calendar_days=10, anchor_at=days_ago(days_past))
        return save_maintenance(g.owner, MaintenanceRule, item=item, service_type=save_maintenance(g.owner, ServiceType, name=f"Tipo {days_past}"), **amounts)

    def test_a_due_piece_has_the_ring_with_its_icon(self, garage, client):
        self.rule(garage, garage.chain, days_past=11)
        row = self.row(client, garage, garage.chain)
        rings = find_all(row, "svg", cls="ring")
        assert len(rings) == 1 and rings[0].attrs["aria-hidden"] == "true"
        assert uses(rings[0]) == ["#i-chain"]
        assert not find_all(row, cls="glyph")

    def test_a_due_piece_has_the_state_on_the_row(self, garage, client):
        """Without it the arc would come out violet: var(--c, …) falls back to the primary. The chain also has a rule in review: the gravest decides."""
        self.rule(garage, garage.chain, days_past=11)
        row = self.row(client, garage, garage.chain)
        assert "st-due" in classes(row) and "st-review" not in classes(row)
        assert len(find_all(row, "circle", cls="arc")) == 1

    def test_the_chip_gives_the_state_without_color(self, garage, client):
        self.rule(garage, garage.chain, days_past=11)
        row = self.row(client, garage, garage.chain)
        chips = find_all(row, "span", cls="chip st-due")
        assert len(chips) == 1 and uses(chips[0]) == ["#i-octagon"]
        assert visible_text(chips[0]) == "Vencido" and "Vencido" in accessible_text(row)

    def test_a_piece_without_a_rule_keeps_tile_and_chevron(self, garage, client):
        piece = create_inventory(garage.owner, Item, name="Sillín de prueba", category=garage.helmet.category)
        create_installation(garage.owner, item=piece, bike=garage.road, parent_item=None, started_at=at(5), ended_at=None, slot="saddle")
        row = self.row(client, garage, piece)
        assert not find_all(row, "svg", cls="ring") and not find_all(row, cls="chip")
        assert len(find_all(row, "span", cls="glyph")) == 1 and "#i-chev-right" in uses(row)
        assert not [name for name in classes(row) if name.startswith("st-")]

    def test_past_150_the_row_and_its_chip_deepen_together(self, garage, client):
        self.rule(garage, garage.chain, days_past=16)
        row = self.row(client, garage, garage.chain)
        assert {"st-due", "over-150"} <= set(classes(row))
        assert find_all(row, "span", cls="chip st-due over-150")

    def test_past_200_the_row_and_its_chip_deepen_together(self, garage, client):
        self.rule(garage, garage.chain, days_past=30)
        row = self.row(client, garage, garage.chain)
        assert {"st-due", "over-200"} <= set(classes(row))
        assert find_all(row, "span", cls="chip st-due over-200")

    def test_a_snoozed_piece_is_grey_however_far_it_has_gone(self, garage, client):
        rule = self.rule(garage, garage.helmet, days_past=30)
        create_installation(garage.owner, item=garage.helmet, bike=garage.gravel, parent_item=None, started_at=at(5), ended_at=None, slot=None)
        snooze_rule(garage.owner, rule, calendar_days=3)
        row = self.row(client, garage, garage.helmet, bike=garage.gravel)
        assert "st-snoozed" in classes(row) and not {"st-due", "over-200"} & set(classes(row))
        chip = find_all(row, "span", cls="chip st-snoozed")[0]
        assert uses(chip) == ["#i-clock"] and visible_text(chip) == "Pospuesto"

    def test_a_piece_without_data_has_a_ring_without_arc(self, garage, client):
        piece = create_inventory(garage.owner, Item, name="Pieza sin datos", category=garage.helmet.category)
        create_installation(garage.owner, item=piece, bike=garage.gravel, parent_item=None, started_at=at(5), ended_at=None, slot=None)
        self.rule(garage, piece, calendar_days=1000)
        row = self.row(client, garage, piece, bike=garage.gravel)
        assert "st-nodata" in classes(row) and not find_all(row, "circle", cls="arc")
        assert find_all(row, "svg", cls="ring") and uses(find_all(row, "span", cls="chip st-nodata")[0]) == ["#i-help"]

    def test_a_nested_piece_has_its_ring_too(self, garage, client):
        create_installation(garage.owner, item=garage.shoes, bike=garage.gravel, parent_item=None, started_at=at(1), ended_at=None, slot=None)
        row = self.row(client, garage, garage.cleats, bike=garage.gravel)
        assert {"nested", "st-due"} <= set(classes(row)) and find_all(row, "svg", cls="ring")


class TestSectionsInCards:
    """Spec F3b, §4.3: the same sections, in the same order, in cards."""

    TITLES = ["Registrado en Garage", "Requiere atención", "Km por mes", "Montado ahora", "Últimas salidas", "Intervenciones en la bici", "Fotos privadas",
              "Más acciones"]  # garage-047 F14

    def test_each_section_is_a_card(self, garage, client):
        client.force_login(garage.owner)
        root = parse(page(client, garage.road)[0])
        sections = find_all(root, "section", aria_labelledby=True)
        assert [visible_text(find_all(section, "h2")[0]) for section in sections] == self.TITLES
        for section in sections:
            assert {"card", "panel"} & set(classes(section)), classes(section)

    def test_the_headings_keep_their_order(self, garage, client):
        client.force_login(garage.owner)
        headings = [visible_text(heading) for heading in find_all(parse(page(client, garage.road)[0]), "h2")]
        assert headings == [*self.TITLES, "Historial de montajes directos en la bici"]

    def test_the_photos_of_an_intervention_are_a_card_too(self, garage, client):
        """F4c, its screen: as those of a bike or a piece, and the other sections around them."""
        client.force_login(garage.owner)
        kind = save_maintenance(garage.owner, ServiceType, name="Lavado")
        event = save_maintenance(garage.owner, ServiceEvent, bike=garage.road, service_type=kind, performed_at=at(2))
        html = client.get(reverse("garage:service-event-detail", args=[event.pk])).content.decode()
        section = find_all(parse(html), "section", aria_labelledby="photos-title")[0]
        assert classes(section) == ["sec", "card"]

    def test_the_action_bar_stays_outside_of_them(self, garage, client):
        """Sticky, it only stays in view within its parent: inside a card it would scroll away with it."""
        client.force_login(garage.owner)
        main = find_all(parse(page(client, garage.road)[0]), "main")[0]
        assert [child for child in main.children if not isinstance(child, str) and "actionbar" in classes(child)]


class TestColumns:
    """Spec F4b: from 1000 px the header stays on the left, beside the rest. Only wrappers are added: what is read, and in what order, does not change."""

    def main(self, client, garage):
        client.force_login(garage.owner)
        return find_all(parse(page(client, garage.road)[0]), "main")[0]

    def elements(self, node):
        return [child for child in node.children if not isinstance(child, str)]

    def split(self, client, garage):
        splits = [child for child in self.elements(self.main(client, garage)) if "split" in classes(child)]
        assert len(splits) == 1, splits
        return splits[0]

    def test_the_header_goes_first_on_its_own_and_the_rest_after_it(self, garage, client):
        aside, column = self.elements(self.split(client, garage))
        assert (classes(aside), classes(column)) == (["aside"], ["main-col"])
        assert [element.tag for element in self.elements(aside)] == ["header"]
        assert "bike-hero" in classes(self.elements(aside)[0]) and len(find_all(aside, "h1")) == 1
        assert [visible_text(find_all(section, "h2")[0]) for section in find_all(column, "section", aria_labelledby=True)] == TestSectionsInCards.TITLES

    def test_the_headings_are_read_in_the_same_order_as_before(self, garage, client):
        headings = [(heading.tag, visible_text(heading)) for heading in find_all(self.split(client, garage)) if heading.tag in ("h1", "h2")]
        assert headings == [("h1", "Carretera"), *(("h2", title) for title in TestSectionsInCards.TITLES), ("h2", "Historial de montajes directos en la bici")]

    def test_the_details_close_the_main_column(self, garage, client):
        column = self.elements(self.split(client, garage))[1]
        assert "more" in classes(self.elements(column)[-1]) and self.elements(column)[-1].tag == "details"

    def test_the_action_bar_comes_last_and_out_of_the_columns(self, garage, client):
        """Sticky, it holds within its parent: inside a column it would end with the column, and not with the page."""
        main = self.main(client, garage)
        assert "actionbar" in classes(self.elements(main)[-1])
        assert not find_all(self.split(client, garage), cls="actionbar")


class TestLastRides:
    """As in the mockup and in Salidas: the date of each ride on its tile, for the eye only; its text stays in the line under the name."""

    def rows(self, garage, client):
        client.force_login(garage.owner)
        section = find_all(parse(page(client, garage.road)[0]), "section", aria_labelledby="rides-title")[0]
        rows = find_all(section, "a", cls="entry")
        assert rows
        return rows

    def test_each_ride_has_its_date_on_a_tile(self, garage, client):
        for row in self.rows(garage, client):
            tiles = find_all(row, "span", cls="ride-date", aria_hidden="true")
            assert len(tiles) == 1, row.attrs["href"]
            assert visible_text(find_all(tiles[0], "b")[0]).isdigit()
            assert find_all(row, cls="glyph") == [] and [use for use in find_all(row, "use") if use.attrs["href"] == "#i-route"] == []

    def test_the_date_is_still_heard_from_the_text(self, garage, client):
        for row in self.rows(garage, client):
            assert re.search(r"\b\d{1,2} [a-z]{3} \d{4}\b", accessible_text(row)), accessible_text(row)


class TestRidesByBike:
    def test_filter(self, garage, client):
        client.force_login(garage.owner)
        url = reverse("garage:usage-ride-list")
        html = client.get(url, {"bike": garage.gravel.pk}).content.decode()
        assert "Pista" in html and "Ruta 10" not in html and "Quitar el filtro de Gravel" in html
        assert client.get(url, {"bike": Bike.objects.get(name="SECRET bike").pk}).status_code == 404
        assert client.get(url, {"bike": "not-a-uuid"}).status_code == 404
        assert "Pista" not in client.get(url, {"bike": garage.gravel.pk, "pending": "1"}).content.decode()

    def rides(self, client, **query):
        """The rows of the list of Salidas."""
        html = client.get(reverse("garage:usage-ride-list"), query).content.decode()
        lists = find_all(parse(html), "ul", cls="ride-list")
        assert len(lists) == 1
        return [row for row in lists[0].children if not isinstance(row, str)]

    def test_each_ride_is_a_card_of_its_own(self, garage, client):
        """Spec §4.3 and the #salidas of the mockup. With the link as the whole of it: a margin around a link would be a card that does not answer to a finger."""
        client.force_login(garage.owner)
        rows = self.rides(client)
        assert rows
        for row in rows:
            assert classes(row) == ["card"]
            assert [classes(child) for child in row.children if not isinstance(child, str)] == [["entry"]]

    def test_with_no_rides_what_it_says_is_a_card_too(self, garage, client):
        client.force_login(garage.owner)
        rows = self.rides(client, q="no hay ninguna con este nombre")
        assert [(classes(row), visible_text(row).startswith("Ninguna salida")) for row in rows] == [(["card", "empty"], True)]

    def pills(self, client, **query):
        """The filters of Salidas, in order: (classes, href, what it says)."""
        html = client.get(reverse("garage:usage-ride-list"), query).content.decode()
        navs = find_all(parse(html), "nav", cls="chips")
        assert len(navs) == 1 and navs[0].attrs["aria-label"]
        return [(classes(pill), pill.attrs["href"], visible_text(pill)) for pill in find_all(navs[0], "a")]

    def test_the_filters_are_pills_and_say_the_same(self, garage, client):
        client.force_login(garage.owner)
        all_rides = reverse("garage:usage-ride-list")
        assert self.pills(client) == [(["chip-link"], "?pending=1", "Sólo las que están por revisar")]
        assert self.pills(client, pending="1") == [(["chip-link"], all_rides, "Ver todas")]

    def test_the_filter_of_a_bike_is_the_chosen_pill_and_takes_itself_off(self, garage, client):
        client.force_login(garage.owner)
        all_rides = reverse("garage:usage-ride-list")
        # garage-047 F24: no «Sólo las que están por revisar» with a bike; those rides have none.
        assert self.pills(client, bike=garage.gravel.pk) == [(["chip-link", "on"], all_rides, "Gravel")]
        chosen, other = self.pills(client, bike=garage.gravel.pk, pending="1")
        assert chosen == (["chip-link", "on"], f"{all_rides}?pending=1", "Gravel")
        assert (other[0], other[2]) == (["chip-link"], "Ver todas")
        chip = find_all(parse(client.get(all_rides, {"bike": garage.gravel.pk}).content.decode()), "a", cls="chip-link on")[0]
        assert chip.attrs["aria-label"] == "Quitar el filtro de Gravel"
        assert "aria-current" not in chip.attrs, "it goes to another list: it does not name the page we are on"
        assert uses(chip) == ["#i-bike", "#i-x"]

    def test_pagination_keeps_the_bike(self, garage, client):
        for number in range(21):
            create_manual_ride(garage.owner, started_at=at(30 + number), bike=garage.gravel, name=f"G{number}", distance_m=Decimal(1000))
        client.force_login(garage.owner)
        html = client.get(reverse("garage:usage-ride-list"), {"bike": garage.gravel.pk}).content.decode()
        assert f"bike={garage.gravel.pk}&amp;page=2" in html and "Página 1 de 2" in html


NO_MATCH = "Ninguna salida coincide con estos filtros."
PENDING_HAVE_NO_BIKE = "Las salidas por revisar no tienen bici: quita el filtro de Gravel para verlas."
NO_RIDES = "No hay salidas propias. Las importaciones y las entradas manuales aportarán salidas a esta lista."
ALL_RIDES = "Ver todas"
ONLY_PENDING = "Sólo las que están por revisar"


class Salidas:
    """The list of Salidas as a browser gets to it: its address, what it shows and where its filters lead."""

    def __init__(self, client, url):
        self.client, self.url = client, url
        response = client.get(url)
        assert response.status_code == 200, url
        self.html = response.content.decode()
        self.root = parse(self.html)

    def link(self, text=None):
        """The address of the pill that says `text`; with no `text`, of the chip that takes the bike off."""
        nav = find_all(self.root, "nav", cls="chips")[0]
        found = find_all(nav, "a", cls="chip-link on") if text is None else [pill for pill in find_all(nav, "a") if visible_text(pill) == text]
        assert len(found) == 1, (text, self.url, found)
        return found[0].attrs["href"]

    def asks(self, text=None):
        """What that link asks for, an empty parameter included."""
        return parse_qs(urlsplit(self.link(text)).query, keep_blank_values=True)

    def follow(self, text=None):
        return Salidas(self.client, urljoin(self.url, self.link(text)))

    def paginate(self):
        hrefs = [link.attrs["href"] for link in find_all(find_all(self.root, "nav", cls="pagination")[0], "a")]
        assert len(hrefs) == 1, hrefs
        return Salidas(self.client, urljoin(self.url, hrefs[0]))

    @property
    def filters(self):
        return parse_qs(urlsplit(self.url).query)

    @property
    def names(self):
        return [visible_text(name) for name in find_all(self.root, "span", cls="entry-name")]

    @property
    def message(self):
        """What the list says instead of rows."""
        found = find_all(self.root, "li", cls="card empty")
        assert len(found) == 1, self.names
        return visible_text(found[0])

    @property
    def search(self):
        return find_all(self.root, "input", id="q")[0].attrs.get("value", "")


def rides_address(*suffix):
    return reverse("garage:usage-ride-list") + "".join(suffix)


def salidas(client, **query):
    return Salidas(client, rides_address("?", urlencode(query)))


def without(filters, name):
    return {key: value for key, value in filters.items() if key != name}


def batch(garage, **values):
    """One ride more than a page holds, all named «Lote»."""
    for number in range(21):
        create_manual_ride(garage.owner, started_at=at(30 + number), name=f"Lote {number}", distance_m=Decimal(1000), **values)


class TestFiltersKeepEachOther:
    """Each filter of Salidas changes itself, keeps the others and goes back to the first page."""

    @pytest.mark.parametrize("with_bike,pending,q", product((False, True), (False, True), ("", "Pista")))
    def test_each_link_changes_one_filter_and_keeps_the_rest(self, garage, client, with_bike, pending, q):
        client.force_login(garage.owner)
        asked = {**({"bike": [str(garage.gravel.pk)]} if with_bike else {}), **({"pending": ["1"]} if pending else {}), **({"q": [q]} if q else {})}
        page = salidas(client, **{name: values[0] for name, values in asked.items()})
        if pending:
            assert page.asks(ALL_RIDES) == without(asked, "pending")
        elif with_bike:
            assert ONLY_PENDING not in visible_text(find_all(page.root, "nav", cls="chips")[0])  # garage-047 F24
        else:
            assert page.asks(ONLY_PENDING) == {**asked, "pending": ["1"]}
        if with_bike:
            assert page.asks() == without(asked, "bike")
        else:
            assert not find_all(page.root, "a", cls="chip-link on")

    def test_only_pending_keeps_the_search(self, garage, client):
        client.force_login(garage.owner)
        target = salidas(client, q="bici").follow(ONLY_PENDING)
        assert target.filters == {"q": ["bici"], "pending": ["1"]}
        assert target.names == ["Sin bici"] and target.search == "bici"

    def test_pending_by_address_keeps_the_bike_and_the_search(self, garage, client):
        # garage-047 F24: no pill leads there from a bike any more; an old address still does, and says why it is empty.
        client.force_login(garage.owner)
        target = salidas(client, bike=garage.gravel.pk, q="Pista", pending="1")
        assert target.names == [] and target.message == PENDING_HAVE_NO_BIKE and target.search == "Pista"
        assert target.asks(ALL_RIDES) == {"bike": [str(garage.gravel.pk)], "q": ["Pista"]}

    def test_see_all_drops_pending_and_keeps_the_bike_and_the_search(self, garage, client):
        client.force_login(garage.owner)
        target = salidas(client, bike=garage.gravel.pk, pending="1", q="Pista").follow(ALL_RIDES)
        assert target.filters == {"bike": [str(garage.gravel.pk)], "q": ["Pista"]}
        assert target.names == ["Pista"] and target.search == "Pista"

    def test_see_all_keeps_the_search_with_no_bike(self, garage, client):
        client.force_login(garage.owner)
        target = salidas(client, pending="1", q="Pista").follow(ALL_RIDES)
        assert target.filters == {"q": ["Pista"]} and target.names == ["Pista"]

    def test_the_chip_drops_the_bike_and_keeps_the_search(self, garage, client):
        create_manual_ride(garage.owner, started_at=at(5), bike=garage.gravel, name="Ruta de grava", distance_m=Decimal(1000))
        client.force_login(garage.owner)
        page = salidas(client, bike=garage.gravel.pk, q="Ruta")
        assert page.names == ["Ruta de grava"]
        target = page.follow()
        assert target.filters == {"q": ["Ruta"]} and target.search == "Ruta"
        assert set(target.names) == {"Ruta de grava", "Ruta 10", "Ruta 50", "Ruta 100", "Ruta 150"}

    def test_the_chip_keeps_pending_and_the_search(self, garage, client):
        client.force_login(garage.owner)
        target = salidas(client, bike=garage.gravel.pk, pending="1", q="bici").follow()
        assert target.filters == {"pending": ["1"], "q": ["bici"]} and target.names == ["Sin bici"]

    def test_from_pending_with_a_bike_to_the_bike_and_back(self, garage, client):
        # garage-047 F24: the way in is an address (no pill offers it); the ways out are the same as before.
        client.force_login(garage.owner)
        pending = salidas(client, bike=garage.gravel.pk, pending="1")
        assert pending.names == [] and pending.message == PENDING_HAVE_NO_BIKE
        assert pending.follow().names == ["Sin bici"]
        everything_of_the_bike = pending.follow(ALL_RIDES)
        assert everything_of_the_bike.url == rides_address("?bike=", str(garage.gravel.pk)) and everything_of_the_bike.names == ["Pista"]
        everything = everything_of_the_bike.follow()
        assert everything.url == rides_address()
        assert {"Pista", "Ruta 10", "Sin bici"} <= set(everything.names)

    @pytest.mark.parametrize("address", ["", "?q=", "?q=%20%20", "?page=1", "?pending=0"])
    def test_with_no_bike_and_no_search_they_are_the_plain_links(self, garage, client, address):
        client.force_login(garage.owner)
        assert Salidas(client, rides_address(address)).link(ONLY_PENDING) == "?pending=1"

    @pytest.mark.parametrize("address", ["?pending=1", "?pending=1&q=", "?pending=1&q=%20", "?pending=1&page=1"])
    def test_with_no_bike_and_no_search_see_all_is_the_bare_list(self, garage, client, address):
        client.force_login(garage.owner)
        assert Salidas(client, rides_address(address)).link(ALL_RIDES) == rides_address()

    @pytest.mark.parametrize("search", ["", "&q=", "&q=%20%20"])
    def test_the_chip_of_the_only_filter_is_the_bare_list(self, garage, client, search):
        client.force_login(garage.owner)
        assert Salidas(client, rides_address(f"?bike={garage.gravel.pk}", search)).link() == rides_address()


class TestFiltersGoBackToTheFirstPage:
    def test_only_pending_and_the_chip_leave_the_page_behind(self, garage, client):
        batch(garage, bike=garage.gravel)
        client.force_login(garage.owner)
        page = salidas(client, bike=garage.gravel.pk, q="Lote", page="2")
        assert "Página 2 de 2" in page.html
        assert "page" not in page.asks()
        first = page.follow()
        assert first.filters == {"q": ["Lote"]} and "Página 1 de 2" in first.html
        # garage-047 F24: «Sólo las que están por revisar» is only offered with no bike, and leaves the page behind there.
        assert "page" not in first.paginate().asks(ONLY_PENDING)

    def test_see_all_leaves_the_page_behind(self, garage, client):
        batch(garage)
        client.force_login(garage.owner)
        page = salidas(client, pending="1", q="Lote", page="2")
        assert "Página 2 de 2" in page.html and "page" not in page.asks(ALL_RIDES)
        first = page.follow(ALL_RIDES)
        assert first.filters == {"q": ["Lote"]} and "Página 1 de 2" in first.html

    def test_a_page_past_the_end_is_not_carried_either(self, garage, client):
        client.force_login(garage.owner)
        page = salidas(client, bike=garage.gravel.pk, page="99")
        assert page.link() == rides_address()
        assert "page" not in salidas(client, page="99").asks(ONLY_PENDING)  # garage-047 F24: that pill only without a bike

    @pytest.mark.parametrize("on_bike,pending", [(True, False), (False, True)])
    def test_pagination_keeps_every_filter(self, garage, client, on_bike, pending):
        batch(garage, **({"bike": garage.gravel} if on_bike else {}))
        client.force_login(garage.owner)
        asked = {"q": "Lote", **({"bike": str(garage.gravel.pk)} if on_bike else {}), **({"pending": "1"} if pending else {})}
        next_page = salidas(client, **asked).paginate()
        assert next_page.filters == {**{name: [value] for name, value in asked.items()}, "page": ["2"]}
        assert "Página 2 de 2" in next_page.html and next_page.search == "Lote"
        assert next_page.paginate().filters["page"] == ["1"]


class TestFiltersAndAwkwardSearches:
    @pytest.mark.parametrize("search", ["Café & cañas", "a&b=c", "#1", "1+1", "dos  espacios", "ñandú", 'dijo "hola"', "d'Aro", "a%20b", "<b>", "100%", "a&amp;b", "0"])
    def test_a_search_reaches_every_link_intact(self, garage, client, search):
        name = f"Antes {search} después"
        create_manual_ride(garage.owner, started_at=at(2), name=name, distance_m=Decimal(1000))
        name = " ".join(name.split())  # the rows are read as the page shows them: runs of spaces collapse
        create_manual_ride(garage.owner, started_at=at(5), bike=garage.gravel, name=f"Grava {search}", distance_m=Decimal(1000))
        client.force_login(garage.owner)
        pending = salidas(client, q=search).follow(ONLY_PENDING)
        assert pending.search == search and pending.names == [name] and pending.filters["q"] == [search]
        everything = pending.follow(ALL_RIDES)
        assert everything.search == search and name in everything.names and everything.filters == {"q": [search]}
        other_bikes = salidas(client, bike=garage.gravel.pk, q=search).follow()
        assert other_bikes.search == search and name in other_bikes.names and other_bikes.filters == {"q": [search]}

    @pytest.mark.parametrize("search", ["", " ", "  \t  "])
    def test_an_empty_search_is_no_parameter(self, garage, client, search):
        client.force_login(garage.owner)
        page = salidas(client, bike=garage.gravel.pk, q=search)
        assert "q" not in salidas(client, q=search).asks(ONLY_PENDING) and "q" not in page.asks()  # garage-047 F24: that pill only without a bike
        assert "q" not in salidas(client, bike=garage.gravel.pk, pending="1", q=search).asks(ALL_RIDES)

    def test_a_search_is_read_as_the_list_reads_it(self, garage, client):
        client.force_login(garage.owner)
        assert salidas(client, q="  Pista  ").asks(ONLY_PENDING)["q"] == ["Pista"]
        assert salidas(client, q="x" * 250).asks(ONLY_PENDING)["q"] == ["x" * 200]

    def test_the_ampersands_of_a_link_are_escaped_in_the_page(self, garage, client):
        client.force_login(garage.owner)
        page = salidas(client, bike=garage.gravel.pk, pending="1", q='a&b" onmouseover="x')
        nav = re.search(r'<nav class="chips".*?</nav>', page.html, re.DOTALL).group()
        hrefs = re.findall(r'<a [^>]*?href="([^"]*)"', nav)
        assert len(hrefs) == 2
        assert all("&amp;" in href and not re.search(r"&(?!amp;)", href) for href in hrefs), hrefs
        links = find_all(find_all(page.root, "nav", cls="chips")[0], "a")
        assert not any("onmouseover" in link.attrs for link in links)
        assert page.asks()["q"] == ['a&b" onmouseover="x']

    @pytest.mark.parametrize("extra", [{}, {"pending": "1"}, {"q": "Pista"}, {"pending": "1", "q": "Pista"}])
    def test_a_bike_that_is_not_yours_or_no_bike_at_all_is_still_a_404(self, garage, client, extra):
        client.force_login(garage.owner)
        foreign = Bike.objects.get(name="SECRET bike").pk
        for bike in (foreign, "not-a-uuid", ""):
            assert client.get(rides_address(), {"bike": bike, **extra}).status_code == 404, bike


class TestApplyingAFilterAgain:
    def test_going_there_and_back_leaves_the_same_address(self, garage, client):
        client.force_login(garage.owner)
        start = salidas(client, q="Pista")  # garage-047 F24: «Sólo las que están por revisar» is only offered with no bike
        pending = start.follow(ONLY_PENDING)
        back = pending.follow(ALL_RIDES)
        again = back.follow(ONLY_PENDING)
        assert again.url == pending.url
        assert back.follow(ONLY_PENDING).follow(ALL_RIDES).url == back.url

    def test_a_parameter_given_twice_comes_out_once(self, garage, client):
        client.force_login(garage.owner)
        bike = str(garage.gravel.pk)
        page = Salidas(client, rides_address(f"?bike={bike}&bike={bike}&q=Pista&q=Pista"))
        assert page.asks() == {"q": ["Pista"]}
        searched = Salidas(client, rides_address("?q=Pista&q=Pista"))  # garage-047 F24: that pill only without a bike
        assert searched.asks(ONLY_PENDING) == {"q": ["Pista"], "pending": ["1"]}
        pending = Salidas(client, rides_address(f"?pending=1&pending=1&bike={bike}"))
        assert pending.asks(ALL_RIDES) == {"bike": [bike]}
        assert pending.asks() == {"pending": ["1"]}


class TestAListWithNoRows:
    @pytest.mark.parametrize("filters", [{"q": "nada"}, {"pending": "1"}, {"q": "nada", "pending": "1"}])
    def test_with_a_filter_it_says_nothing_matches(self, garage, client, filters):
        client.force_login(garage.other)
        page = salidas(client, **filters)
        assert page.names == [] and page.message == NO_MATCH and NO_RIDES not in page.html

    def test_a_bike_with_no_rides_is_a_filter_too(self, garage, client):
        client.force_login(garage.owner)
        page = salidas(client, bike=garage.retired.pk)
        assert page.names == [] and page.message == NO_MATCH and NO_RIDES not in page.html

    def test_a_bike_and_pending_can_never_match_and_it_says_so(self, garage, client):
        client.force_login(garage.owner)
        page = salidas(client, bike=garage.road.pk, pending="1")
        # garage-047 F24: it says why, and where they are.
        assert page.names == [] and page.message == "Las salidas por revisar no tienen bici: quita el filtro de Carretera para verlas."

    @pytest.mark.parametrize("address", ["", "?q=", "?q=%20", "?pending=0", "?page=5"])
    def test_without_a_filter_it_says_what_it_always_said(self, garage, client, address):
        client.force_login(garage.other)
        page = Salidas(client, rides_address(address))
        assert page.names == [] and page.message == NO_RIDES and NO_MATCH not in page.html

    def test_with_rows_it_says_neither(self, garage, client):
        client.force_login(garage.owner)
        page = salidas(client, bike=garage.gravel.pk)
        assert page.names == ["Pista"] and NO_MATCH not in page.html and NO_RIDES not in page.html


class TestRetireInSight:
    """garage-047 F14 (D17): a bike gets the card «Más acciones» of a piece, with «Retirar» or «Reactivar», out of «Detalles»."""

    @staticmethod
    def card_and_details(html):
        root = parse(html)
        cards = [section for section in find_all(root, "section", cls="sec card")
                 if find_all(section, "h2") and visible_text(find_all(section, "h2")[0]) == "Más acciones"]
        folds = [fold for fold in find_all(root, "details", cls="more") if visible_text(find_all(fold, "summary")[0]).startswith("Detalles")]
        assert len(cards) == 1 and len(folds) == 1, (cards, folds)
        return root, cards[0], folds[0]

    def test_retire_is_visible_without_opening_details(self, garage, client):
        client.force_login(garage.owner)
        root, card, details = self.card_and_details(page(client, garage.road)[0])
        href = reverse("garage:bike-retire", args=[garage.road.pk])
        assert [visible_text(link) for link in find_all(card, "a") if link.attrs.get("href") == href] == ["Retirar"]
        assert [link for link in find_all(root, "a") if link.attrs.get("href") == href] == [link for link in find_all(card, "a")]
        assert not [link for link in find_all(details, "a") if link.attrs.get("href") == href]

    def test_a_retired_bike_reactivates_from_the_card(self, garage, client):
        client.force_login(garage.owner)
        root, card, details = self.card_and_details(page(client, garage.retired)[0])
        action = reverse("garage:bike-reactivate", args=[garage.retired.pk])
        forms = [form for form in find_all(root, "form") if form.attrs.get("action") == action]
        assert len(forms) == 1 and forms[0].attrs.get("method") == "post"
        assert [form for form in find_all(card, "form")] == forms and not find_all(details, "form")
        assert [visible_text(button) for button in find_all(forms[0], "button")] == ["Reactivar"]
        assert not [link for link in find_all(root, "a") if link.attrs.get("href") == reverse("garage:bike-retire", args=[garage.retired.pk])]

    def test_the_details_keep_their_data_list_and_no_row_of_actions(self, garage, client):
        # What spaces their blocks now (tests_ui_guards): a data list right inside, and no `.actions` row left there.
        client.force_login(garage.owner)
        for bike in (garage.road, garage.retired):
            _, _, details = self.card_and_details(page(client, bike)[0])
            direct = [child for child in details.children if not isinstance(child, str)]
            assert [child.tag for child in direct].count("dl") == 1
            assert not [child for child in direct if "actions" in classes(child)]


# garage-051 B3: «Ritmo» and «Medias, máximos y sensores» on the bike's sheet (spec D1, D26, D28, §6.7) -----------------

def sheet_pace(html):
    """The «Ritmo» group of a sheet, or None: under the tiles of its card, named by a hidden h3 (the h2 are the cards')."""
    groups = [group for group in find_all(parse(html), "div", cls="sec") if find_all(group, "h3", id="pace-title")]
    assert len(groups) <= 1, groups
    return groups[0] if groups else None


def sheet(client, owner, bike):
    client.force_login(owner)
    return page(client, bike)[0]


def sheet_details(html):
    """The fold «Medias, máximos y sensores» of a sheet, or None."""
    folds = [fold for fold in find_all(parse(html), "details", cls="more")
             if visible_text(find_all(fold, "summary")[0]) == "Medias, máximos y sensores"]
    assert len(folds) <= 1, folds
    return folds[0] if folds else None


def assert_the_note_stands_apart_from_the_table(details):
    """In the fold, the note «Media de las salidas…» stands as far from the table «Por salida» as in Estadísticas.

    There the gap of the card's grid parts them; a fold is no grid, and the note touched the table (0 px, CDP, 320 and 390 px).
    """
    children = [child for child in details.children if not isinstance(child, str)]
    assert [child.tag for child in children] == ["summary", "h3", "table", "p"], children
    table, note = children[2], children[3]
    assert "per-ride" in table.attrs.get("class", "").split() and "note" in note.attrs.get("class", "").split()
    assert visible_text(note) == "Media de las salidas con el dato; la máxima lleva a su salida."
    css = stylesheet()
    gap = contrast.declared(css, ".page .card").get("gap")
    assert gap == "var(--s3)", "the distance of Estadísticas"
    assert contrast.declared(css, "details.more > .per-ride + .note").get("margin-top") == gap


class TestPaceOnTheBike:
    def test_bike_pace_and_details_count_only_its_rides(self, riders, client, now):
        from .models import Ride
        owner, other = riders(), riders()
        road, gravel = create_inventory(owner, Bike, name="Carretera"), create_inventory(owner, Bike, name="Gravel")
        longest = example(owner, bike=road)[1]  # spec §6.1: 100 km in 3,5 h with 1.400 m
        ride_of(owner, 4, 50, 1000, 3000, bike=gravel)  # another bike of the owner
        ride_of(owner, 5, 200, 3600, 2000)  # a ride without a bike
        ride_of(owner, -3, 300, 3600, 5000, bike=road)  # still to come: neither on the tiles nor here
        Ride.objects.create(owner=owner, started_at=None, bike=road, distance_m=Decimal(400000), moving_time_s=Decimal(3600))  # no start
        ride_of(other, 2, 1, 3600, 1000, bike=create_inventory(other, Bike, name="Ajena"))
        html = sheet(client, owner, road)
        assert '<b>2</b><span>salidas</span>' in html, "the tiles of today count the same two rides"
        group = sheet_pace(html)
        assert group is not None
        assert [accessible_text(heading) for heading in find_all(group, "h3", cls="sr-only")] == ["Ritmo"]
        box, tiles = pace_tiles(group)
        assert tiles == [("28,6", "km/h media"), ("1,4 %", "de subida · 14 m/km"), ("400", "m de subida por hora")]
        assert classes(box) == ["stats"] and all(classes(tile) == [] for tile in box.children if not isinstance(tile, str)), "no `.card` on a sheet (D26)"
        assert pace_note(group) is None, "both rides give every figure"
        details = sheet_details(html)
        assert details is not None
        assert table_rows(details) == [["", "Media", "Máxima"], ["Distancia", "50 km", "90 km"],
                                       ["Tiempo en movimiento", "1 h 45", "3 h 00"], ["Desnivel", "↑ 700 m", "↑ 900 m"]]
        links = find_all(details, "a")
        assert [urlsplit(link.attrs["href"]).path for link in links] == [reverse("garage:ride-review", args=[longest.pk])] * 3
        assert all(parse_qs(urlsplit(link.attrs["href"]).query) == {"next": [reverse("garage:bike-detail", args=[road.pk])]} for link in links), links

    def test_the_coverage_counts_the_rides_of_the_tiles(self, riders, client, now):
        """One source: the rides the tiles count are those «Ritmo» and «Por salida» count (spec B3, risks)."""
        owner = riders()
        bike = create_inventory(owner, Bike, name="Carretera")
        example(owner, bike=bike)
        ride_of(owner, 4, 20, None, bike=bike)  # without a moving time
        html = sheet(client, owner, bike)
        assert '<b>3</b><span>salidas</span>' in html and "1 sin tiempo en movimiento: las horas son un mínimo." in html
        assert pace_note(sheet_pace(html)) == "Velocidad media de 2 de 3 salidas; % de subida en 2; subida por hora en 2."
        assert table_rows(sheet_details(html))[1] == ["Distancia", "40 km", "90 km"]  # 120 km in 3 rides

    def test_the_sheet_gives_the_figures_of_statistics_for_the_same_rides(self, riders, client, now):
        owner = riders()
        bike = create_inventory(owner, Bike, name="Carretera")
        example(owner, bike=bike)
        ride_of(owner, 4, 30, 3600, 100, sport="virtual_ride", bike=bike)
        ride_of(owner, 5, 20, None, bike=bike)
        ride_of(owner, 6, bike=bike)
        html = sheet(client, owner, bike)
        report = page_of(client, owner, period="all")
        assert pace_tiles(sheet_pace(html))[1] == pace_tiles(pace_of(report))[1]
        assert pace_note(sheet_pace(html)) == pace_note(pace_of(report)) == (
            "Velocidad media de 2 de 4 salidas; % de subida en 2; subida por hora en 2. 1 salida de rodillo o e-bike (por su modalidad) no cuenta aquí.")
        assert table_rows(sheet_details(html)) == table_rows(per_ride_of(report))

    def test_a_virtual_only_bike_has_no_pace_and_says_why(self, riders, client, now):
        owner = riders()
        trainer = create_inventory(owner, Bike, name="Rodillo")
        ride_of(owner, 2, 30, 3600, 100, sport="virtual_ride", bike=trainer)
        ride_of(owner, 3, 40, 5400, 300, sport="virtual_ride", bike=trainer)
        html = sheet(client, owner, trainer)
        group = sheet_pace(html)
        assert group is not None and not find_all(group, "div", cls="stats"), "no figure of «Ritmo»: no tile"
        assert "km/h media" not in html and "de subida ·" not in html
        assert pace_note(group) == "2 salidas de rodillo o e-bike (por su modalidad) no cuentan aquí."
        details = sheet_details(html)
        assert details is not None, "«Por salida» counts every modality (D1)"
        assert table_rows(details)[1] == ["Distancia", "35 km", "40 km"]

    def test_bike_details_are_folded(self, riders, client, now):
        owner = riders()
        bike, empty = create_inventory(owner, Bike, name="Carretera"), create_inventory(owner, Bike, name="Sin salidas")
        example(owner, bike=bike)
        details = sheet_details(sheet(client, owner, bike))
        assert details is not None and "open" not in details.attrs, "closed: the sheet stays short"
        assert [visible_text(heading) for heading in find_all(details, "h3", cls="sub-h")] == ["Por salida"], "the table keeps its name"
        assert find_all(details, "table", cls="per-ride")
        assert "Media de las salidas con el dato; la máxima lleva a su salida." in [visible_text(note) for note in find_all(details, "p", cls="note")]
        html = sheet(client, owner, empty)
        assert sheet_details(html) is None and sheet_pace(html) is None, "no ride: neither «Ritmo» nor the fold, no «0» nor «—»"
        assert "Medias, máximos y sensores" not in html

    def test_inside_the_fold_the_note_stands_apart_from_the_table(self, riders, client, now):
        owner = riders()
        bike = create_inventory(owner, Bike, name="Carretera")
        example(owner, bike=bike)
        details = sheet_details(sheet(client, owner, bike))
        assert details is not None
        assert_the_note_stands_apart_from_the_table(details)

    def test_pace_and_details_follow_the_tiles_in_their_card(self, riders, client, now):
        owner = riders()
        bike = create_inventory(owner, Bike, name="Carretera")
        example(owner, bike=bike)
        html = sheet(client, owner, bike)
        [card] = find_all(parse(html), "section", aria_labelledby="usage-title")
        direct = [child for child in card.children if not isinstance(child, str)]
        assert [child.tag for child in direct] == ["div", "div", "p", "div", "details"], direct
        assert "Salidas con esta bici e inicio conocido." in visible_text(direct[2]), "the note of today names the scope"
        assert find_all(direct[3], "h3", id="pace-title") and direct[4].tag == "details"
