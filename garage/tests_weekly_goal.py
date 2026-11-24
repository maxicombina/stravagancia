"""garage-051 B13: the weekly km goal with history, its service and its page (spec D21, §6.5, §7).

The service and the form are imported inside each test through a fixture, so that every test
fails on its own, for its own reason, before they exist.
"""
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .models import WeeklyGoal
from .services.ownership import InventoryWriteError
from .services.statistics import statistics
from .test_html import find_all, parse, visible_text
from .tests_maintenance import data  # noqa: F401 (fixture)

MADRID = ZoneInfo("Europe/Madrid")
BUENOS_AIRES = ZoneInfo("America/Argentina/Buenos_Aires")
UTC = dt_timezone.utc
UTC_ZONE = ZoneInfo("UTC")  # the services take a ZoneInfo or its name, as weekly_buckets
# Mondays well in the past: a goal is never set in the future. Madrid is UTC+1 until 29 March 2026.
W0 = date(2026, 3, 2)
ERROR = "Escribe los km de una semana, de 1 a 2.000, con un decimal como mucho."
HELP = ("De lunes a domingo, con todas tus salidas. Vale desde esta semana; las anteriores conservan el objetivo que tenían. "
        "El primero vale también para las semanas anteriores.")


@pytest.fixture
def service():
    from .services import goals
    return goals


def week(n):
    """The Monday n weeks after W0."""
    return W0 + timedelta(weeks=n)


def local(day, hour=12, minute=0, *, zone=MADRID):
    return datetime.combine(day, time(hour, minute), tzinfo=zone)


def km(value):
    return Decimal(str(value)) * 1000


def rows(owner):
    return [(goal.valid_from, goal.distance_m) for goal in WeeklyGoal.objects.filter(owner=owner)]


def writes(queries):
    return [q["sql"] for q in queries if q["sql"].lstrip().split()[0].upper() in {"INSERT", "UPDATE", "DELETE"}]


def goal(day, metres):
    return SimpleNamespace(valid_from=day, distance_m=None if metres is None else Decimal(metres))


# --- Which Monday a goal starts on (D21, §7) ---

@pytest.mark.parametrize("instant, monday", [
    # Sunday at 23:30 in Madrid is still the week that ends...
    (local(date(2026, 3, 8), 23, 30), date(2026, 3, 2)),
    # ...and Monday at 00:30 in Madrid, still Sunday in UTC, is already the new one.
    (local(date(2026, 3, 9), 0, 30), date(2026, 3, 9)),
])
def test_setting_writes_this_weeks_monday_in_the_viewers_zone(data, service, instant, monday):
    service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=instant)
    assert rows(data.owner) == [(monday, km(65))]
    # The same instant seen from Buenos Aires: Sunday evening, the week of 2 March.
    service.set_weekly_goal(data.other, km(65), tz=BUENOS_AIRES, at=instant)
    assert rows(data.other) == [(date(2026, 3, 2), km(65))]


def test_monday_half_past_midnight_in_madrid_is_sunday_in_utc():
    # What the second case above relies on: in UTC it is still Sunday, so a Monday taken in UTC would be the 2nd.
    assert local(date(2026, 3, 9), 0, 30).astimezone(UTC).weekday() == 6


def test_a_future_instant_is_refused(data, service):
    later = datetime.now(UTC) + timedelta(days=8)
    with pytest.raises(InventoryWriteError):
        service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=later)
    assert rows(data.owner) == []


# --- One row per week, and the history (D21) ---

def test_changing_twice_in_a_week_keeps_one_row(data, service):
    service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(week(0), 0, 5))
    service.set_weekly_goal(data.owner, km(70), tz=MADRID, at=local(week(0) + timedelta(days=6), 23, 55))
    assert rows(data.owner) == [(week(0), km(70))]


def test_a_double_submit_writes_one_row(data, service):
    service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(week(0)))
    with CaptureQueriesContext(connection) as queries:
        service.set_weekly_goal(data.owner, km("65.0"), tz=MADRID, at=local(week(0), 12, 1))
    assert rows(data.owner) == [(week(0), km(65))]
    assert writes(queries) == []
    # The same goal a week later is still in force: nothing to write either.
    with CaptureQueriesContext(connection) as queries:
        service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(week(1)))
    assert rows(data.owner) == [(week(0), km(65))] and writes(queries) == []


