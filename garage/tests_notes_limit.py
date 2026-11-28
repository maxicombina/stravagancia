"""Notes have a maximum length (garage-054 B6, review finding ENT-03).

Before, no `notes` of the phone forms had a limit but montar pieza (500) and posponer (200): one request stored
2.5 MB of notes. Now every other page takes at most 5,000 characters, counting a line break as one even when the
browser sends it as \\r\\n. More is refused with «Como máximo 5000 caracteres.» under «Notas», nothing is saved, and
the text comes back whole for the person to shorten it: there is no `maxlength` on the page, which would cut a pasted
text without a word. The correction of a ride only checks the notes it corrects (D6.5).

Each page is filled as a browser would: what the page already shows, plus what a person types. The pages are found
by walking every route of garage/urls.py (garage/test_routes.py), so a new page with notes and no case here fails.
"""
import random

import pytest
from django import forms
from django.db import connection
from django.test import Client

from .maintenance_forms import SpanishWebMixin, limit_notes
from .models import (Bike, Category, Installation, Item, MaintenanceRule, Ride, ServiceEvent, ServiceType,
                     UsageBaseline, UsageProfile)
from .services.rides import correct_ride
from .test_html import find_all, parse
from .test_routes import garage_world, route_url, walk, walked_routes  # noqa: F401 (fixture)

TOO_LONG = "Como máximo 5000 caracteres."
# Pages whose notes have a lower limit of their own, kept as it was.
OWN_LIMITS = {"item-part-create": 500, "maintenance-rule-snooze": 200, "bike-snooze": 200, "item-snooze": 200}


def _id(name):
    return lambda objects: str(objects[name].pk)


# Route: (the model it writes, what a person types besides the notes, on top of what the page already shows).
NOTES_ROUTES = {
    "bike-create": (Bike, lambda o: {"name": "Bici nueva"}),
    "bike-edit": (Bike, lambda o: {}),
    "item-create": (Item, lambda o: {"name": "Cubierta", "category": _id("category")(o)}),
    "item-edit": (Item, lambda o: {}),
    "item-used-create": (Item, lambda o: {"name": "Cubierta usada", "category": _id("category")(o)}),
    "category-create": (Category, lambda o: {"name": "Categoría nueva"}),
    "category-edit": (Category, lambda o: {}),
    # Before the open mount of the walk's item, so it does not overlap it.
    "installation-create": (Installation, lambda o: {"bike": _id("bike")(o), "started_at": "2025-01-01T10:00",
                                                     "ended_at": "2025-06-01T10:00"}),
    "installation-edit": (Installation, lambda o: {}),
    "baseline-create": (UsageBaseline, lambda o: {"metric": "distance_m", "scope": "lifetime", "cut_at": "2026-01-05T10:00",
                                                  "amount": "5", "source": "manual"}),
    "baseline-edit": (UsageBaseline, lambda o: {}),
    "service-type-create": (ServiceType, lambda o: {"name": "Tipo nuevo"}),
    "service-type-edit": (ServiceType, lambda o: {}),
    "service-event-create": (ServiceEvent, lambda o: {"item": _id("item")(o), "service_type": _id("service-type")(o)}),
    "service-event-edit": (ServiceEvent, lambda o: {}),
    # On the bike: the walk's item already has a rule of that type.
    "maintenance-rule-create": (MaintenanceRule, lambda o: {"bike": _id("bike")(o), "service_type": _id("service-type")(o),
                                                            "distance_km": "1000"}),
    "maintenance-rule-edit": (MaintenanceRule, lambda o: {}),
    "usage-profile-create": (UsageProfile, lambda o: {"name": "Perfil nuevo"}),
    "usage-profile-revise": (UsageProfile, lambda o: {}),
    "usage-profile-history": (UsageProfile, lambda o: {"at": "2026-01-01T10:00:00", "confirm_history": "on"}),
    "history-manual-create": (Ride, lambda o: {"started_at": "2026-02-01T10:00"}),
    "history-manual-edit": (Ride, lambda o: {"notes_mode": "set", "confirm_history": "on"}),
}


@pytest.fixture
def world(garage_world):
    """The walk's objects, with the rule of its item due now (by calendar): the pages that postpone a bike or a piece
    only show their form, and its notes, when something needs attention."""
    MaintenanceRule.objects.filter(pk=garage_world.objects["maintenance-rule"].pk).update(calendar_days=1)
    return garage_world


