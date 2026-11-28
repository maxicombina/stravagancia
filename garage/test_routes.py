"""Every route of garage/urls.py with a real object behind each pk, for tests that walk the whole app (garage-054).

Not collected by pytest: `python_files` only takes tests.py and tests_*.py. A test module imports the fixture
(`from .test_routes import garage_world  # noqa: F401 (fixture)`) and walks with `walk`. A route whose pk has no
entry in ROUTE_OBJECTS makes `walk` raise with its name, so a new page cannot be skipped in silence.
"""
from datetime import datetime, timezone as dt_timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.urls import URLPattern, reverse

from . import urls as garage_urls
from .models import (Bike, Category, Item, MaintenanceRule, Photo, PhotoStorageObject, ServiceEvent, ServiceType,
                     StravaGear, UsageOverride)
from .services.baselines import record_baseline
from .services.installations import create_installation
from .services.maintenance import save_maintenance
from .services.ownership import create_inventory
from .services.rides import create_import_run, create_manual_ride, import_fit_session
from .services.usage_profiles import create_profile_history
from .storage import new_photo_key

# Files of the installable app: cacheable on purpose, read without a session by the service worker.
PUBLIC_ROUTES = frozenset({"manifest", "service-worker", "offline"})
# Routes a walk with a session does not visit, each with its reason.
NOT_WALKED = {"strava-sync-all": "answers 404 without its token by design (no session) and already says never_cache"}

# The object of `garage_world` each route's pk points at, by route name.
ROUTE_OBJECTS = {
    "ride-review": "fit_ride", "ride-review-preview": "fit_ride",
    **{f"{kind}-{page}": kind for kind in ("bike", "item") for page in ("detail", "edit", "retire", "reactivate")},
    "category-detail": "category", "category-edit": "category",
    "installation-create": "item", "baseline-create": "item", "item-lifespan": "item", "item-part-create": "item",
    "installation-edit": "installation", "installation-close": "installation", "installation-replace": "installation",
    "installation-transfer": "installation",
    "baseline-edit": "reading",
    "usage-profile-detail": "profile", "usage-profile-revise": "profile", "usage-profile-history": "profile",
    "usage-ride-detail": "fit_ride", "usage-override-delete": "override",
    "history-run": "run", "history-cancel": "run", "history-manual-edit": "manual_ride",
    "history-source-withdraw": "source", "history-source-separate": "source", "history-source-merge": "source",
    "history-source-keep": "source",
    "strava-gear": "gear",
    "bike-photo-create": "bike", "item-photo-create": "item", "service-event-photo-create": "service-event",
    "photo-content": "photo", "photo-replace": "photo", "photo-delete": "photo",
    "service-event-detail": "service-event", "maintenance-rule-snooze": "maintenance-rule",
    "bike-snooze": "bike", "item-snooze": "item",
    **{f"{kind}-{page}": kind for kind in ("service-type", "service-event", "maintenance-rule") for page in ("edit", "delete")},
}


def instant(day):
    return datetime(2026, 1, day, 10, tzinfo=dt_timezone.utc)


@pytest.fixture
def garage_world(db, django_user_model):
    """An owner with one object of each kind a Garage route takes by pk."""
    owner = django_user_model.objects.create_user(username="route-walker")
    category = create_inventory(owner, Category, name="Categoría de prueba")
    bike = create_inventory(owner, Bike, name="Bici de prueba")
    item = create_inventory(owner, Item, name="Cadena de prueba", category=category)
    installation = create_installation(owner, item=item, bike=bike, started_at=instant(1))
    reading = record_baseline(owner, item=item, metric="distance_m", scope="lifetime", cut_at=instant(2), value=Decimal("1"))
    kind = save_maintenance(owner, ServiceType, name="Engrase de prueba")
    event = save_maintenance(owner, ServiceEvent, item=item, service_type=kind, performed_at=instant(3))
    rule = save_maintenance(owner, MaintenanceRule, item=item, service_type=kind, distance_m=Decimal("1000"), anchor_at=instant(1))
    manual_ride = create_manual_ride(owner, started_at=instant(5), name="Salida manual", sport_type="cycling", bike=bike.pk)
    fit_ride, source = import_fit_session(owner, file_hash="e" * 64, session_index=0, parser_version="synthetic",
                                          observations={"started_at": instant(6), "sport_type": "cycling"})
    profile = create_profile_history(owner, items=[item], name="Perfil de prueba", started_at=instant(1), sport_type="cycling")
    override = UsageOverride.objects.create(owner=owner, ride=fit_ride, item=item, action="include")
    gear = StravaGear.objects.create(owner=owner, gear_id="b1", name="Bici en Strava")
    stored = PhotoStorageObject.objects.create(owner=owner, key=new_photo_key(), state="live", size_bytes=100, width=10,
                                               height=10, sha256="a" * 64)
    photo = Photo.objects.create(owner=owner, bike=bike, storage_object=stored)
    objects = {"bike": bike, "item": item, "category": category, "installation": installation, "reading": reading,
               "service-type": kind, "service-event": event, "maintenance-rule": rule, "manual_ride": manual_ride,
               "fit_ride": fit_ride, "source": source, "profile": profile, "run": create_import_run(owner),
               "override": override, "gear": gear, "photo": photo}
    return SimpleNamespace(owner=owner, objects=objects)


def garage_routes():
    """(name, pattern) of every route of garage/urls.py, in order."""
    for pattern in garage_urls.urlpatterns:
        assert isinstance(pattern, URLPattern), f"not a plain route: {pattern!r}"
        yield pattern.name, pattern


def walked_routes():
    """The routes a walk visits: all but the public app files and NOT_WALKED."""
    return [(name, pattern) for name, pattern in garage_routes() if name not in PUBLIC_ROUTES and name not in NOT_WALKED]


def route_url(name, pattern, objects):
    keys = list(pattern.pattern.converters)
    if not keys:
        return reverse("garage:" + name)
    if name not in ROUTE_OBJECTS:
        raise LookupError(f"{name}: its pk has no object in ROUTE_OBJECTS (garage/test_routes.py)")
    return reverse("garage:" + name, kwargs={keys[0]: objects[ROUTE_OBJECTS[name]].pk})


def walk(client, objects, routes=None):
    """GET each route (by default, every walked one) with `client`; yields (name, pattern, response)."""
    for name, pattern in routes if routes is not None else walked_routes():
        yield name, pattern, client.get(route_url(name, pattern, objects))