def test_a_change_next_week_keeps_the_history(data, service):
    service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(week(0) + timedelta(days=2)))
    service.set_weekly_goal(data.owner, km(80), tz=MADRID, at=local(week(1) + timedelta(days=1)))
    assert rows(data.owner) == [(week(0), km(65)), (week(1), km(80))]
    goals = list(WeeklyGoal.objects.filter(owner=data.owner))
    assert [service.goal_of_week(goals, monday) for monday in (week(-5), week(0), week(1), week(9))] == [km(65), km(65), km(80), km(80)]
    assert service.current_weekly_goal(data.owner, tz=MADRID, at=local(week(0) + timedelta(days=6), 23)) == km(65)
    assert service.current_weekly_goal(data.owner, tz=MADRID, at=local(week(1))) == km(80)


def test_clearing_means_no_goal_from_this_week(data, service):
    # Clearing without a goal writes nothing.
    with CaptureQueriesContext(connection) as queries:
        service.set_weekly_goal(data.owner, None, tz=MADRID, at=local(week(0)))
    assert rows(data.owner) == [] and writes(queries) == []
    service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(week(0)))
    service.set_weekly_goal(data.owner, None, tz=MADRID, at=local(week(2) + timedelta(days=3)))
    assert rows(data.owner) == [(week(0), km(65)), (week(2), None)]
    current = [service.current_weekly_goal(data.owner, tz=MADRID, at=local(week(n))) for n in (0, 1, 2, 5)]
    assert current == [km(65), km(65), None, None]
    # Clearing it again, then or later, writes nothing.
    with CaptureQueriesContext(connection) as queries:
        service.set_weekly_goal(data.owner, None, tz=MADRID, at=local(week(2) + timedelta(days=4)))
        service.set_weekly_goal(data.owner, None, tz=MADRID, at=local(week(4)))
    assert rows(data.owner) == [(week(0), km(65)), (week(2), None)] and writes(queries) == []


def test_clearing_the_first_goal_in_its_week_leaves_no_rows(data, service):
    service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(week(0), 9))
    service.set_weekly_goal(data.owner, None, tz=MADRID, at=local(week(0) + timedelta(days=4), 20))
    assert rows(data.owner) == []
    # As if it had never been set: the next first goal covers the earlier weeks again.
    service.set_weekly_goal(data.owner, km(70), tz=MADRID, at=local(week(8)))
    assert rows(data.owner) == [(week(8), km(70))]
    assert service.goal_of_week(list(WeeklyGoal.objects.filter(owner=data.owner)), week(0)) == km(70)
    # In pair: set one week and cleared the next, both rows stay, 65 and no goal.
    service.set_weekly_goal(data.other, km(65), tz=MADRID, at=local(week(0)))
    service.set_weekly_goal(data.other, None, tz=MADRID, at=local(week(1)))
    assert rows(data.other) == [(week(0), km(65)), (week(1), None)]