def owner_client(world):
    client = Client(raise_request_exception=False)
    client.force_login(world.owner)
    return client


def url_of(route, world):
    return route_url(route, dict(walked_routes())[route], world.objects)


def notes_form(html):
    """The form of the page that has the notes."""
    found = [form for form in find_all(parse(html), "form") if find_all(form, name="notes")]
    assert len(found) == 1, f"{len(found)} forms with notes"
    return found[0]


def _text(node):
    return "".join(child if isinstance(child, str) else _text(child) for child in node.children)


def page_values(response):
    """What a browser sends from the form with the notes when nothing is touched."""
    assert response.status_code == 200, response.status_code
    values = {}
    form = notes_form(response.content.decode())
    for control in find_all(form):
        name, attrs = control.attrs.get("name"), control.attrs
        if not name or "disabled" in attrs:
            continue
        if control.tag == "input" and attrs.get("type", "text") not in ("submit", "button", "image", "reset", "file"):
            if attrs.get("type") in ("checkbox", "radio"):
                if "checked" in attrs:
                    values.setdefault(name, []).append(attrs.get("value", "on"))  # "" is a value
            else:
                values[name] = attrs.get("value", "")
        elif control.tag == "textarea":
            text = _text(control)
            values[name] = text[1:] if text.startswith("\n") else text  # a browser drops the newline after the tag
        elif control.tag == "select":
            options = find_all(control, "option")
            chosen = [option.attrs.get("value", _text(option)) for option in options if "selected" in option.attrs]
            if "multiple" in attrs:
                values[name] = chosen
            elif chosen or options:
                values[name] = chosen[-1] if chosen else options[0].attrs.get("value", _text(options[0]))
    return values


def notes_control(response):
    return next(control for control in find_all(notes_form(response.content.decode()), name="notes"))


def rows(model, owner):
    return list(model.objects.filter(owner=owner).order_by("pk").values())


def post_notes(world, route, notes, **typed):
    client = owner_client(world)
    model, person = NOTES_ROUTES[route]
    url = url_of(route, world)
    data = {**page_values(client.get(url)), **person(world.objects), **typed, "notes": notes}
    return client.post(url, data)


