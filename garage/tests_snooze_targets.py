"""garage-053: postpone a bike or a piece, and what it carries, at once.

The service (B2): what needs attention in a bike or a piece and in what is mounted in it,
postponing all of it in one go (all or nothing, one start) and ending it all at once.
The page «Posponer avisos» (B3): the list, the shortcuts, the form and «Dejar de posponer todo».
"""
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from itertools import count

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .models import Bike, Category, Installation, Item, MaintenanceRule, MaintenanceSnooze, ServiceEvent, ServiceType, UsageMaterializationState
from .presentation import ATTENTION, wear
from .services.installations import close_installation, create_installation, transfer_installation
from .services.lifespan import set_lifespan
from .services.maintenance import save_maintenance
from .services.maintenance_due import maintenance_due
from .services.ownership import InventoryNotFound, InventoryWriteError, create_inventory
from .services.parts import ScopeChanged
from .services.home import home_snapshot
from .services.retirement import retire_one
from .services.rides import create_manual_ride
from .services.snoozes import end_target, snooze_rule, snooze_target, target_alerts
from .services.usage import rebuild_usage
from .snooze_forms import target_presets
from .templatetags.garage_ui import item_icon
from .test_html import accessible_text, find_all, parse, row_by_href, visible_text
from .tests_mobile_home import NOW, at, garage  # noqa: F401 (fixture)

UTC = dt_timezone.utc
WRITES = {"INSERT", "UPDATE", "DELETE"}
WEEK = {"calendar_days": 7}
CHANGED = "Lo que avisa ha cambiado desde que abriste la página: revisa la lista y vuelve a posponer."
NOTHING = "Nada que posponer: no hay avisos vencidos, para revisar ni próximos."
AMOUNTS = "Indica cuántos km, horas, salidas, días o metros de desnivel quieres posponer."