class TestALaterRowFromAnotherZone:
    # Monday 9 March at 00:30 in Madrid is Sunday 8 March at 23:30 in UTC: a row of the 9th, then a save
    # from UTC, where the week in progress is still the one of the 2nd.
    MADRID_MONDAY = local(date(2026, 3, 9), 0, 30)
    FROM_UTC = MADRID_MONDAY + timedelta(minutes=5)

    def test_a_later_row_from_another_zone_is_superseded(self, data, service):
        service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=self.MADRID_MONDAY)
        assert rows(data.owner) == [(date(2026, 3, 9), km(65))]
        service.set_weekly_goal(data.owner, km(70), tz=UTC_ZONE, at=self.FROM_UTC)
        assert rows(data.owner) == [(date(2026, 3, 2), km(70))]

    def test_the_same_goal_from_the_earlier_week_also_moves_it(self, data, service):
        # The first row covers the earlier weeks, so the 2nd already reads 65; the later row still goes.
        service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=self.MADRID_MONDAY)
        service.set_weekly_goal(data.owner, km(65), tz=UTC_ZONE, at=self.FROM_UTC)
        assert rows(data.owner) == [(date(2026, 3, 2), km(65))]

    def test_clearing_from_the_earlier_week_removes_it(self, data, service):
        service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=self.MADRID_MONDAY)
        service.set_weekly_goal(data.owner, None, tz=UTC_ZONE, at=self.FROM_UTC)
        assert rows(data.owner) == []
        # With an earlier goal, clearing keeps it and writes «no goal» on the 2nd instead.
        service.set_weekly_goal(data.other, km(50), tz=MADRID, at=local(date(2026, 2, 2)))
        service.set_weekly_goal(data.other, km(65), tz=MADRID, at=self.MADRID_MONDAY)
        service.set_weekly_goal(data.other, None, tz=UTC_ZONE, at=self.FROM_UTC)
        assert rows(data.other) == [(date(2026, 2, 2), km(50)), (date(2026, 3, 2), None)]


# --- A past instant never rewrites a later history ---
# The page saves «now», read under the lock, so no row can start more than a week after the
# week in progress (a change of zone moves the Monday by one week at most). Only a caller that
# passes a past `at`, as a seed writing a history, meets one: it never goes, whatever is saved.

def saved(owner):
    return list(WeeklyGoal.objects.filter(owner=owner).values_list("pk", "valid_from", "distance_m", "updated_at"))


def test_a_past_instant_keeps_the_later_history(data, service):
    service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(week(0)))
    service.set_weekly_goal(data.owner, km(80), tz=MADRID, at=local(week(2)))  # two weeks later: no zone does that
    service.set_weekly_goal(data.owner, km(90), tz=MADRID, at=local(week(5)))
    before = saved(data.owner)
    # The goal already in force that week (also before the first goal, or between two): nothing to write, and the later rows stay.
    with CaptureQueriesContext(connection) as queries:
        service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(week(0), 13))
        service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(week(-3)))
        service.set_weekly_goal(data.owner, km(80), tz=MADRID, at=local(week(3)))
    assert writes(queries) == [] and saved(data.owner) == before
    # Another goal, or none, would rewrite the later weeks: refused, and nothing changes. In week 3 the only
    # later row starts exactly two weeks after it.
    for monday in (week(0), week(3)):
        for metres in (km(70), None):
            with pytest.raises(InventoryWriteError):
                service.set_weekly_goal(data.owner, metres, tz=MADRID, at=local(monday, 13))
            assert saved(data.owner) == before


def test_clearing_before_the_first_goal_keeps_the_history(data, service):
    # Without an earlier row, clearing deletes this week's row; never the ones of a later week.
    service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(week(3)))
    service.set_weekly_goal(data.owner, km(80), tz=MADRID, at=local(week(6)))
    before = saved(data.owner)
    with pytest.raises(InventoryWriteError):
        service.set_weekly_goal(data.owner, None, tz=MADRID, at=local(week(0)))
    assert saved(data.owner) == before


def test_replaying_a_history_changes_nothing(data, service):
    # A seed run twice with the same calls, oldest first: the second run writes nothing.
    calls = [(week(0), km(65)), (week(3), km(70)), (week(6), None), (week(9), km(80))]
    for monday, metres in calls:
        service.set_weekly_goal(data.owner, metres, tz=MADRID, at=local(monday))
    assert rows(data.owner) == [(week(0), km(65)), (week(3), km(70)), (week(6), None), (week(9), km(80))]
    before = saved(data.owner)
    with CaptureQueriesContext(connection) as queries:
        for monday, metres in calls:
            service.set_weekly_goal(data.owner, metres, tz=MADRID, at=local(monday, 18))
    assert writes(queries) == [] and saved(data.owner) == before


# --- The goal of each week (D21) ---