def lines_of(total, sep):
    """A text of `total` characters when each `sep` counts as one, with no blank at either end."""
    lines = ["x" * 99] * (total // 100)
    lines[-1] = "x" * (total - 99 * (len(lines) - 1) - (len(lines) - 1))
    return sep.join(lines)


def same_text(stored, sent):
    return stored.replace("\r\n", "\n") == sent.replace("\r\n", "\n")


@pytest.mark.django_db
@pytest.mark.parametrize("route", NOTES_ROUTES)
def test_notes_of_5001_characters_are_refused(world, route):
    model = NOTES_ROUTES[route][0]
    before = rows(model, world.owner)
    response = post_notes(world, route, "n" * 5001)
    assert response.status_code == 200, response.status_code
    assert response.context["form"].errors == {"notes": [TOO_LONG]}
    assert rows(model, world.owner) == before
    assert _text(notes_control(response)).strip("\n") == "n" * 5001  # whole, for the person to shorten it


@pytest.mark.django_db
@pytest.mark.parametrize("notes", ["5000", "5000-crlf", "empty"])
@pytest.mark.parametrize("route", NOTES_ROUTES)
def test_notes_of_5000_characters_are_saved(world, route, notes):
    model = NOTES_ROUTES[route][0]
    text = {"5000": "n" * 5000, "5000-crlf": lines_of(5000, "\r\n"), "empty": ""}[notes]
    response = post_notes(world, route, text)
    errors = response.context["form"].errors if response.context and "form" in response.context else None
    assert response.status_code == 302, errors
    if text:
        assert any(same_text(row["notes"], text) for row in rows(model, world.owner))


@pytest.mark.django_db
@pytest.mark.parametrize("route", ["bike-create", "history-manual-edit"])
def test_a_line_break_counts_as_one_character(world, route):
    text = lines_of(5001, "\r\n")
    assert len(text) == 5050 and len(text.replace("\r\n", "\n")) == 5001
    response = post_notes(world, route, text)
    assert response.status_code == 200 and response.context["form"].errors == {"notes": [TOO_LONG]}


@pytest.mark.django_db
def test_a_long_saved_note_must_be_shortened_to_edit(world):
    """P2 (a): a note saved before the limit, by the importer or in the admin, has to be shortened when the object is edited."""
    bike = world.objects["bike"]
    Bike.objects.filter(pk=bike.pk).update(notes="l" * 6000)
    client = owner_client(world)
    url = url_of("bike-edit", world)
    page = client.get(url)
    response = client.post(url, page_values(page))
    assert response.status_code == 200 and response.context["form"].errors == {"notes": [TOO_LONG]}
    bike.refresh_from_db()
    assert bike.notes == "l" * 6000


@pytest.mark.django_db
@pytest.mark.parametrize("mode", ["keep", "source"])
def test_a_ride_correction_keeping_a_long_note_is_not_blocked(world, mode):
    """D6.5: with «Mantener» or «Quitar corrección manual», the notes sent are not saved, so their length is not checked."""
    owner, ride = world.owner, world.objects["manual_ride"]
    correct_ride(owner, ride.pk, notes="l" * 6000)
    client = owner_client(world)
    url = url_of("history-manual-edit", world)
    page = client.get(url)
    assert _text(notes_control(page)).strip("\n") == "l" * 6000
    response = client.post(url, {**page_values(page), "distance_m_mode": "set", "distance_m": "12345",
                                 "notes_mode": mode, "confirm_history": "on"})
    assert response.status_code == 302, response.context["form"].errors if response.context else None
    ride.refresh_from_db()
    assert ride.distance_m == 12345
    assert ride.notes == ("l" * 6000 if mode == "keep" else "")


@pytest.mark.django_db
def test_what_one_request_can_store(world):
    """Measured in the local test PostgreSQL: notes without repetition cost their full size on disk."""
    noise = "".join(random.Random(3).choices("abcdefghijklmnopqrstuvwxyz0123456789", k=2_500_000))
    response = post_notes(world, "bike-create", noise, name="Ruido")
    bike = Bike.objects.filter(owner=world.owner, name="Ruido").first()
    stored = 0
    if bike is not None:
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT pg_column_size(notes) FROM {Bike._meta.db_table} WHERE id = %s", [bike.pk])
            stored = cursor.fetchone()[0]
    assert stored <= 20_000, f"one POST (answer {response.status_code}) stored {stored:,} bytes of notes"


@pytest.mark.django_db
def test_five_thousand_emojis_are_saved(world):
    """Characters are counted, not bytes: 5,000 emojis are taken, and take at most 20,000 bytes."""
    emojis = "".join(random.Random(5).choices([chr(code) for code in range(0x1F600, 0x1F650)], k=5000))
    response = post_notes(world, "bike-create", emojis, name="Emojis")
    assert response.status_code == 302
    bike = Bike.objects.get(owner=world.owner, name="Emojis")
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT length(notes), octet_length(notes) FROM {Bike._meta.db_table} WHERE id = %s", [bike.pk])
        assert cursor.fetchone() == (5000, 20_000)


@pytest.mark.django_db
def test_every_page_with_notes_is_covered(world):
    with_notes, cut = set(), []
    for name, _, response in walk(owner_client(world), world.objects):
        if not response.headers.get("Content-Type", "").startswith("text/html"):
            continue  # the export, a photo
        controls = find_all(parse(response.content.decode()), name="notes")
        if controls:
            with_notes.add(name)
        if name in NOTES_ROUTES:
            cut += [name for control in controls if "maxlength" in control.attrs]
    assert with_notes == set(NOTES_ROUTES) | set(OWN_LIMITS)
    assert not cut, f"a maxlength would cut a pasted text without a word (D6.1): {cut}"


@pytest.mark.django_db
@pytest.mark.parametrize("route,limit", OWN_LIMITS.items())
def test_own_lower_limits_are_kept(world, route, limit):
    client = owner_client(world)
    url = url_of(route, world)
    response = client.post(url, {**page_values(client.get(url)), "notes": "n" * 5001})
    assert response.status_code == 200
    assert response.context["form"].errors["notes"] == [f"Como máximo {limit} caracteres."]


def test_limiting_the_notes_again_still_says_it_once():
    class NotesForm(SpanishWebMixin, forms.Form):
        notes = forms.CharField(required=False, widget=forms.Textarea)

    form = NotesForm({"notes": "n" * 5001})
    limit_notes(form)
    assert form.errors == {"notes": [TOO_LONG]}
    assert NotesForm({"notes": "n" * 5000}).is_valid()