@pytest.fixture
def now(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.now", lambda: NOW)
    return NOW


def writes(queries):
    return [q["sql"] for q in queries if q["sql"].lstrip().split()[0].upper() in WRITES]


def kind(garage, name):
    found = ServiceType.objects.filter(owner=garage.owner, name=name).first()
    return found or save_maintenance(garage.owner, ServiceType, name=name)


def bike_rule(garage, bike, name, *, anchor=at(200), **values):
    return save_maintenance(garage.owner, MaintenanceRule, bike=bike, service_type=kind(garage, name), anchor_at=anchor, **values)


def item_rule(garage, item, name, *, anchor=at(200), **values):
    return save_maintenance(garage.owner, MaintenanceRule, item=item, service_type=kind(garage, name), anchor_at=anchor, **values)


def part(garage, name, *, bike=None, parent=None, started=at(100)):
    category = Category.objects.filter(owner=garage.owner, name="Piezas").first() or create_inventory(garage.owner, Category, name="Piezas")
    item = create_inventory(garage.owner, Item, name=name, category=category)
    create_installation(garage.owner, item=item, bike=bike, parent_item=parent, started_at=started, ended_at=None, slot=None)
    return item


def mount_shoes(garage, bike=None, started=at(10)):
    """The shoes, with their cleats inside, mounted on a bike (the road bike by default)."""
    create_installation(garage.owner, item=garage.shoes, bike=bike or garage.road, parent_item=None, started_at=started, ended_at=None, slot=None)


def change_rule(garage):
    return MaintenanceRule.objects.get(owner=garage.owner, item=garage.chain, service_type__name="Cambio de cadena")


def cleats_rule(garage):
    return MaintenanceRule.objects.get(owner=garage.owner, item=garage.cleats)


def ids(alerts):
    return {alert.wear.rule.pk for alert in alerts}


def places(alerts):
    return {alert.wear.rule.pk: alert.place for alert in alerts}


def wear_of(owner, rule, when=NOW):
    return wear(next(due for due in maintenance_due(owner, at=when) if due.rule.pk == rule.pk))


def opened(owner, rule):
    return list(MaintenanceSnooze.objects.filter(owner=owner, rule=rule, ended_at__isnull=True))


def usage_not_calculated(owner):
    UsageMaterializationState.objects.filter(owner=owner).update(initialized_at=None)


def snapshot():
    return set(MaintenanceSnooze.objects.values_list("pk", "started_at", "ended_at"))


class TestWhatItOffers:
    def test_a_bike_offers_what_needs_attention_on_it_and_in_what_it_carries(self, garage):
        check = bike_rule(garage, garage.road, "Revisión general", calendar_days=100)  # 200 days: due
        life = set_lifespan(garage.owner, garage.chain, distance_m=Decimal(300000), start=at(200))  # 400 km of 300: due
        mount_shoes(garage)
        alerts = target_alerts(garage.owner, garage.road, at=NOW)
        assert alerts.target == garage.road and not alerts.retired
        assert places(alerts.offered) == {check.pk: "bici", change_rule(garage).pk: "", life.pk: "", cleats_rule(garage).pk: "sobre Zapatillas"}
        assert len(alerts.offered) == 4
        # The order of the bike screen: the gravest first.
        assert [alert.wear.state for alert in alerts.offered] == ["due", "due", "due", "review"]
        assert set(alerts.shown) == ids(alerts.offered) and len(alerts.shown) == 4

    def test_a_piece_offers_itself_and_its_parts_at_any_depth(self, garage):
        cleats = cleats_rule(garage)
        alerts = target_alerts(garage.owner, garage.shoes, at=NOW)
        assert places(alerts.offered) == {cleats.pk: ""}  # its parent is the piece itself: never «sobre Zapatillas» on its own page
        own = item_rule(garage, garage.shoes, "Suela", calendar_days=30, anchor=at(100))
        bolts = part(garage, "Tornillos", parent=garage.cleats, started=at(100))
        tighten = item_rule(garage, bolts, "Apriete", calendar_days=30, anchor=at(100))
        alerts = target_alerts(garage.owner, garage.shoes, at=NOW)
        assert places(alerts.offered) == {own.pk: "", cleats.pk: "", tighten.pk: "sobre Calas"}
        # A piece does not cover the rules of the bike it is on.
        mount_shoes(garage)
        check = bike_rule(garage, garage.road, "Revisión general", calendar_days=100)
        assert check.pk not in ids(target_alerts(garage.owner, garage.shoes, at=NOW).offered)

    def test_calm_nodata_and_retired_are_not_offered(self, garage):
        pedals = part(garage, "Pedales", bike=garage.road)
        item_rule(garage, pedals, "Engrase", calendar_days=365, anchor=at(10))  # up to date
        saddle = part(garage, "Sillín", bike=garage.road)
        item_rule(garage, saddle, "Ajuste", calendar_days=365, anchor=None)  # no data: nothing to count from
        bottle = part(garage, "Bidón", bike=garage.road)
        item_rule(garage, bottle, "Limpieza", calendar_days=10, anchor=at(100))  # due
        # Retired yet still mounted can only be made with the ORM (retiring with the services closes its mounts).
        Item.objects.filter(pk=bottle.pk).update(retired_at=at(5))
        light = part(garage, "Luz trasera", bike=garage.road)
        lamp = item_rule(garage, light, "Batería", calendar_days=10, anchor=at(100))  # due
        retire_one(garage.owner, light, at=NOW + timedelta(days=10))  # a retirement still to come does not count
        alerts = target_alerts(garage.owner, garage.road, at=NOW)
        assert ids(alerts.offered) == {change_rule(garage).pk, lamp.pk}
        assert (alerts.calm, alerts.nodata) == (1, 1)

    def test_an_already_postponed_alert_is_offered_again(self, garage):
        change = change_rule(garage)
        snooze_rule(garage.owner, change, calendar_days=7, at=at(1))
        alerts = target_alerts(garage.owner, garage.road, at=NOW)
        assert ids(alerts.offered) == ids(alerts.postponed) == ids(alerts.snoozed) == {change.pk}
        assert (alerts.offered[0].wear.state, alerts.offered[0].wear.real_state) == ("snoozed", "review")
        assert alerts.latent == () and alerts.inactive == ()

    def test_a_latent_snooze_is_postponed_but_not_offered(self, garage):
        pedals = part(garage, "Pedales", bike=garage.road)
        grease = item_rule(garage, pedals, "Engrase", calendar_days=365, anchor=at(10))  # up to date
        # No ride of the road bike records elevation: no data.
        climb = bike_rule(garage, garage.road, "Revisión de subida", elevation_gain_m=Decimal(10000))
        before = target_alerts(garage.owner, garage.road, at=NOW)
        assert (before.calm, before.nodata) == (1, 1)
        snooze_rule(garage.owner, grease, calendar_days=30, at=at(1))
        snooze_rule(garage.owner, climb, calendar_days=30, at=at(1))
        alerts = target_alerts(garage.owner, garage.road, at=NOW)
        assert not {grease.pk, climb.pk} & ids(alerts.offered)
        assert ids(alerts.postponed) == ids(alerts.latent) == {grease.pk, climb.pk}
        assert alerts.snoozed == () and alerts.inactive == ()
        assert (alerts.calm, alerts.nodata) == (0, 0)  # counted apart: they would not warn

    def test_calm_and_nodata_leave_out_only_the_latent_ones(self, garage):
        """A used-up snooze hides nothing now: its rule still counts as in progress, up to date or without data."""
        pedals = part(garage, "Pedales", bike=garage.road)
        grease = item_rule(garage, pedals, "Engrase", calendar_days=365, anchor=at(10))  # up to date
        tune = bike_rule(garage, garage.road, "Ajuste de cambios", calendar_days=365, anchor=at(10))  # up to date
        climb = bike_rule(garage, garage.road, "Revisión de subida", elevation_gain_m=Decimal(10000))  # no data
        snooze_rule(garage.owner, grease, calendar_days=30, at=at(1))  # active ahead of time: latent
        snooze_rule(garage.owner, tune, calendar_days=1, at=at(5))  # used up by now
        snooze_rule(garage.owner, climb, calendar_days=1, at=at(5))  # used up by now
        alerts = target_alerts(garage.owner, garage.road, at=NOW)
        assert ids(alerts.latent) == {grease.pk} and ids(alerts.inactive) == {tune.pk, climb.pk}
        assert {alert.wear.rule.pk: alert.wear.state for alert in alerts.inactive} == {tune.pk: "current", climb.pk: "nodata"}
        assert (alerts.calm, alerts.nodata) == (1, 1)

    def test_postponed_lists_every_snooze_that_applies(self, garage):
        mount_shoes(garage)
        cleats, change = cleats_rule(garage), change_rule(garage)
        snooze_rule(garage.owner, cleats, calendar_days=1, at=at(5))  # used up by now
        snooze_rule(garage.owner, change, distance_m=Decimal(100000), calendar_days=30, at=at(1))
        check = bike_rule(garage, garage.road, "Revisión general", calendar_days=100)
        released = snooze_rule(garage.owner, check, calendar_days=30, at=at(3))
        save_maintenance(garage.owner, ServiceEvent, bike=garage.road, service_type=check.service_type, performed_at=at(2))
        usage_not_calculated(garage.owner)  # the chain's km since its start: unknown
        alerts = target_alerts(garage.owner, garage.road, at=NOW)
        assert ids(alerts.postponed) == ids(alerts.inactive) == {cleats.pk, change.pk}
        assert {alert.wear.rule.pk: alert.wear.snooze.status for alert in alerts.inactive} == {cleats.pk: "reached", change.pk: "unknown"}
        assert alerts.snoozed == () and alerts.latent == ()
        assert opened(garage.owner, check) == [released]  # still open, but the intervention left it without effect

    def test_usage_pending_only_for_a_piece_that_needs_attention(self, garage):
        mount_shoes(garage)
        assert target_alerts(garage.owner, garage.road, at=NOW).usage_pending is False
        usage_not_calculated(garage.owner)
        assert target_alerts(garage.owner, garage.road, at=NOW).usage_pending is True  # the cleats count their own usage
        bike_rule(garage, garage.gravel, "Revisión gravel", calendar_days=10)
        gravel = target_alerts(garage.owner, garage.gravel, at=NOW)
        assert len(gravel.offered) == 1 and gravel.usage_pending is False  # a bike's rule counts the bike's rides

    def test_usage_pending_ignores_pieces_that_do_not_warn(self, garage):
        check = bike_rule(garage, garage.road, "Revisión general", calendar_days=100)
        usage_not_calculated(garage.owner)  # the chain counts by km: without its usage it has no data, and is not offered
        road = target_alerts(garage.owner, garage.road, at=NOW)
        assert ids(road.offered) == {check.pk} and road.nodata == 1
        assert road.usage_pending is False

    def test_reading_writes_nothing(self, garage):
        mount_shoes(garage)
        snooze_rule(garage.owner, change_rule(garage), calendar_days=7, at=at(1))
        with CaptureQueriesContext(connection) as queries:
            target_alerts(garage.owner, garage.road, at=NOW)
            target_alerts(garage.owner, garage.shoes)
        assert queries.captured_queries and writes(queries) == []


class TestPostpone:
    def test_postpones_each_alert_with_the_same_amounts_and_start(self, garage):
        mount_shoes(garage)
        check = bike_rule(garage, garage.road, "Revisión general", calendar_days=100)
        event = save_maintenance(garage.owner, ServiceEvent, bike=garage.road, service_type=check.service_type, performed_at=at(150))
        pedals = part(garage, "Pedales", bike=garage.road)
        grease = item_rule(garage, pedals, "Engrase", calendar_days=365, anchor=at(10))
        saddle = part(garage, "Sillín", bike=garage.road)
        fit = item_rule(garage, saddle, "Ajuste", calendar_days=365, anchor=None)
        alerts = target_alerts(garage.owner, garage.road, at=NOW)
        assert ids(alerts.offered) == {check.pk, change_rule(garage).pk, cleats_rule(garage).pk}
        created = snooze_target(garage.owner, garage.road, shown=alerts.shown, amounts=WEEK, notes="Antes del viaje", at=NOW)
        assert len(created) == 3 and {snooze.rule_id for snooze in created} == ids(alerts.offered)
        for alert in alerts.offered:
            [row] = opened(garage.owner, alert.wear.rule)
            assert (row.distance_m, row.moving_time_s, row.ride_count, row.calendar_days, row.elevation_gain_m) == (None, None, None, 7, None)
            assert (row.started_at, row.notes) == (NOW, "Antes del viaje")
            due = alert.wear.due
            assert (row.reference_at, row.reference_event_id) == (due.reference_at, due.event.pk if due.event else None)
            assert wear_of(garage.owner, alert.wear.rule, NOW + timedelta(hours=1)).state == "snoozed"
        assert opened(garage.owner, check)[0].reference_event_id == event.pk
        assert not MaintenanceSnooze.objects.filter(rule__in=[grease, fit]).exists()

    def test_one_start_even_if_the_clock_moves(self, garage, monkeypatch):
        mount_shoes(garage)
        ticks = count()
        monkeypatch.setattr("django.utils.timezone.now", lambda: NOW + timedelta(microseconds=next(ticks)))
        shown = target_alerts(garage.owner, garage.road).shown
        created = snooze_target(garage.owner, garage.road, shown=shown, amounts=WEEK)
        assert len(created) == 2
        assert len({snooze.started_at for snooze in created}) == 1
        assert {row.started_at for row in MaintenanceSnooze.objects.filter(owner=garage.owner)} == {created[0].started_at}

    def test_each_tenth_is_each_rules_own(self, garage):
        mount_shoes(garage)
        shown = target_alerts(garage.owner, garage.road, at=NOW).shown
        snooze_target(garage.owner, garage.road, shown=shown, each_tenth=True, at=NOW)
        [chain] = opened(garage.owner, change_rule(garage))
        [cleats] = opened(garage.owner, cleats_rule(garage))
        fields = ("distance_m", "moving_time_s", "ride_count", "calendar_days", "elevation_gain_m")
        assert [getattr(chain, name) for name in fields] == [Decimal(42000), None, None, 30, None]  # 420 km: 42 km, 30 days at most
        assert [getattr(cleats, name) for name in fields] == [None, None, None, 10, None]  # 100 days: 10 days

    @pytest.mark.parametrize("case", ["missing", "extra", "foreign", "empty", "mounted", "unmounted", "intervention"])
    def test_a_changed_list_saves_nothing(self, garage, case):
        bike_rule(garage, garage.road, "Revisión general", calendar_days=100)
        shown = list(target_alerts(garage.owner, garage.road, at=NOW).shown)
        assert len(shown) == 2
        if case == "missing":
            shown = shown[1:]
        elif case == "extra":
            shown.append(cleats_rule(garage).pk)  # own, but outside the bike
        elif case == "foreign":
            shown.append(MaintenanceRule.objects.get(owner=garage.other).pk)
        elif case == "empty":
            shown = []
        elif case == "mounted":
            mount_shoes(garage, started=at(1))  # its cleats are due
        elif case == "unmounted":
            close_installation(garage.owner, Installation.objects.get(item=garage.chain, ended_at__isnull=True).pk, at=at(1))
        elif case == "intervention":
            save_maintenance(garage.owner, ServiceEvent, item=garage.chain, service_type=change_rule(garage).service_type, performed_at=at(1))
        before = snapshot()
        with pytest.raises(ScopeChanged) as error:
            snooze_target(garage.owner, garage.road, shown=shown, amounts=WEEK, at=NOW)
        assert error.value.messages == [CHANGED]
        assert snapshot() == before

    def test_a_list_that_emptied_is_a_change_not_nothing_to_postpone(self, garage):
        shown = target_alerts(garage.owner, garage.road, at=NOW).shown
        assert len(shown) == 1  # the chain
        save_maintenance(garage.owner, ServiceEvent, item=garage.chain, service_type=change_rule(garage).service_type, performed_at=at(1))
        with pytest.raises(ScopeChanged) as error:
            snooze_target(garage.owner, garage.road, shown=shown, amounts=WEEK, at=NOW)
        assert error.value.messages == [CHANGED]
        assert not MaintenanceSnooze.objects.exists()

    def test_duplicates_in_the_list_do_not_matter(self, garage):
        mount_shoes(garage)
        shown = target_alerts(garage.owner, garage.road, at=NOW).shown
        created = snooze_target(garage.owner, garage.road, shown=[*shown, *shown, shown[0]], amounts=WEEK, at=NOW)
        assert len(created) == 2
        assert all(len(opened(garage.owner, rule)) == 1 for rule in (change_rule(garage), cleats_rule(garage)))

    def test_nothing_to_postpone(self, garage):
        bike_rule(garage, garage.gravel, "Revisión gravel", calendar_days=365, anchor=at(10))  # up to date
        for values in ({"amounts": WEEK}, {"each_tenth": True}):
            with CaptureQueriesContext(connection) as queries, pytest.raises(InventoryWriteError) as error:
                snooze_target(garage.owner, garage.gravel, shown=[], at=NOW, **values)
            assert error.value.messages == [NOTHING]
            assert writes(queries) == []
        assert not MaintenanceSnooze.objects.exists()

    @pytest.mark.parametrize("values", [{}, {"amounts": None}, {"amounts": {}}, {"amounts": {"calendar_days": None, "distance_m": None}},
                                        {"amounts": WEEK, "each_tenth": True}, {"amounts": {"calendar_days": None}, "each_tenth": False}])
    def test_amounts_are_required(self, garage, values):
        shown = target_alerts(garage.owner, garage.road, at=NOW).shown
        with CaptureQueriesContext(connection) as queries, pytest.raises(InventoryWriteError) as error:
            snooze_target(garage.owner, garage.road, shown=shown, at=NOW, **values)
        assert error.value.messages == [AMOUNTS]
        assert queries.captured_queries == []  # before taking the owner lock
        assert not MaintenanceSnooze.objects.exists()

    def test_an_unknown_amount_is_a_programming_error(self, garage):
        shown = target_alerts(garage.owner, garage.gravel, at=NOW).shown
        with CaptureQueriesContext(connection) as queries, pytest.raises(TypeError):
            snooze_target(garage.owner, garage.gravel, shown=shown, amounts={"distance_km": Decimal(5)}, at=NOW)  # the form's field, not the amount
        assert queries.captured_queries == []

    @pytest.mark.parametrize("failing,label", [("change", "Cambio de cadena"), ("life", "Vida útil")])
    def test_all_or_nothing(self, garage, failing, label):
        mount_shoes(garage)
        life = set_lifespan(garage.owner, garage.chain, distance_m=Decimal(300000), start=at(200))
        rule = change_rule(garage) if failing == "change" else life
        due = next(due for due in maintenance_due(garage.owner, at=NOW) if due.rule.pk == rule.pk)
        # A record that ends after now (only the ORM makes one): no new snooze of that rule may start before its end.
        MaintenanceSnooze.objects.create(owner=garage.owner, rule=rule, started_at=at(2), ended_at=NOW + timedelta(days=1),
                                         reference_at=due.reference_at, reference_event_id=None, calendar_days=30)
        alerts = target_alerts(garage.owner, garage.road, at=NOW)
        assert len(alerts.offered) == 3 and alerts.offered[-1].wear.rule.pk == rule.pk  # the others would be saved first
        before = snapshot()
        with pytest.raises(InventoryWriteError) as error:
            snooze_target(garage.owner, garage.road, shown=alerts.shown, amounts=WEEK, at=NOW)
        assert not isinstance(error.value, ScopeChanged)
        [message] = error.value.messages
        assert message.startswith(f"Cadena 11v · {label}: ") and "Ya hay un aplazamiento posterior" in message
        assert snapshot() == before

    def test_double_submit_is_harmless(self, garage):
        mount_shoes(garage)
        shown = target_alerts(garage.owner, garage.road, at=NOW).shown
        first = snooze_target(garage.owner, garage.road, shown=shown, amounts=WEEK, at=NOW)
        second = {snooze.rule_id: snooze for snooze in snooze_target(garage.owner, garage.road, shown=shown, amounts=WEEK, at=NOW)}
        assert len(first) == len(second) == 2
        for old in first:
            old.refresh_from_db()
            new = second[old.rule_id]
            assert old.ended_at == new.started_at == NOW
            assert opened(garage.owner, new.rule) == [new]

    def test_it_replaces_a_used_up_or_an_individual_snooze(self, garage):
        mount_shoes(garage)
        pedals = part(garage, "Pedales", bike=garage.road)
        grease = item_rule(garage, pedals, "Engrase", calendar_days=365, anchor=at(10))
        used = snooze_rule(garage.owner, cleats_rule(garage), calendar_days=1, at=at(5))
        single = snooze_rule(garage.owner, change_rule(garage), calendar_days=30, at=at(1))
        ahead = snooze_rule(garage.owner, grease, calendar_days=30, at=at(1))
        alerts = target_alerts(garage.owner, garage.road, at=NOW)
        assert ids(alerts.offered) == {cleats_rule(garage).pk, change_rule(garage).pk}
        snooze_target(garage.owner, garage.road, shown=alerts.shown, amounts={"distance_m": Decimal(50000), "calendar_days": 7}, at=NOW)
        for old in (used, single):
            old.refresh_from_db()
            assert old.ended_at == NOW
            [new] = opened(garage.owner, old.rule)
            assert (new.started_at, new.distance_m, new.calendar_days) == (NOW, Decimal(50000), 7)
        assert opened(garage.owner, grease) == [ahead]
        ahead.refresh_from_db()
        assert (ahead.started_at, ahead.calendar_days, ahead.ended_at) == (at(1), 30, None)

    def test_never_in_the_future(self, garage, now):
        shown = target_alerts(garage.owner, garage.road, at=NOW).shown
        snooze_rule(garage.owner, change_rule(garage), calendar_days=7, at=at(1))
        before = snapshot()
        for call in (lambda: snooze_target(garage.owner, garage.road, shown=shown, amounts=WEEK, at=NOW + timedelta(seconds=1)),
                     lambda: snooze_target(garage.owner, garage.gravel, shown=[], amounts=WEEK, at=NOW + timedelta(seconds=1)),
                     lambda: end_target(garage.owner, garage.road, at=NOW + timedelta(seconds=1))):
            with pytest.raises(InventoryWriteError) as error:
                call()
            # The error of a future start itself, before looking at any rule (never «Nada que posponer» nor a rule's error).
            assert error.value.messages == ["Un aplazamiento empieza ahora: no puede ser futuro."]
        assert snapshot() == before


class TestOwnershipAndRetirement:
    def test_foreign_and_retired_targets(self, garage):
        for target in (Bike.objects.get(owner=garage.other), Item.objects.get(owner=garage.other)):
            for call in (lambda: target_alerts(garage.owner, target, at=NOW),
                         lambda: snooze_target(garage.owner, target, shown=[], amounts=WEEK, at=NOW),
                         lambda: end_target(garage.owner, target, at=NOW)):
                with pytest.raises(InventoryNotFound):
                    call()
        alerts = target_alerts(garage.owner, garage.retired, at=NOW)
        assert alerts.retired and alerts.offered == () and alerts.postponed == ()
        for call, text in ((lambda: snooze_target(garage.owner, garage.retired, shown=[], amounts=WEEK, at=NOW),
                            "Vieja está retirada: no se pospone en bloque."),
                           (lambda: end_target(garage.owner, garage.retired, at=NOW), "Vieja está retirada: no se deja de posponer en bloque.")):
            with pytest.raises(InventoryWriteError) as error:
                call()
            assert error.value.messages == [text]
        # Retiring does not end snoozes: the cleats were unmounted with the shoes, and theirs stays open.
        kept = snooze_rule(garage.owner, cleats_rule(garage), calendar_days=30, at=at(5))
        retire_one(garage.owner, garage.shoes, at=at(2))
        assert Installation.objects.get(item=garage.cleats).ended_at == at(2)
        before = snapshot()
        for call, text in ((lambda: snooze_target(garage.owner, garage.shoes, shown=[], amounts=WEEK, at=NOW),
                            "Zapatillas está retirado: no se pospone en bloque."),
                           (lambda: end_target(garage.owner, garage.shoes, at=NOW), "Zapatillas está retirado: no se deja de posponer en bloque.")):
            with pytest.raises(InventoryWriteError) as error:
                call()
            assert error.value.messages == [text]
        assert snapshot() == before and opened(garage.owner, cleats_rule(garage)) == [kept]
        assert target_alerts(garage.owner, garage.shoes, at=NOW).retired

    def test_retired_from_its_instant_on(self, garage):
        light = part(garage, "Luz trasera", bike=garage.road)
        battery = item_rule(garage, light, "Batería", calendar_days=10, anchor=at(100))
        retire_one(garage.owner, light, at=at(2))
        before = at(2) - timedelta(microseconds=1)
        assert target_alerts(garage.owner, light, at=before).retired is False
        assert target_alerts(garage.owner, light, at=at(2)).retired is True
        assert end_target(garage.owner, light, at=before) == 0
        with pytest.raises(InventoryWriteError):
            end_target(garage.owner, light, at=at(2))
        with pytest.raises(InventoryWriteError) as error:
            snooze_target(garage.owner, light, shown=[battery.pk], amounts=WEEK, at=at(2))
        assert error.value.messages == ["Luz trasera está retirado: no se pospone en bloque."]
        assert not MaintenanceSnooze.objects.exists()
        [created] = snooze_target(garage.owner, light, shown=[battery.pk], amounts=WEEK, at=before)
        assert (created.rule_id, created.started_at) == (battery.pk, before)

    def test_a_retirement_still_to_come_does_not_count(self, garage):
        """D18: with the chain's retirement set for next week, it and what it carries are postponed at once today."""
        retire_one(garage.owner, garage.chain, at=NOW + timedelta(days=10))
        change = change_rule(garage)
        alerts = target_alerts(garage.owner, garage.chain, at=NOW)
        assert alerts.retired is False and ids(alerts.offered) == {change.pk}
        [created] = snooze_target(garage.owner, garage.chain, shown=alerts.shown, amounts=WEEK, at=NOW)
        assert opened(garage.owner, change) == [created] and created.started_at == NOW
        assert end_target(garage.owner, garage.chain, at=NOW) == 1


class TestDuringTheSnooze:
    def test_one_intervention_releases_only_its_rule(self, garage):
        mount_shoes(garage)
        shown = target_alerts(garage.owner, garage.road, at=at(2)).shown
        snooze_target(garage.owner, garage.road, shown=shown, amounts={"calendar_days": 30}, at=at(2))
        save_maintenance(garage.owner, ServiceEvent, item=garage.chain, service_type=change_rule(garage).service_type, performed_at=at(1))
        assert wear_of(garage.owner, change_rule(garage)).snooze is None
        assert wear_of(garage.owner, cleats_rule(garage)).state == "snoozed"

    def test_it_ends_by_itself_with_the_days(self, garage):
        mount_shoes(garage)
        start = at(8)
        snooze_target(garage.owner, garage.road, shown=target_alerts(garage.owner, garage.road, at=start).shown, amounts=WEEK, at=start)
        during = target_alerts(garage.owner, garage.road, at=start + timedelta(days=7) - timedelta(seconds=1))
        assert len(during.offered) == 2 and ids(during.snoozed) == ids(during.offered)
        after = target_alerts(garage.owner, garage.road, at=start + timedelta(days=7))
        assert len(after.offered) == 2 and after.snoozed == ()
        assert all(alert.wear.state == alert.wear.real_state and alert.wear.state in ATTENTION for alert in after.offered)

    def test_days_are_24_hours_across_a_clock_change(self, garage):
        start = datetime(2026, 10, 24, 12, tzinfo=UTC)  # Madrid changes the hour on the 25th
        snooze_target(garage.owner, garage.road, shown=target_alerts(garage.owner, garage.road, at=start).shown, amounts=WEEK, at=start)
        change = change_rule(garage)
        assert wear_of(garage.owner, change, datetime(2026, 10, 31, 11, 59, 59, tzinfo=UTC)).state == "snoozed"
        assert wear_of(garage.owner, change, datetime(2026, 10, 31, 12, tzinfo=UTC)).state == "review"

    def test_unknown_usage_never_hides(self, garage):
        clean = item_rule(garage, garage.chain, "Limpieza", calendar_days=30, distance_m=Decimal(1000000))  # due by its days
        check = bike_rule(garage, garage.road, "Revisión general", calendar_days=100)  # due; counts the bike's rides
        shown = target_alerts(garage.owner, garage.road, at=NOW).shown
        snooze_target(garage.owner, garage.road, shown=shown, amounts={"distance_m": Decimal(100000), "calendar_days": 7}, at=NOW)
        later = NOW + timedelta(seconds=1)  # at its very start a piece's snooze is trusted even without usage

        def states():
            alerts = target_alerts(garage.owner, garage.road, at=later)
            return {alert.wear.rule.pk: alert.wear.state for alert in alerts.offered}, alerts.usage_pending
        usage_not_calculated(garage.owner)
        found, pending = states()
        assert (found[clean.pk], found[check.pk], pending) == ("due", "snoozed", True)
        rebuild_usage(garage.owner)
        found, pending = states()
        assert (found[clean.pk], found[check.pk], pending) == ("snoozed", "snoozed", False)
        # Only days: nothing unknown decides, so the piece's alert stays hidden.
        usage_not_calculated(garage.owner)
        shown = target_alerts(garage.owner, garage.road, at=later).shown
        snooze_target(garage.owner, garage.road, shown=shown, amounts=WEEK, at=later)
        assert wear_of(garage.owner, clean, later + timedelta(seconds=1)).state == "snoozed"

    def test_later_rules_and_parts_are_not_covered(self, garage):
        snooze_target(garage.owner, garage.road, shown=target_alerts(garage.owner, garage.road, at=at(5)).shown,
                      amounts={"calendar_days": 30}, at=at(5))
        check = bike_rule(garage, garage.road, "Revisión general", calendar_days=100)
        mount_shoes(garage, started=at(3))
        states = {alert.wear.rule.pk: alert.wear.state for alert in target_alerts(garage.owner, garage.road, at=NOW).offered}
        assert states == {check.pk: "due", cleats_rule(garage).pk: "due", change_rule(garage).pk: "snoozed"}

    def test_a_moved_part_keeps_its_snooze(self, garage):
        snooze_target(garage.owner, garage.road, shown=target_alerts(garage.owner, garage.road, at=at(5)).shown,
                      amounts={"calendar_days": 30}, at=at(5))
        change = change_rule(garage)
        [kept] = opened(garage.owner, change)
        transfer_installation(garage.owner, Installation.objects.get(item=garage.chain, ended_at__isnull=True).pk, at=at(3), bike=garage.gravel)
        assert wear_of(garage.owner, change).state == "snoozed"
        assert end_target(garage.owner, garage.road, at=NOW) == 0
        assert opened(garage.owner, change) == [kept]
        assert end_target(garage.owner, garage.gravel, at=NOW) == 1
        kept.refresh_from_db()
        assert kept.ended_at == NOW


class TestEnd:
    def test_end_closes_everything_open_in_the_scope(self, garage):
        owner = garage.owner
        change = change_rule(garage)
        [with_bike] = snooze_target(owner, garage.road, shown=target_alerts(owner, garage.road, at=at(6)).shown, amounts={"calendar_days": 30},
                                    at=at(6))
        assert with_bike.rule_id == change.pk
        mount_shoes(garage)
        pedals = part(garage, "Pedales", bike=garage.road)
        grease = item_rule(garage, pedals, "Engrase", calendar_days=365, anchor=at(10))
        ahead = snooze_rule(owner, grease, calendar_days=30, at=at(4))
        check = bike_rule(garage, garage.road, "Revisión general", calendar_days=100)
        single = snooze_rule(owner, check, calendar_days=30, at=at(4))
        used = snooze_rule(owner, cleats_rule(garage), calendar_days=1, at=at(4))
        clean = item_rule(garage, garage.chain, "Limpieza", calendar_days=30, distance_m=Decimal(1000000))
        uncalculated = snooze_rule(owner, clean, distance_m=Decimal(100000), calendar_days=30, at=at(4))
        tune = bike_rule(garage, garage.road, "Ajuste de cambios", calendar_days=100)
        released = snooze_rule(owner, tune, calendar_days=30, at=at(4))
        save_maintenance(owner, ServiceEvent, bike=garage.road, service_type=tune.service_type, performed_at=at(3))
        elsewhere = snooze_rule(owner, bike_rule(garage, garage.gravel, "Revisión gravel", calendar_days=10), calendar_days=30, at=at(4))
        usage_not_calculated(owner)
        alerts = target_alerts(owner, garage.road, at=NOW)
        assert {alert.wear.rule.pk: alert.wear.snooze.status for alert in alerts.postponed} == {
            change.pk: "active", grease.pk: "active", check.pk: "active", cleats_rule(garage).pk: "reached", clean.pk: "unknown"}
        assert ids(alerts.latent) >= {grease.pk} and tune.pk not in ids(alerts.postponed)  # the released one is not shown, but it is open
        assert end_target(owner, garage.road, at=NOW) == 6
        rows = (with_bike, ahead, single, used, uncalculated, released)
        for row in rows:
            row.refresh_from_db()
            assert row.ended_at == NOW
        assert not MaintenanceSnooze.objects.filter(rule_id__in=[row.rule_id for row in rows], ended_at__isnull=True).exists()
        elsewhere.refresh_from_db()
        assert elsewhere.ended_at is None
        assert end_target(owner, garage.road, at=NOW) == 0

    def test_end_on_a_piece_reaches_its_parts_only(self, garage):
        mount_shoes(garage)
        cleats = snooze_rule(garage.owner, cleats_rule(garage), calendar_days=30, at=at(4))
        chain = snooze_rule(garage.owner, change_rule(garage), calendar_days=30, at=at(4))
        assert end_target(garage.owner, garage.shoes, at=NOW) == 1
        cleats.refresh_from_db()
        chain.refresh_from_db()
        assert (cleats.ended_at, chain.ended_at) == (NOW, None)

    def test_end_never_closes_before_a_start(self, garage):
        later = snooze_rule(garage.owner, change_rule(garage), calendar_days=30, at=at(2))
        assert end_target(garage.owner, garage.road, at=at(3)) == 1
        later.refresh_from_db()
        assert later.ended_at == later.started_at == at(2)


# The page «Posponer avisos» (B3).

TENTH_DETAIL = "de sus km, horas, salidas, días o desnivel, redondeado hacia arriba; 30 días como máximo si la regla no tiene días"
BIKE_RETIRED = "Vieja está retirada: sus avisos no se muestran y no se pospone ni se deja de posponer en bloque."
SHOES_RETIRED = ("Zapatillas está retirado: sus avisos no salen en Inicio ni en el Taller y no se pospone ni se deja de posponer en bloque. "
                 "En su ficha, cada aviso se puede posponer uno a uno.")
FIELDS = ["distance_km", "moving_time_h", "ride_count", "calendar_days", "elevation_gain_m", "notes"]


def kind_of(target):
    return "bike" if isinstance(target, Bike) else "item"


def page_url(target):
    return reverse(f"garage:{kind_of(target)}-snooze", args=[target.pk])


def detail_url(target):
    return reverse(f"garage:{kind_of(target)}-detail", args=[target.pk])


def post_forms(html):
    return [form for form in find_all(parse(html), "form") if form.attrs.get("method", "").lower() == "post"]


def form_with(html, cls):
    found = [form for form in post_forms(html) if cls in form.attrs.get("class", "").split()]
    assert len(found) == 1, f"{len(found)} POST forms with class {cls!r}"
    return found[0]


def end_forms(html):
    return [form for form in post_forms(html) if find_all(form, "input", name="action", value="end")]


def shown_in(form):
    return [node.attrs["value"] for node in find_all(form, "input", type="hidden", name="shown_rules")]


def value_in(form, name):
    [field] = find_all(form, "input", name=name)
    return field.attrs.get("value")


def text_of(html):
    return visible_text(parse(html))


def section(html, title):
    """The section headed `title`."""
    found = [node for node in find_all(parse(html), "section") if any(visible_text(head) == title for head in find_all(node, "h2"))]
    assert len(found) == 1, f"{len(found)} sections headed {title!r}"
    return found[0]


def notes_of(node):
    return " ".join(visible_text(note) for note in find_all(node, "p", cls="note"))


def said(response):
    """The messages shown on the page."""
    return [visible_text(line) for box in find_all(parse(response.content.decode()), "div", cls="messages") for line in find_all(box, "p")]


class TestPage:
    def test_the_shortcuts_are_fresh_for_every_caller(self):
        """7, 14 and 30 days common to every alert, and «tenth» without amounts (each rule its own); changing what one caller got changes no other."""
        expected = {"week": ("1 semana", {"calendar_days": 7}), "fortnight": ("2 semanas", {"calendar_days": 14}),
                    "month": ("1 mes", {"calendar_days": 30}), "tenth": ("10 % de cada regla", None)}
        held = target_presets()
        options = target_presets()
        options["week"][1]["calendar_days"] = 1
        options["month"][1].clear()
        options["fortnight"] = ("otro", {"calendar_days": 2})
        assert held == target_presets() == expected

    def test_get_shows_the_list_presets_and_form_and_writes_nothing(self, garage, client, now):
        mount_shoes(garage)
        check = bike_rule(garage, garage.road, "Revisión general", calendar_days=100)  # due
        snooze_rule(garage.owner, change_rule(garage), calendar_days=7, at=at(1))  # postponed by itself: offered again
        client.force_login(garage.owner)
        with CaptureQueriesContext(connection) as queries:
            response = client.get(page_url(garage.road))
        html = response.content.decode()
        assert response.status_code == 200 and writes(queries) == []
        assert {"no-cache", "no-store", "must-revalidate", "private"} <= {part.strip() for part in response["Cache-Control"].split(",")}
        page = parse(html)
        scripts = find_all(page, "script")
        assert len(scripts) == 1 and scripts[0].attrs["src"].startswith("/static/garage/garage.js") and "defer" in scripts[0].attrs
        assert "style=" not in html
        assert "<title>Posponer avisos · Garage</title>" in html
        [hero] = find_all(page, "div", cls="hero")
        assert [visible_text(node) for node in find_all(hero, "h1") + find_all(hero, "p", cls="lede")] == ["Carretera", "La bici y lo que lleva montado"]
        assert find_all(hero, "use", href="#i-bike")
        assert find_all(page, "a", cls="back", href=detail_url(garage.road))
        assert [tab.attrs["href"] for tab in find_all(page, "a", cls="tab", aria_current="page")] == [reverse("garage:index")]
        alerts = target_alerts(garage.owner, garage.road)
        assert ids(alerts.offered) == {check.pk, change_rule(garage).pk, cleats_rule(garage).pk}
        offered = section(html, "Lo que avisa ahora")
        assert len(find_all(offered, "a", cls="entry")) == 3
        assert "Revisar · quedan 6 días" in visible_text(row_by_href(html, detail_url(garage.chain)))
        assert "sobre Zapatillas" in visible_text(row_by_href(html, detail_url(garage.cleats)))
        row_by_href(html, reverse("garage:maintenance-rule-snooze", args=[check.pk]))  # a rule of this bike: to its own page
        presets, typed, ends = form_with(html, "presets"), form_with(html, "form"), end_forms(html)
        assert len(post_forms(html)) == 3 and len(ends) == 1
        assert "data-busy" in presets.attrs and "data-busy" in ends[0].attrs and "novalidate" in typed.attrs
        for form in (presets, typed):
            assert sorted(shown_in(form)) == sorted(str(pk) for pk in alerts.shown)
        assert shown_in(ends[0]) == []
        buttons = find_all(presets, "button", name="preset")
        assert [(button.attrs["value"], visible_text(button), accessible_text(button)) for button in buttons] == [
            ("week", "1 semana", "1 semana: 7 días"), ("fortnight", "2 semanas", "2 semanas: 14 días"), ("month", "1 mes", "1 mes: 30 días"),
            ("tenth", "10 % de cada regla", f"10 % de cada regla: {TENTH_DETAIL}")]
        assert [visible_text(button) for button in find_all(ends[0], "button")] == ["Dejar de posponer todo"]
        assert [node.attrs["name"] for node in find_all(typed, "input") + find_all(typed, "textarea")
                if node.attrs.get("type") != "hidden"] == FIELDS
        assert value_in(typed, "calendar_days") == "30"
        assert [visible_text(button) for button in find_all(typed, "button")] == ["Posponer"]
        assert [visible_text(link) for link in find_all(typed, "a", href=detail_url(garage.road))] == ["Cancelar"]
        notes = notes_of(section(html, "Posponer desde ahora"))
        for sentence in ("Deja de avisar hasta que pasen los km, las horas, las salidas, el desnivel o los días que indiques: "
                         "lo primero que llegue. Cada aviso cuenta desde ahora con su propio uso.",
                         "Lo que ya estaba pospuesto vuelve a contar desde ahora.",
                         "Siempre hay un máximo de días: así ningún aviso queda oculto si dejas de registrar salidas."):
            assert sentence in notes, sentence
        assert "pendiente de calcular" not in notes
        panel = visible_text(section(html, "Pospuesto ahora"))
        assert "1 aviso pospuesto en la bici y lo que lleva montado." in panel
        assert "Todo vuelve a avisar en cuanto lo dejes de posponer. Cada aviso se puede cambiar también desde su página." in panel

    def test_the_form_says_what_restarts_and_what_is_still_to_calculate(self, garage, client, now):
        client.force_login(garage.owner)

        def notes():
            return notes_of(section(client.get(page_url(garage.road)).content.decode(), "Posponer desde ahora"))
        assert "vuelve a contar" not in notes() and "pendiente de calcular" not in notes()
        clean = item_rule(garage, garage.chain, "Limpieza", calendar_days=30, distance_m=Decimal(1000000))  # due by its days
        usage_not_calculated(garage.owner)
        assert ("El uso de las piezas está pendiente de calcular: si pospones también por km, horas, salidas o desnivel, "
                "sus avisos se seguirán viendo hasta que se calcule.") in notes()
        assert "vuelve a contar" not in notes()
        snooze_rule(garage.owner, clean, calendar_days=1, at=at(5))  # used up: it also starts again from now
        assert "Lo que ya estaba pospuesto vuelve a contar desde ahora." in notes()

    def test_the_page_says_what_is_left_out_and_what_is_postponed(self, garage, client, now):
        pedals = part(garage, "Pedales", bike=garage.road)
        item_rule(garage, pedals, "Engrase", calendar_days=365, anchor=at(10))  # up to date
        bike_rule(garage, garage.road, "Ajuste de cambios", calendar_days=365, anchor=at(10))  # up to date
        saddle = part(garage, "Sillín", bike=garage.road)
        item_rule(garage, saddle, "Ajuste", calendar_days=365, anchor=None)  # no data
        bottle = part(garage, "Bidón", bike=garage.road)
        wash = item_rule(garage, bottle, "Limpieza", calendar_days=365, anchor=at(10))  # up to date
        snooze_rule(garage.owner, wash, calendar_days=30, at=at(1))  # ahead of time
        client.force_login(garage.owner)
        html = client.get(page_url(garage.road)).content.decode()
        assert notes_of(section(html, "Lo que avisa ahora")) == (
            "No se pospone lo que ahora no avisa (2 en curso o al día) ni lo que está sin datos (1): si empieza a avisar, avisará. "
            "Lo pospuesto por adelantado (1) sigue igual: si vence antes de que termine, no avisará.")
        panel = visible_text(section(html, "Pospuesto ahora"))
        assert "Por adelantado (ahora no avisa): Bidón · Limpieza, quedan 29 días; si vence antes, no avisará." in panel
        assert "aviso pospuesto" not in panel and "avisos pospuestos" not in panel  # nothing shows «Pospuesto»

    @pytest.mark.parametrize("extra,note", [
        ("", ""),
        ("calm", "No se pospone lo que ahora no avisa (1 en curso o al día): si empieza a avisar, avisará."),
        ("nodata", "No se pospone lo que está sin datos (1): si empieza a avisar, avisará."),
        ("latent", "Lo pospuesto por adelantado (1) sigue igual: si vence antes de que termine, no avisará."),
    ])
    def test_the_note_names_only_what_there_is(self, garage, client, now, extra, note):
        if extra:
            piece = part(garage, "Pedales", bike=garage.road)
            rule = item_rule(garage, piece, "Engrase", calendar_days=365, anchor=None if extra == "nodata" else at(10))
            if extra == "latent":
                snooze_rule(garage.owner, rule, calendar_days=30, at=at(1))
        client.force_login(garage.owner)
        assert notes_of(section(client.get(page_url(garage.road)).content.decode(), "Lo que avisa ahora")) == note

    def test_snoozes_outside_what_is_offered_neither_restart_nor_count_as_ahead_of_time(self, garage, client, now):
        """Offered: only the chain (Revisar), never postponed. Outside it: two rules up to date postponed ahead of time and one
        whose snooze is used up. Nothing offered had a snooze, so nothing «vuelve a contar desde ahora»; the note counts the two
        ahead of time, not the three snoozes that apply, and the used-up one is just up to date."""
        for name in ("Pedales", "Bidón"):
            rule = item_rule(garage, part(garage, name, bike=garage.road), "Engrase", calendar_days=365, anchor=at(10))  # up to date
            snooze_rule(garage.owner, rule, calendar_days=30, at=at(1))  # ahead of time
        saddle = item_rule(garage, part(garage, "Sillín", bike=garage.road), "Ajuste", calendar_days=365, anchor=at(10))  # up to date
        snooze_rule(garage.owner, saddle, calendar_days=7, at=at(9))  # used up
        alerts = target_alerts(garage.owner, garage.road)
        assert [alert.wear.rule.pk for alert in alerts.offered] == [change_rule(garage).pk]
        assert alerts.offered[0].wear.snooze is None
        assert (len(alerts.latent), len(alerts.inactive), len(alerts.postponed)) == (2, 1, 3)
        client.force_login(garage.owner)
        html = client.get(page_url(garage.road)).content.decode()
        assert "vuelve a contar" not in notes_of(section(html, "Posponer desde ahora"))
        assert notes_of(section(html, "Lo que avisa ahora")) == (
            "No se pospone lo que ahora no avisa (1 en curso o al día): si empieza a avisar, avisará. "
            "Lo pospuesto por adelantado (2) sigue igual: si vence antes de que termine, no avisará.")

    def test_the_count_is_the_bikes_own(self, garage, client, now):
        tyre = part(garage, "Cubierta", bike=garage.gravel)
        worn = item_rule(garage, tyre, "Revisión de cubierta", calendar_days=30, anchor=at(100))  # due
        snooze_rule(garage.owner, worn, calendar_days=7, at=at(1))
        tune = bike_rule(garage, garage.gravel, "Ajuste", calendar_days=365, anchor=at(10))  # up to date
        snooze_rule(garage.owner, tune, calendar_days=30, at=at(1))  # ahead of time
        # Out of its scope: the road bike's chain, and the cleats inside the shoes, which are mounted on no bike.
        snooze_rule(garage.owner, change_rule(garage), calendar_days=7, at=at(1))
        snooze_rule(garage.owner, cleats_rule(garage), calendar_days=7, at=at(1))
        client.force_login(garage.owner)
        panel = visible_text(section(client.get(page_url(garage.gravel)).content.decode(), "Pospuesto ahora"))
        assert "1 aviso pospuesto en la bici y lo que lleva montado." in panel
        assert "Por adelantado (ahora no avisa): Gravel · Ajuste, quedan 29 días; si vence antes, no avisará." in panel
        assert "Cadena 11v" not in panel and "Calas" not in panel
        assert len(client.get(detail_url(garage.gravel)).context["snoozed"]) == 1  # the group «Pospuestos» of its screen
        assert home_snapshot(garage.owner, at=NOW).snoozed == 3  # the row of Inicio counts the whole garage

    def test_the_badges_count_what_the_panel_counts(self, garage, client, now):
        """B5 (D16), with the scenario of the test above: each bike's badge says the number of its own panel."""
        tyre = part(garage, "Cubierta", bike=garage.gravel)
        worn = item_rule(garage, tyre, "Revisión de cubierta", calendar_days=30, anchor=at(100))  # due
        snooze_rule(garage.owner, worn, calendar_days=7, at=at(1))
        tune = bike_rule(garage, garage.gravel, "Ajuste", calendar_days=365, anchor=at(10))  # up to date
        snooze_rule(garage.owner, tune, calendar_days=30, at=at(1))  # ahead of time
        snooze_rule(garage.owner, change_rule(garage), calendar_days=7, at=at(1))  # the road bike's chain
        snooze_rule(garage.owner, cleats_rule(garage), calendar_days=7, at=at(1))  # inside the shoes, on no bike
        home = home_snapshot(garage.owner, at=NOW)
        assert {entry.bike: (entry.alerts, entry.snoozed) for entry in home.bikes} == {garage.gravel: (0, 1), garage.road: (0, 1)}
        assert home.snoozed == 3  # the row of Inicio also counts the cleats
        client.force_login(garage.owner)
        index = client.get(reverse("garage:index")).content.decode()
        for bike in (garage.gravel, garage.road):
            row = row_by_href(index, detail_url(bike))
            [badge] = find_all(row, "span", cls="chip")
            assert visible_text(badge) == "1 aviso pospuesto", bike.name
            [header] = find_all(parse(client.get(detail_url(bike)).content.decode()), "header", cls="bike-hero")
            [chip] = find_all(header, "span", cls="chip")
            assert visible_text(chip) == "1 aviso pospuesto", bike.name
        panel = visible_text(section(client.get(page_url(garage.gravel)).content.decode(), "Pospuesto ahora"))
        assert "1 aviso pospuesto en la bici y lo que lleva montado." in panel

    def test_inactive_lines_use_the_words_of_the_rule_page(self, garage, client, now):
        mount_shoes(garage)
        cleats = cleats_rule(garage)  # due
        snooze_rule(garage.owner, cleats, calendar_days=7, at=at(8))  # used up
        pedals = part(garage, "Pedales", bike=garage.road)
        grease = item_rule(garage, pedals, "Engrase", calendar_days=365, anchor=at(10))  # up to date
        snooze_rule(garage.owner, grease, calendar_days=7, at=at(9))  # used up
        climb = bike_rule(garage, garage.road, "Revisión de subida", calendar_days=100, elevation_gain_m=Decimal(100000))  # due by its days
        snooze_rule(garage.owner, climb, elevation_gain_m=Decimal(500), calendar_days=30, at=at(5))
        create_manual_ride(garage.owner, started_at=at(2), bike=garage.road, name="Sin desnivel", distance_m=Decimal(10000))  # to review
        clean = item_rule(garage, garage.chain, "Limpieza", calendar_days=30, distance_m=Decimal(1000000))  # due by its days
        snooze_rule(garage.owner, clean, distance_m=Decimal(100000), calendar_days=30, at=at(1))
        usage_not_calculated(garage.owner)  # the chain's km since its start: unknown
        client.force_login(garage.owner)
        panel = visible_text(section(client.get(page_url(garage.road)).content.decode(), "Pospuesto ahora"))
        lines = [(cleats, "Aplazamiento terminado: Calas · Calas.", "Se llegó a 7 días: el aviso se muestra."),
                 (grease, "Aplazamiento terminado: Pedales · Engrase.", "Se llegó a 7 días."),
                 (climb, "Aplazamiento por revisar: Carretera · Revisión de subida.",
                  "Alguna salida desde entonces no registra desnivel, así que no se sabe cuánto queda: el aviso se sigue mostrando."),
                 (clean, "Aplazamiento sin calcular: Cadena 11v · Limpieza.",
                  "El uso desde entonces está pendiente de calcular: el aviso se sigue mostrando.")]
        for rule, head, sentence in lines:
            assert f"{head} {sentence}" in panel, head
            page = client.get(reverse("garage:maintenance-rule-snooze", args=[rule.pk])).content.decode()
            [own] = find_all(parse(page), "section", cls="panel st-snoozed")
            assert sentence in visible_text(own), head  # the same words as on the rule's own page
        assert "aviso pospuesto" not in panel and "Por adelantado" not in panel

    @pytest.mark.parametrize("case", ["to_review", "uncalculated"])
    def test_inactive_lines_without_attention_have_no_tail(self, garage, client, now, case):
        """A rule up to date whose snooze is to review or still to calculate: the line ends at «… cuánto queda.» or
        «… pendiente de calcular.», as on the rule's own page; it never says the alert is still shown."""
        if case == "to_review":
            rule = bike_rule(garage, garage.road, "Revisión de subida", calendar_days=365, anchor=at(10), elevation_gain_m=Decimal(100000))
            snooze_rule(garage.owner, rule, elevation_gain_m=Decimal(500), calendar_days=30, at=at(5))
            create_manual_ride(garage.owner, started_at=at(2), bike=garage.road, name="Sin desnivel", distance_m=Decimal(10000))
            line = ("Aplazamiento por revisar: Carretera · Revisión de subida.",
                    "Alguna salida desde entonces no registra desnivel, así que no se sabe cuánto queda.")
        else:
            rule = item_rule(garage, garage.chain, "Limpieza", calendar_days=365, anchor=at(10), distance_m=Decimal(1000000))
            snooze_rule(garage.owner, rule, distance_m=Decimal(100000), calendar_days=30, at=at(1))
            usage_not_calculated(garage.owner)  # the chain's km since its start: unknown
            line = ("Aplazamiento sin calcular: Cadena 11v · Limpieza.", "El uso desde entonces está pendiente de calcular.")
        alerts = target_alerts(garage.owner, garage.road)
        [inactive] = alerts.inactive
        assert inactive.wear.rule.pk == rule.pk and not inactive.wear.needs_attention
        client.force_login(garage.owner)
        panel = visible_text(section(client.get(page_url(garage.road)).content.decode(), "Pospuesto ahora"))
        assert " ".join(line) in panel
        assert "se sigue mostrando" not in panel and "se muestra" not in panel
        page = client.get(reverse("garage:maintenance-rule-snooze", args=[rule.pk])).content.decode()
        [own] = find_all(parse(page), "section", cls="panel st-snoozed")
        assert line[1] in visible_text(own)  # the same words as on the rule's own page

    def test_an_uncalculated_snooze_alone_shows_the_panel(self, garage, client, now):
        clean = item_rule(garage, garage.chain, "Limpieza", calendar_days=30, distance_m=Decimal(1000000))  # due by its days
        snooze_rule(garage.owner, clean, distance_m=Decimal(100000), calendar_days=30, at=at(1))
        usage_not_calculated(garage.owner)
        alerts = target_alerts(garage.owner, garage.chain)
        assert ids(alerts.postponed) == ids(alerts.inactive) == {clean.pk} and alerts.snoozed == alerts.latent == ()
        client.force_login(garage.owner)
        html = client.get(page_url(garage.chain)).content.decode()
        assert "Aplazamiento sin calcular: Cadena 11v · Limpieza." in visible_text(section(html, "Pospuesto ahora"))
        assert [visible_text(button) for form in end_forms(html) for button in find_all(form, "button")] == ["Dejar de posponer todo"]
        assert "aviso pospuesto" not in text_of(html) and "avisos pospuestos" not in text_of(html)

    def test_nothing_to_postpone_has_no_snooze_form(self, garage, client, now):
        client.force_login(garage.owner)
        html = client.get(page_url(garage.gravel)).content.decode()
        assert visible_text(find_all(section(html, "Lo que avisa ahora"), "li", cls="empty")[0]) == \
            "Nada vencido ni próximo en la bici ni en lo que lleva montado."
        assert post_forms(html) == [] and "Posponer desde ahora" not in text_of(html) and "Pospuesto ahora" not in text_of(html)
        for data in ({"preset": "week"}, {"preset": "tenth"}, {"calendar_days": "7", "notes": "Antes del viaje"}):
            with CaptureQueriesContext(connection) as queries:
                response = client.post(page_url(garage.gravel), data)
            assert response.status_code == 200 and writes(queries) == [], data
            assert NOTHING in text_of(response.content.decode()), data
        assert not MaintenanceSnooze.objects.exists()

    def test_retired_targets_have_no_forms(self, garage, client, now):
        kept = snooze_rule(garage.owner, cleats_rule(garage), calendar_days=30, at=at(5))
        retire_one(garage.owner, garage.shoes, at=at(2))
        client.force_login(garage.owner)
        before = snapshot()
        for target, text in ((garage.retired, BIKE_RETIRED), (garage.shoes, SHOES_RETIRED)):
            html = client.get(page_url(target)).content.decode()
            assert text in text_of(html) and post_forms(html) == []
            assert "Lo que avisa ahora" not in text_of(html) and "Pospuesto ahora" not in text_of(html)
            for data in ({"preset": "week"}, {"action": "end"}, {"calendar_days": "7"}):
                response = client.post(page_url(target), data)
                html = response.content.decode()
                assert response.status_code == 200 and text in text_of(html) and post_forms(html) == [], data
                assert said(response) == []
        assert "uno a uno" not in text_of(client.get(page_url(garage.retired)).content.decode())  # a bike is not a piece
        assert snapshot() == before and opened(garage.owner, cleats_rule(garage)) == [kept]

    def test_a_retirement_still_to_come_keeps_the_page(self, garage, client, now):
        """D18: with the chain's retirement set for next week, today it is postponed at once as ever."""
        retire_one(garage.owner, garage.chain, at=NOW + timedelta(days=10))
        client.force_login(garage.owner)
        html = client.get(page_url(garage.chain)).content.decode()
        assert "retirad" not in text_of(html)
        assert sorted(shown_in(form_with(html, "presets"))) == [str(change_rule(garage).pk)]
        response = client.post(page_url(garage.chain), {"preset": "week", "shown_rules": [change_rule(garage).pk]}, follow=True)
        assert said(response) == ["Cadena 11v: pospuesto 1 aviso, 7 días, lo primero que llegue."]

    @pytest.mark.parametrize("preset,days", [("week", 7), ("fortnight", 14), ("month", 30)])
    def test_a_preset_postpones_and_goes_back_with_the_message(self, garage, client, now, preset, days):
        mount_shoes(garage)
        client.force_login(garage.owner)
        shown = target_alerts(garage.owner, garage.road).shown
        response = client.post(page_url(garage.road), {"preset": preset, "shown_rules": shown}, follow=True)
        assert response.redirect_chain == [(detail_url(garage.road), 302)]
        assert said(response) == [f"Carretera: pospuestos 2 avisos, {days} días, lo primero que llegue."]
        assert {(row.rule_id, row.calendar_days, row.distance_m, row.started_at, row.ended_at) for row in MaintenanceSnooze.objects.all()} == \
            {(pk, days, None, NOW, None) for pk in shown}

    def test_one_alert_and_each_tenth(self, garage, client, now):
        client.force_login(garage.owner)
        shown = target_alerts(garage.owner, garage.shoes).shown  # their cleats
        response = client.post(page_url(garage.shoes), {"preset": "week", "shown_rules": shown}, follow=True)
        assert response.redirect_chain == [(detail_url(garage.shoes), 302)]
        assert said(response) == ["Zapatillas: pospuesto 1 aviso, 7 días, lo primero que llegue."]
        mount_shoes(garage)
        shown = target_alerts(garage.owner, garage.road).shown
        response = client.post(page_url(garage.road), {"preset": "tenth", "shown_rules": shown}, follow=True)
        assert response.redirect_chain == [(detail_url(garage.road), 302)]
        assert said(response) == ["Carretera: pospuestos 2 avisos, el 10 % de cada regla, lo primero que llegue."]
        [chain] = opened(garage.owner, change_rule(garage))
        [cleats] = opened(garage.owner, cleats_rule(garage))
        assert (chain.distance_m, chain.calendar_days, cleats.distance_m, cleats.calendar_days) == (Decimal(42000), 30, None, 10)

    def test_typed_amounts_postpone(self, garage, client, now):
        mount_shoes(garage)
        client.force_login(garage.owner)
        shown = target_alerts(garage.owner, garage.road).shown
        data = {"distance_km": "12,5", "calendar_days": "10", "notes": "Antes del viaje", "shown_rules": shown}
        response = client.post(page_url(garage.road), data, follow=True)
        assert response.redirect_chain == [(detail_url(garage.road), 302)]
        assert said(response) == ["Carretera: pospuestos 2 avisos, 12,5 km o 10 días, lo primero que llegue."]
        rows = MaintenanceSnooze.objects.filter(owner=garage.owner)
        assert {(row.rule_id, row.distance_m, row.moving_time_s, row.calendar_days, row.notes, row.started_at, row.ended_at) for row in rows} == \
            {(pk, Decimal(12500), None, 10, "Antes del viaje", NOW, None) for pk in shown}

    def test_invalid_amounts_keep_what_was_typed_and_save_nothing(self, garage, client, now):
        client.force_login(garage.owner)
        shown = target_alerts(garage.owner, garage.road).shown
        data = {"distance_km": "0", "calendar_days": "", "notes": "Antes del viaje", "shown_rules": shown}
        response = client.post(page_url(garage.road), data)
        html = response.content.decode()
        assert response.status_code == 200
        assert html.count("Debe ser mayor que cero; déjalo vacío si no se usa.") == 1 and html.count("Indica también un máximo de días.") == 1
        typed = form_with(html, "form")
        assert (value_in(typed, "distance_km"), value_in(typed, "calendar_days"), value_in(typed, "notes")) == ("0", None, "Antes del viaje")
        assert not MaintenanceSnooze.objects.exists()

    def test_a_changed_list_comes_back_with_the_new_list(self, garage, client, now):
        client.force_login(garage.owner)
        seen = target_alerts(garage.owner, garage.road).shown  # the chain
        mount_shoes(garage, started=at(1))  # meanwhile, in another tab: their cleats are due
        data = {"distance_km": "150", "calendar_days": "10", "notes": "Antes del viaje", "shown_rules": seen}
        response = client.post(page_url(garage.road), data)
        html = response.content.decode()
        assert response.status_code == 200 and CHANGED in text_of(html)
        fresh = sorted(str(pk) for pk in target_alerts(garage.owner, garage.road).shown)
        assert len(fresh) == 2
        typed = form_with(html, "form")
        assert sorted(shown_in(typed)) == sorted(shown_in(form_with(html, "presets"))) == fresh
        assert (value_in(typed, "distance_km"), value_in(typed, "calendar_days"), value_in(typed, "notes")) == ("150", "10", "Antes del viaje")
        assert len(find_all(section(html, "Lo que avisa ahora"), "a", cls="entry")) == 2
        # A shortcut comes back with the form empty, as on a rule's page.
        html = client.post(page_url(garage.road), {"preset": "week", "shown_rules": seen}).content.decode()
        typed = form_with(html, "form")
        assert CHANGED in text_of(html) and (value_in(typed, "distance_km"), value_in(typed, "calendar_days")) == (None, "30")
        assert not MaintenanceSnooze.objects.exists()

    def test_a_second_identical_post_is_harmless(self, garage, client, now):
        mount_shoes(garage)
        client.force_login(garage.owner)
        data = {"preset": "week", "shown_rules": target_alerts(garage.owner, garage.road).shown}
        assert client.post(page_url(garage.road), data).status_code == 302
        assert client.post(page_url(garage.road), data).status_code == 302  # it replaces what the first one saved
        assert all(len(opened(garage.owner, rule)) == 1 for rule in (change_rule(garage), cleats_rule(garage)))
        assert MaintenanceSnooze.objects.filter(owner=garage.owner).count() == 4

    def test_end_ends_everything_and_says_so(self, garage, client, now):
        mount_shoes(garage)
        rows = [snooze_rule(garage.owner, change_rule(garage), calendar_days=7, at=at(1)),
                snooze_rule(garage.owner, cleats_rule(garage), calendar_days=1, at=at(5))]  # one used up: also closed
        client.force_login(garage.owner)
        response = client.post(page_url(garage.road), {"action": "end"}, follow=True)
        assert response.redirect_chain == [(detail_url(garage.road), 302)]
        assert said(response) == ["Carretera: ya no queda nada pospuesto."]
        for row in rows:
            row.refresh_from_db()
            assert row.ended_at == NOW
        response = client.post(page_url(garage.road), {"action": "end"}, follow=True)
        assert response.redirect_chain == [(detail_url(garage.road), 302)]
        assert said(response) == ["Carretera no tenía nada pospuesto."]
        snooze_rule(garage.owner, cleats_rule(garage), calendar_days=7, at=NOW)
        response = client.post(page_url(garage.shoes), {"action": "end"}, follow=True)
        assert response.redirect_chain == [(detail_url(garage.shoes), 302)]
        assert said(response) == ["Zapatillas: ya no queda nada pospuesto."]

    def test_ending_a_target_retired_meanwhile_says_it_is_retired(self, garage, client, now):
        kept = snooze_rule(garage.owner, cleats_rule(garage), calendar_days=30, at=at(5))
        client.force_login(garage.owner)
        assert len(end_forms(client.get(page_url(garage.shoes)).content.decode())) == 1
        retire_one(garage.owner, garage.shoes, at=NOW)  # in another tab
        response = client.post(page_url(garage.shoes), {"action": "end"})
        html = response.content.decode()
        assert response.status_code == 200 and SHOES_RETIRED in text_of(html)
        assert "no tenía nada pospuesto" not in html and "ya no queda nada pospuesto" not in html and said(response) == []
        assert post_forms(html) == []
        assert opened(garage.owner, cleats_rule(garage)) == [kept]

    def test_foreign_is_404_on_get_and_post_and_writes_nothing(self, garage, client, now):
        snooze_rule(garage.owner, change_rule(garage), calendar_days=7, at=at(1))
        before = snapshot()
        assert client.get(page_url(garage.road)).status_code == 302  # to sign in first
        assert client.post(page_url(garage.road), {"action": "end"}).status_code == 302
        client.force_login(garage.owner)
        for target in (Bike.objects.get(owner=garage.other), Item.objects.get(owner=garage.other)):
            assert client.get(page_url(target)).status_code == 404
            for data in ({"preset": "week"}, {"action": "end"}, {"calendar_days": "7"}):
                assert client.post(page_url(target), data).status_code == 404, data
        # Someone else's rule in the list: the list changed, and nothing is saved.
        shown = [*target_alerts(garage.owner, garage.road).shown, MaintenanceRule.objects.get(owner=garage.other).pk]
        response = client.post(page_url(garage.road), {"preset": "week", "shown_rules": shown})
        html = response.content.decode()
        assert response.status_code == 200 and CHANGED in text_of(html) and "SECRET" not in html
        assert snapshot() == before

    def test_post_needs_csrf(self, garage, now):
        kept = snooze_rule(garage.owner, change_rule(garage), calendar_days=7, at=at(1))
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(garage.owner)
        shown = target_alerts(garage.owner, garage.road).shown
        for data in ({"preset": "week", "shown_rules": shown}, {"action": "end"}, {"calendar_days": "7", "shown_rules": shown}):
            assert strict.post(page_url(garage.road), data).status_code == 403
        assert list(MaintenanceSnooze.objects.all()) == [kept] and opened(garage.owner, change_rule(garage)) == [kept]

    def test_other_methods_are_405(self, garage, client):
        client.force_login(garage.owner)
        for target in (garage.road, garage.shoes):
            for method in (client.put, client.patch, client.delete):
                assert method(page_url(target)).status_code == 405

    def test_a_malformed_id_or_an_unknown_preset_is_an_error_not_a_500(self, garage, client, now):
        client.force_login(garage.owner)
        shown = [str(pk) for pk in target_alerts(garage.owner, garage.road).shown]
        for data, text in (({"preset": "week", "shown_rules": ["no-es-un-id"]}, "Elige una opción válida."),
                           ({"calendar_days": "7", "shown_rules": [*shown, ""]}, "Elige una opción válida."),
                           ({"preset": "forever", "shown_rules": shown}, "Elige uno de los atajos."),
                           ({"preset": "", "shown_rules": shown}, "Elige uno de los atajos.")):
            response = client.post(page_url(garage.road), data)
            html = response.content.decode()
            assert response.status_code == 200 and text in text_of(html), data
            assert sorted(shown_in(form_with(html, "form"))) == sorted(shown), data  # the page as it is now
        typed = form_with(client.post(page_url(garage.road), {"calendar_days": "7", "shown_rules": ["x"]}).content.decode(), "form")
        assert value_in(typed, "calendar_days") == "7"
        assert not MaintenanceSnooze.objects.exists()

    def test_the_item_page_speaks_of_the_piece(self, garage, client, now):
        client.force_login(garage.owner)
        html = client.get(page_url(garage.helmet)).content.decode()  # its rule has no data
        [hero] = find_all(parse(html), "div", cls="hero")
        assert [visible_text(node) for node in find_all(hero, "h1") + find_all(hero, "p", cls="lede")] == ["Casco", "La pieza y lo que lleva dentro"]
        assert item_icon(garage.helmet) != "bike" and find_all(hero, "use", href=f"#i-{item_icon(garage.helmet)}")
        assert find_all(parse(html), "a", cls="back", href=detail_url(garage.helmet))
        offered = section(html, "Lo que avisa ahora")
        assert visible_text(find_all(offered, "li", cls="empty")[0]) == "Nada vencido ni próximo en la pieza ni en lo que lleva dentro."
        assert notes_of(offered) == "No se pospone lo que está sin datos (1): si empieza a avisar, avisará."
        # Two shown «Pospuesto» in the shoes and their cleats: the plural, with the words of a piece.
        own = item_rule(garage, garage.shoes, "Suela", calendar_days=30, anchor=at(100))  # due
        for rule in (own, cleats_rule(garage)):
            snooze_rule(garage.owner, rule, calendar_days=7, at=at(1))
        panel = visible_text(section(client.get(page_url(garage.shoes)).content.decode(), "Pospuesto ahora"))
        assert "2 avisos pospuestos en la pieza y lo que lleva dentro." in panel

    def test_queries_do_not_grow_with_the_rules(self, garage, client, now):
        client.force_login(garage.owner)
        snooze_rule(garage.owner, change_rule(garage), calendar_days=7, at=at(1))
        bike_rule(garage, garage.road, "Revisión general", calendar_days=100)

        def rules():
            alerts = target_alerts(garage.owner, garage.road)
            return len(alerts.offered) + alerts.calm + alerts.nodata + len(alerts.latent)

        def queries():
            with CaptureQueriesContext(connection) as captured:
                assert client.get(page_url(garage.road)).status_code == 200
            return len(captured)
        queries()  # warm
        assert rules() == 2
        two = queries()
        mount_shoes(garage)
        snooze_rule(garage.owner, cleats_rule(garage), calendar_days=1, at=at(5))  # used up
        pedals = part(garage, "Pedales", bike=garage.road)
        grease = item_rule(garage, pedals, "Engrase", calendar_days=365, anchor=at(10))
        snooze_rule(garage.owner, grease, calendar_days=30, at=at(1))  # ahead of time
        bolts = part(garage, "Tornillos", parent=garage.cleats)
        item_rule(garage, bolts, "Apriete", calendar_days=30, anchor=at(100))  # due, two levels down
        bike_rule(garage, garage.road, "Revisión de subida", elevation_gain_m=Decimal(10000))  # no data
        assert rules() == 6
        assert queries() == two


# B4 (§6.3): the line of each screen that leads to its page «Posponer avisos».
POSTPONE_BIKE = "Posponer avisos de la bici"
POSTPONE_PARTS = "Posponer sus avisos y los de sus piezas"
POSTPONE_OWN = "Posponer todos sus avisos de una vez"
CHANGE_ALL = "Cambiar o dejar de posponer todo"


def screen(client, target):
    response = client.get(detail_url(target))
    assert response.status_code == 200
    return response, parse(response.content.decode())


def entry_lines(client, target):
    """What the screen of `target` says in its links to its page «Posponer avisos»."""
    return [visible_text(link) for link in find_all(screen(client, target)[1], "a", href=page_url(target))]


def assert_one_line_alone(root, target):
    """One link to the page, alone in its paragraph, as tall as a finger and with the clock of «Pospuesto»."""
    [link] = find_all(root, "a", href=page_url(target))
    assert link.attrs["class"].split() == ["link", "solo"]
    assert [use.attrs["href"] for use in find_all(link, "use")] == ["#i-clock"]
    [paragraph] = [node for node in find_all(root, "p") if any(found is link for found in find_all(node, "a"))]
    assert visible_text(paragraph) == visible_text(link)
    return link


def position(root, node):
    return next(index for index, found in enumerate(find_all(root)) if found is node)


def a_rule_up_to_date(garage, target, name="Ajuste"):
    make = bike_rule if isinstance(target, Bike) else item_rule
    return make(garage, target, name, calendar_days=365, anchor=at(10))


def an_uncalculated_snooze(garage, holder):
    """A rule of `holder` that does not need attention, postponed by km and days with its usage still to calculate."""
    rule = item_rule(garage, holder, "Limpieza", calendar_days=365, anchor=at(10), distance_m=Decimal(1000000))
    snooze_rule(garage.owner, rule, distance_m=Decimal(100000), calendar_days=30, at=at(1))
    usage_not_calculated(garage.owner)
    return rule


class TestEntries:
    @pytest.mark.parametrize("case,expected", [
        ("nothing", []), ("attention", [POSTPONE_BIKE]), ("attention_and_postponed", [POSTPONE_BIKE]),
        ("snoozed", [CHANGE_ALL]), ("ahead", [CHANGE_ALL]), ("uncalculated", [CHANGE_ALL]), ("used_up", [CHANGE_ALL]),
        ("released", []), ("retired", [])])
    def test_the_bike_offers_postponing_when_something_needs_attention(self, garage, client, now, case, expected):
        bike = garage.gravel  # one ride, no rule, nothing mounted
        if case == "nothing":
            snooze_rule(garage.owner, change_rule(garage), calendar_days=7, at=at(1))  # on another bike: not this one's
        if case in ("attention", "attention_and_postponed"):
            bike_rule(garage, bike, "Revisión general", calendar_days=10, anchor=at(100))  # due
        if case == "attention_and_postponed":
            snooze_rule(garage.owner, a_rule_up_to_date(garage, bike), calendar_days=30, at=at(1))  # ahead of time
        elif case == "snoozed":
            snooze_rule(garage.owner, bike_rule(garage, bike, "Revisión general", calendar_days=10, anchor=at(100)), calendar_days=7, at=at(1))
        elif case == "ahead":
            snooze_rule(garage.owner, a_rule_up_to_date(garage, bike), calendar_days=30, at=at(1))
        elif case == "uncalculated":
            an_uncalculated_snooze(garage, part(garage, "Cubierta", bike=bike))
        elif case == "used_up":
            snooze_rule(garage.owner, a_rule_up_to_date(garage, bike), calendar_days=1, at=at(5))
        elif case == "released":
            check = bike_rule(garage, bike, "Revisión general", calendar_days=10, anchor=at(100))
            snooze_rule(garage.owner, check, calendar_days=30, at=at(3))
            # An intervention, even dated before the snooze, leaves it without effect: nothing applies, nothing warns.
            save_maintenance(garage.owner, ServiceEvent, bike=bike, service_type=check.service_type, performed_at=at(4))
        elif case == "retired":
            bike = garage.road  # the chain to review and postponed, a rule of its own due, another postponed ahead of time
            bike_rule(garage, bike, "Revisión general", calendar_days=10, anchor=at(100))
            snooze_rule(garage.owner, a_rule_up_to_date(garage, bike), calendar_days=30, at=at(5))
            snooze_rule(garage.owner, change_rule(garage), calendar_days=30, at=at(5))
            retire_one(garage.owner, bike, at=at(2))  # unmounts the chain; the snoozes stay open (D18)
        client.force_login(garage.owner)
        alerts = target_alerts(garage.owner, bike)
        if case in ("snoozed", "ahead", "uncalculated", "used_up"):  # only postponed: nothing needs attention
            assert screen(client, bike)[0].context["attention"] == [] and len(alerts.postponed) == 1
            assert {"snoozed": alerts.snoozed, "ahead": alerts.latent}.get(case, alerts.inactive) == alerts.postponed
        assert entry_lines(client, bike) == expected
        # The line says what its page does: postpone what it shows, or change or stop what it shows postponed.
        html = client.get(page_url(bike)).content.decode()
        if expected == [POSTPONE_BIKE]:
            assert alerts.offered and form_with(html, "presets")
        elif expected == [CHANGE_ALL]:
            assert len(end_forms(html)) == 1

    def test_the_bike_line_sits_under_its_lists(self, garage, client, now):
        mount_shoes(garage)  # the cleats, due
        snooze_rule(garage.owner, change_rule(garage), calendar_days=7, at=at(1))  # the group «Pospuestos»
        a_rule_up_to_date(garage, garage.road)  # the fold of what is calm
        client.force_login(garage.owner)
        response, root = screen(client, garage.road)
        assert response.context["attention"] and response.context["snoozed"] and response.context["calm"]
        link = assert_one_line_alone(root, garage.road)
        [attention] = [node for node in find_all(root, "section") if any(visible_text(head) == "Requiere atención" for head in find_all(node, "h2"))]
        assert any(found is link for found in find_all(attention, "a"))
        lists = find_all(attention, "ul") + find_all(attention, "details")
        assert len(lists) == 4 and all(position(root, found) < position(root, link) for found in lists)

    @pytest.mark.parametrize("case,expected", [
        ("parts", [POSTPONE_PARTS]), ("parts_and_two_own", [POSTPONE_PARTS]), ("two_own", [POSTPONE_OWN]),
        ("two_own_and_a_postponed_part", [POSTPONE_OWN]), ("one_own", []), ("one_own_postponed", []), ("one_own_and_one_postponed", []),
        ("two_own_postponed", [CHANGE_ALL]), ("two_own_used_up", [CHANGE_ALL]), ("a_part_ahead", [CHANGE_ALL]),
        ("a_part_uncalculated", [CHANGE_ALL]), ("a_part_ahead_not_on_its_chip", [CHANGE_ALL]),
        ("retired", []), ("retired_now", []), ("retired_with_parts", []), ("retiring_later", [POSTPONE_OWN])])
    def test_the_piece_offers_it_for_its_parts_or_for_two_of_its_own(self, garage, client, now, case, expected):
        piece = part(garage, "Rueda", bike=garage.gravel)

        def due(name, holder=piece):
            return item_rule(garage, holder, name, calendar_days=30, anchor=at(100))
        if case == "parts":
            piece = garage.shoes  # its cleats, due; no rule of its own
        elif case == "parts_and_two_own":
            piece = garage.shoes
            due("Suela", piece), due("Cordones", piece)
        elif case in ("two_own", "retired", "retired_now", "retiring_later"):
            due("Centrado"), due("Radios")
        elif case == "two_own_and_a_postponed_part":
            due("Centrado"), due("Radios")
            snooze_rule(garage.owner, due("Cambio de disco", part(garage, "Disco 160 mm", parent=piece)), calendar_days=7, at=at(1))
        elif case == "one_own":
            due("Centrado")
            a_rule_up_to_date(garage, piece)
            snooze_rule(garage.owner, change_rule(garage), calendar_days=7, at=at(1))  # on another piece: not one of its parts
        elif case == "one_own_and_one_postponed":
            due("Centrado")
            snooze_rule(garage.owner, due("Radios"), calendar_days=7, at=at(1))  # shown «Pospuesto»: it no longer needs attention
        elif case == "one_own_postponed":
            snooze_rule(garage.owner, due("Centrado"), calendar_days=7, at=at(1))
        elif case == "two_own_postponed":
            for rule in (due("Centrado"), a_rule_up_to_date(garage, piece)):  # one shown «Pospuesto», one ahead of time
                snooze_rule(garage.owner, rule, calendar_days=7, at=at(1))
        elif case == "two_own_used_up":
            for name in ("Centrado", "Radios"):  # 1 day from 5 days ago: they still apply, but hide nothing now
                snooze_rule(garage.owner, a_rule_up_to_date(garage, piece, name), calendar_days=1, at=at(5))
        elif case == "a_part_ahead_not_on_its_chip":
            disc = part(garage, "Disco 160 mm", parent=piece)
            item_rule(garage, disc, "Purgado", calendar_days=30, anchor=None)  # no reference: «Sin datos», graver than up to date
            snooze_rule(garage.owner, a_rule_up_to_date(garage, disc), calendar_days=30, at=at(1))  # ahead of time
        elif case == "a_part_ahead":
            snooze_rule(garage.owner, a_rule_up_to_date(garage, part(garage, "Disco 160 mm", parent=piece)), calendar_days=30, at=at(1))
        elif case == "a_part_uncalculated":
            an_uncalculated_snooze(garage, part(garage, "Disco 160 mm", parent=piece))
        if case == "retired":
            retire_one(garage.owner, piece, at=at(2))
        elif case == "retired_now":
            retire_one(garage.owner, piece, at=NOW)  # at this very instant: already retired, as its page says (D18)
        elif case == "retired_with_parts":
            piece = garage.shoes  # its cleats, due, still inside: only the ORM leaves it so (retiring unmounts them)
            Item.objects.filter(pk=piece.pk).update(retired_at=at(5))
        elif case == "retiring_later":
            retire_one(garage.owner, piece, at=NOW + timedelta(days=10))  # a retirement still to come does not count
        client.force_login(garage.owner)
        response, root = screen(client, piece)
        own = response.context["wears"]
        parts = [row["wear"] for row in response.context["parts"] if row["wear"]]
        if case == "two_own_and_a_postponed_part":
            # The disc's chip says «Pospuesto»: «sus 2 avisos» would be false, the page postpones 3 (and restarts the disc's).
            assert [wear.word for wear in parts] == ["Pospuesto"] and len(target_alerts(garage.owner, piece).offered) == 3
        if case in ("a_part_ahead", "a_part_uncalculated"):
            # Its chip is not «Pospuesto» (a rule up to date): the line comes from the snooze that applies to it.
            assert len(parts) == 1 and parts[0].state != "snoozed" and not parts[0].needs_attention
            assert [alert.wear.rule.item_id for alert in target_alerts(garage.owner, piece).postponed] == [parts[0].rule.item_id]
        if case in ("one_own", "one_own_postponed", "one_own_and_one_postponed"):
            expected_own = {"one_own": (2, 1, 0), "one_own_postponed": (1, 0, 1), "one_own_and_one_postponed": (2, 1, 1)}[case]
            assert (len(own), sum(wear.needs_attention for wear in own), sum(wear.snooze is not None for wear in own)) == expected_own
        if case == "two_own_used_up":
            # Both snoozes apply but are used up: nothing needs attention, and the page still shows them postponed.
            assert [(wear.needs_attention, wear.snooze is not None and not wear.snooze.active) for wear in own] == [(False, True)] * 2
            alerts = target_alerts(garage.owner, piece)
            assert len(alerts.postponed) == 2 and alerts.inactive == alerts.postponed
        if case == "a_part_ahead_not_on_its_chip":
            # The disc's chip is its graver rule, without a snooze: the line comes from its rule postponed ahead of time.
            assert [(wear.state, wear.snooze) for wear in parts] == [("nodata", None)]
            alerts = target_alerts(garage.owner, piece)
            assert len(alerts.latent) == 1 and alerts.postponed == alerts.latent and not alerts.offered
        if case == "retired_now":
            # Two of its own need attention (its panels stay, D18), but its page already counts it as retired.
            assert sum(wear.needs_attention for wear in own) == 2 and target_alerts(garage.owner, piece).retired
        assert entry_lines(client, piece) == expected
        if expected:
            # The line says what its page does: postpone what it offers, or change or stop what it shows postponed.
            page = client.get(page_url(piece)).content.decode()
            if expected == [CHANGE_ALL]:
                assert len(end_forms(page)) == 1
            else:
                assert target_alerts(garage.owner, piece).offered and form_with(page, "presets")
            link = assert_one_line_alone(root, piece)
            panels = [node for node in find_all(root, "section", cls="panel") if "aria-label" in node.attrs]
            usage = [node for node in find_all(root, "section") if node.attrs.get("aria-labelledby") == "usage-title"]
            assert panels and all(position(root, panel) < position(root, link) for panel in panels)
            assert position(root, link) < position(root, usage[0])  # under the panels of its rules