def test_the_goal_of_each_week(service):
    goals = [goal(week(0), 65000), goal(week(2), None), goal(week(4), 80000)]
    assert service.goal_of_week([], week(0)) is None
    # Before the first row, the first one (the first goal also holds backwards).
    assert service.goal_of_week(goals, week(-1)) == service.goal_of_week(goals, week(-30)) == Decimal(65000)
    # A row holds from its own Monday (≤), until the next one.
    assert [service.goal_of_week(goals, week(n)) for n in range(6)] == [Decimal(65000), Decimal(65000), None, None,
                                                                        Decimal(80000), Decimal(80000)]
    # By date, not by instant: any day of a week asks with its Monday, and the Sunday before still has the earlier goal.
    assert service.goal_of_week(goals, week(4) - timedelta(days=1)) is None


# --- The field (§6.5, R2-08) ---

@pytest.mark.parametrize("typed, value", [("1", Decimal(1)), ("2000", Decimal(2000)), ("1.500,5", Decimal("1500.5")),
                                          ("65,5", Decimal("65.5")), ("  65 ", Decimal(65))])
def test_bounds_and_precision_accepts(typed, value):
    from .statistics_forms import WeeklyGoalForm
    form = WeeklyGoalForm({"km": typed})
    assert form.is_valid(), form.errors
    assert form.cleaned_data["km"] == value


@pytest.mark.parametrize("typed", ["0", "-1", "2000,1", "2.000,1", "65,25", "0,25", "0,5"])
def test_bounds_and_precision_refuses(typed):
    from .statistics_forms import WeeklyGoalForm
    form = WeeklyGoalForm({"km": typed})
    assert not form.is_valid()
    # One message, even when the value breaks two rules at once (0,25: below 1 and two decimals).
    assert form.errors["km"] == [ERROR]


def test_bounds_and_precision_ambiguous_and_others():
    from .statistics_forms import WeeklyGoalForm
    # «2.000» could be two thousand or two: the app's own decimal field asks, and never reads 2 km.
    assert WeeklyGoalForm({"km": "2.000"}).errors["km"][0].startswith("¿Miles o decimales?")
    assert WeeklyGoalForm({"km": "abc"}).errors["km"] == ["Introduce un número."]
    assert WeeklyGoalForm({"km": ""}).errors["km"] == ["Este campo es obligatorio."]
    field = WeeklyGoalForm()["km"]
    assert field.label == "Km por semana" and field.help_text == HELP
    assert 'inputmode="decimal"' in str(field) and 'type="text"' in str(field)


def test_the_service_takes_exact_metres(data, service):
    for wrong in (65000.0, True):
        with pytest.raises(InventoryWriteError):
            service.set_weekly_goal(data.owner, wrong, tz=MADRID, at=local(week(0)))
    for out_of_range in (km("0.999"), km("2000.001")):
        with pytest.raises(InventoryWriteError):
            service.set_weekly_goal(data.owner, out_of_range, tz=MADRID, at=local(week(0)))
    assert rows(data.owner) == []
    service.set_weekly_goal(data.owner, 65500, tz=MADRID, at=local(week(0)))
    assert rows(data.owner) == [(week(0), Decimal(65500))]


# --- Owners and Estadísticas ---

def test_another_users_goal_is_never_read(data, service):
    service.set_weekly_goal(data.other, km(65), tz=MADRID, at=local(week(0)))
    assert service.current_weekly_goal(data.owner, tz=MADRID, at=local(week(0))) is None
    assert statistics(data.owner, weekly_goals=True).weekly_goals == ()
    # The same figure as someone else's is no reason to skip writing one's own.
    service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(week(0)))
    assert rows(data.owner) == [(week(0), km(65))]
    # Clearing one's own first goal deletes one's own row only.
    service.set_weekly_goal(data.owner, None, tz=MADRID, at=local(week(0), 13))
    assert rows(data.owner) == [] and rows(data.other) == [(week(0), km(65))]
    # A goal of someone else in an earlier week does not make one's own clearing write «no goal».
    service.set_weekly_goal(data.other, km(70), tz=MADRID, at=local(week(3)))
    service.set_weekly_goal(data.owner, km(90), tz=MADRID, at=local(week(5)))
    service.set_weekly_goal(data.owner, None, tz=MADRID, at=local(week(5), 13))
    assert rows(data.owner) == []


def test_statistics_reads_the_goals_only_when_asked(data, service):
    service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(week(0)))
    service.set_weekly_goal(data.owner, km(80), tz=MADRID, at=local(week(3)))
    service.set_weekly_goal(data.other, km(99), tz=MADRID, at=local(week(1)))
    with CaptureQueriesContext(connection) as without:
        plain = statistics(data.owner)
    with CaptureQueriesContext(connection) as asked:
        report = statistics(data.owner, weekly_goals=True)
    assert plain.weekly_goals is None
    assert [(g.valid_from, g.distance_m) for g in report.weekly_goals] == [(week(0), km(65)), (week(3), km(80))]
    assert len(asked) == len(without) + 1
    # More goals, the same queries.
    for n in range(4, 30):
        service.set_weekly_goal(data.owner, km(100 + n), tz=MADRID, at=local(week(n)))
    with CaptureQueriesContext(connection) as many:
        assert len(statistics(data.owner, weekly_goals=True).weekly_goals) == 28
    assert len(many) == len(asked)
    # In the same snapshot as the rides: read under the owner's lock.
    assert locked_before_goals(asked)


def locked_before_goals(queries):
    sql = [query["sql"] for query in queries]
    lock = next(i for i, text in enumerate(sql) if "FOR UPDATE" in text and "auth_user" in text)
    read = next(i for i, text in enumerate(sql) if text.lstrip().startswith("SELECT") and '"garage_weeklygoal"' in text)
    return lock < read


@pytest.mark.parametrize("call", ["set", "current"])
def test_the_week_and_the_goals_are_read_under_the_owners_lock(data, service, monkeypatch, call):
    # D21: the Monday comes from «now» read after the lock, so two saves in a row never write two weeks out of order.
    seen = []
    with CaptureQueriesContext(connection) as queries:
        def now():
            seen.append(any("FOR UPDATE" in query["sql"] for query in queries.captured_queries))
            return local(week(0)).astimezone(UTC)
        monkeypatch.setattr("django.utils.timezone.now", now)
        if call == "set":
            service.set_weekly_goal(data.owner, km(65), tz=MADRID)
        else:
            assert service.current_weekly_goal(data.owner, tz=MADRID) is None
    assert seen and all(seen) and locked_before_goals(queries)
    if call == "set":
        assert rows(data.owner) == [(week(0), km(65))]


# --- The page (§6.5) ---

NOW = local(date(2026, 3, 11), 12)  # Wednesday: the week of Monday 9 March
URL = "/garage/statistics/weekly-goal/"


@pytest.fixture
def now(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.now", lambda: NOW.astimezone(UTC))
    return NOW


def page(client, owner, *, login=True):
    if login:
        client.force_login(owner)
    response = client.get(URL)
    assert response.status_code == 200
    return parse(response.content.decode())


def remove_section(root):
    return find_all(root, "section", cls="sec card danger-zone")


class TestThePage:
    def test_the_url(self):
        assert reverse("garage:statistics-goal") == URL

    def test_login_methods_cache_and_csrf(self, data, client, now):
        response = client.get(URL)
        assert response.status_code == 302 and "login" in response.url
        assert client.post(URL, {"km": "65"}).status_code == 302 and rows(data.owner) == []
        client.force_login(data.owner)
        response = client.get(URL)
        assert response.status_code == 200 and "no-store" in response.headers["Cache-Control"]
        assert client.put(URL).status_code == 405 and client.delete(URL).status_code == 405
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(data.owner)
        assert strict.post(URL, {"km": "65"}).status_code == 403
        assert strict.post(URL, {"action": "remove"}).status_code == 403
        assert rows(data.owner) == []

    def test_without_a_goal(self, data, client, now):
        client.force_login(data.owner)
        with CaptureQueriesContext(connection) as queries:
            root = page(client, data.owner, login=False)
        assert writes(queries) == []
        assert visible_text(find_all(root, "h1")[0]) == "Objetivo semanal"
        form = find_all(root, "form", cls="form", method="post")
        assert len(form) == 1
        field = find_all(form[0], "input", name="km")[0]
        assert field.attrs.get("value", "") == "" and field.attrs["inputmode"] == "decimal"
        assert visible_text(find_all(form[0], "label")[0]) == "Km por semana"
        assert visible_text(find_all(form[0], cls="help")[0]) == HELP
        bar = find_all(form[0], cls="actionbar")
        assert len(bar) == 1
        assert [visible_text(node) for node in find_all(bar[0], "button", type="submit")] == ["Guardar objetivo"]
        cancel = find_all(bar[0], "a")
        assert [(visible_text(node), node.attrs["href"]) for node in cancel] == [("Cancelar", reverse("garage:statistics"))]
        # In pair with test_with_a_goal: no «Quitar» without a goal.
        assert remove_section(root) == [] and "Quitar objetivo" not in visible_text(root)

    def test_a_get_with_the_post_fields_writes_nothing(self, data, client, now, service):
        # GET never writes, not even with the fields of either form in the query string.
        service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(date(2026, 3, 9)))
        client.force_login(data.owner)
        with CaptureQueriesContext(connection) as queries:
            for fields in ({"action": "remove"}, {"km": "80"}, {"action": "remove", "km": "80"}):
                response = client.get(URL, fields)
                assert response.status_code == 200, fields
                # The page as without them: the goal in force, and no error.
                root = parse(response.content.decode())
                assert find_all(root, "input", name="km")[0].attrs["value"] == "65" and find_all(root, cls="errorlist") == []
        assert writes(queries) == [] and rows(data.owner) == [(date(2026, 3, 9), km(65))]

    def test_with_a_goal(self, data, client, now, service):
        service.set_weekly_goal(data.owner, km("65.5"), tz=MADRID, at=local(date(2026, 3, 2)))
        root = page(client, data.owner)
        assert find_all(root, "input", name="km")[0].attrs["value"] == "65,5"
        sections = remove_section(root)
        assert len(sections) == 1
        assert visible_text(find_all(sections[0], "h2")[0]) == "Quitar"
        assert "Desde esta semana no tendrás objetivo; las anteriores conservan el suyo." in visible_text(sections[0])
        forms = find_all(sections[0], "form", method="post")
        assert len(forms) == 1 and "data-busy" in forms[0].attrs
        assert find_all(forms[0], "input", type="hidden", name="action")[0].attrs["value"] == "remove"
        buttons = find_all(forms[0], "button", cls="btn danger")
        assert [visible_text(node) for node in buttons] == ["Quitar objetivo"]
        # The remove form is not the main form: the double-submit guard covers it through data-busy.
        assert "form" not in forms[0].attrs.get("class", "").split()

    def test_a_week_without_goal_has_nothing_to_remove(self, data, client, now, service):
        service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(date(2026, 2, 2)))
        service.set_weekly_goal(data.owner, None, tz=MADRID, at=local(date(2026, 3, 9)))
        root = page(client, data.owner)
        assert find_all(root, "input", name="km")[0].attrs.get("value", "") == "" and remove_section(root) == []

    @pytest.mark.parametrize("typed, metres, said", [("65,5", Decimal(65500), "65,5"), ("1.500,5", Decimal(1500500), "1.500,5"),
                                                     ("2000", Decimal(2000000), "2.000"), ("65", Decimal(65000), "65")])
    def test_saving_goes_back_to_statistics_with_the_message(self, data, client, now, typed, metres, said):
        client.force_login(data.owner)
        response = client.post(URL, {"km": typed})
        assert response.status_code == 302 and response.url == reverse("garage:statistics")
        assert rows(data.owner) == [(date(2026, 3, 9), metres)]
        shown = parse(client.get(response.url).content.decode())
        assert [visible_text(node) for node in find_all(shown, cls="messages")] == [f"Objetivo semanal: {said} km desde esta semana."]

    def test_a_double_submit_writes_one_row(self, data, client, now):
        client.force_login(data.owner)
        assert client.post(URL, {"km": "65"}).status_code == 302
        with CaptureQueriesContext(connection) as queries:
            assert client.post(URL, {"km": "65,0"}).status_code == 302
        assert rows(data.owner) == [(date(2026, 3, 9), km(65))]
        assert [sql for sql in writes(queries) if "garage_weeklygoal" in sql] == []

    def test_removing(self, data, client, now, service):
        service.set_weekly_goal(data.owner, km(50), tz=MADRID, at=local(date(2026, 2, 2)))
        service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(date(2026, 3, 9)))
        client.force_login(data.owner)
        response = client.post(URL, {"action": "remove"})
        assert response.status_code == 302 and response.url == reverse("garage:statistics")
        assert rows(data.owner) == [(date(2026, 2, 2), km(50)), (date(2026, 3, 9), None)]
        shown = parse(client.get(response.url).content.decode())
        assert [visible_text(node) for node in find_all(shown, cls="messages")] == ["Sin objetivo semanal desde esta semana."]
        # Removing the first goal in its own week leaves no rows at all.
        service.set_weekly_goal(data.other, km(65), tz=MADRID, at=local(date(2026, 3, 9)))
        client.force_login(data.other)
        assert client.post(URL, {"action": "remove", "km": "80"}).status_code == 302
        assert rows(data.other) == []

    def test_errors_keep_the_page_and_write_nothing(self, data, client, now, service):
        service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(date(2026, 3, 9)))
        client.force_login(data.owner)
        for typed, message in (("2.000", "¿Miles o decimales?"), ("65,25", ERROR), ("0", ERROR), ("", "Este campo es obligatorio.")):
            response = client.post(URL, {"km": typed})
            assert response.status_code == 200, typed
            root = parse(response.content.decode())
            assert visible_text(find_all(root, cls="errorlist")[0]).startswith(message), typed
            # What was typed stays, and so does «Quitar».
            assert find_all(root, "input", name="km")[0].attrs.get("value", "") == typed and len(remove_section(root)) == 1
        assert rows(data.owner) == [(date(2026, 3, 9), km(65))]

    def test_the_viewers_zone_decides_the_week(self, data, client, monkeypatch):
        # Monday 9 March at 00:30 in Madrid: still Sunday 8 March in Buenos Aires.
        monkeypatch.setattr("django.utils.timezone.now", lambda: local(date(2026, 3, 9), 0, 30).astimezone(UTC))
        client.force_login(data.owner)
        client.post(URL, {"km": "65"})
        assert rows(data.owner) == [(date(2026, 3, 9), km(65))]
        client.cookies["garage_tz"] = "America/Argentina/Buenos_Aires"
        client.post(URL, {"km": "70"})
        # From Buenos Aires the week in progress is the one of the 2nd: the later row goes (D21).
        assert rows(data.owner) == [(date(2026, 3, 2), km(70))]
        root = page(client, data.owner)
        assert find_all(root, "input", name="km")[0].attrs["value"] == "70"

    def test_another_users_goal_is_never_shown(self, data, client, now, service):
        service.set_weekly_goal(data.other, km(65), tz=MADRID, at=local(date(2026, 3, 9)))
        root = page(client, data.owner)
        assert find_all(root, "input", name="km")[0].attrs.get("value", "") == "" and remove_section(root) == []
        client.post(URL, {"action": "remove"})
        assert rows(data.other) == [(date(2026, 3, 9), km(65))]

    def test_query_budget(self, data, client, now, service):
        first = date(2025, 10, 20)  # twenty Mondays up to the 2nd of March, before NOW
        service.set_weekly_goal(data.owner, km(65), tz=MADRID, at=local(first))
        client.force_login(data.owner)
        with CaptureQueriesContext(connection) as one:
            assert client.get(URL).status_code == 200
        for n in range(1, 20):
            service.set_weekly_goal(data.owner, km(65 + n), tz=MADRID, at=local(first + timedelta(weeks=n)))
        assert len(rows(data.owner)) == 20
        with CaptureQueriesContext(connection) as many:
            assert client.get(URL).status_code == 200
        assert len(one) == len(many) <= PAGE_QUERIES


PAGE_QUERIES = 7  # measured in B13: session, user, savepoint, actor, lock, goals, release
