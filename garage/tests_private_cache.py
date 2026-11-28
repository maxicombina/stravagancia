"""Private Garage pages say `no-store` (garage-054 B7, review finding ACC-05).

Without it, «Atrás» after logging out can show the previous person's page from the history cache of a shared
browser. Every answer to a request with a session carries it: the 200, the 302, the 405 and the 200 of a form with
errors. The public files of the installable app keep their cache. The guard walks every route of garage/urls.py
(garage/test_routes.py), so a new page without the header, or without an object for its pk, fails here by name.
"""
import pytest
from django.test import Client
from django.urls import reverse

from .models import Bike
from .services.ownership import create_inventory
from .test_routes import NOT_WALKED, PUBLIC_ROUTES, garage_world, route_url, walk, walked_routes  # noqa: F401 (fixture)

# Views that keep never_cache under login_required (spec B7 §2: not reordered): without a session their redirect
# to the login goes out before the decorator runs, so it does not say no-store. It carries no private data.
LOGIN_REDIRECT_MAY_BE_STORED = {
    ("garage.maintenance_views", "maintenance_list"), ("garage.maintenance_views", "maintenance_edit"),
    ("garage.maintenance_views", "event_detail"), ("garage.maintenance_views", "maintenance_delete"),
    ("garage.photo_views", "photo_upload"), ("garage.photo_views", "photo_content"), ("garage.photo_views", "photo_delete"),
    ("garage.statistics_views", "statistics_page"), ("garage.statistics_views", "weekly_goal_page"),
}


def says_no_store(response):
    return "no-store" in response.headers.get("Cache-Control", "")


def owner_client(world):
    client = Client(raise_request_exception=False)  # a view that raises is a 500 with the route's name, not a traceback
    client.force_login(world.owner)
    return client


@pytest.mark.django_db
def test_every_private_garage_route_says_no_store(garage_world):
    broken, stored, walked = [], [], []
    for name, _, response in walk(owner_client(garage_world), garage_world.objects):
        walked.append(name)
        if response.status_code in (404, 500):
            broken.append(f"{name}={response.status_code}")
        elif not says_no_store(response):
            stored.append(f"{name}={response.status_code} Cache-Control={response.headers.get('Cache-Control')!r}")
    assert not broken, f"routes the walk could not reach with a real object: {broken}"
    assert not stored, f"{len(stored)} of {len(walked)} private routes lack no-store: {stored}"
    assert len(walked) >= 60, f"the walk reached too few routes: {walked}"


@pytest.mark.django_db
def test_only_the_token_endpoint_is_left_out_of_the_walk(garage_world, settings):
    assert set(NOT_WALKED) == {"strava-sync-all"}
    client = owner_client(garage_world)
    url = reverse("garage:strava-sync-all")
    assert client.get(url).status_code == 404  # disabled without a token, whatever the session
    settings.GARAGE_SYNC_TOKEN = "t" * 64
    response = client.get(url)
    assert response.status_code == 405 and says_no_store(response), response.headers.get("Cache-Control")


@pytest.mark.django_db
@pytest.mark.parametrize("name", sorted(PUBLIC_ROUTES))
@pytest.mark.parametrize("session", [True, False], ids=["with-session", "without-session"])
def test_public_app_files_stay_cacheable(garage_world, name, session):
    client = owner_client(garage_world) if session else Client()
    response = client.get(reverse("garage:" + name))
    assert response.status_code == 200
    assert not says_no_store(response), response.headers.get("Cache-Control")


@pytest.mark.django_db
@pytest.mark.parametrize("name,data,status", [
    ("bike-create", {"name": ""}, 200),  # a form with errors
    ("bike-create", {"name": "Bici nueva", "time_zone": "UTC"}, 302),
    ("category-starter", {}, 302),  # a view that only takes POST
    ("history-manual-create", {}, 200),
])
def test_answers_to_a_post_say_no_store(garage_world, name, data, status):
    response = owner_client(garage_world).post(reverse("garage:" + name), data)
    assert response.status_code == status
    assert says_no_store(response), response.headers.get("Cache-Control")


@pytest.mark.django_db
def test_a_post_to_an_object_says_no_store(garage_world):
    bike = garage_world.objects["bike"]
    response = owner_client(garage_world).post(reverse("garage:bike-edit", args=[bike.pk]), {"name": ""})
    assert response.status_code == 200 and says_no_store(response), response.headers.get("Cache-Control")


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["bike-detail", "usage-ride-detail", "history-run", "history-source-merge",
                                  "usage-profile-detail"])
def test_another_owners_object_is_still_not_found(garage_world, django_user_model, name):
    stranger = django_user_model.objects.create_user(username="route-stranger")
    create_inventory(stranger, Bike, name="Bici ajena")
    client = Client()
    client.force_login(stranger)
    pattern = dict(walked_routes())[name]
    assert client.get(route_url(name, pattern, garage_world.objects)).status_code == 404


@pytest.mark.django_db
def test_login_redirect_says_no_store_where_never_cache_is_on_top(garage_world):
    """Without a session the contract asks nothing (spec B7 §4); this pins where D7.1 puts the decorator."""
    stored = [f"{name}={response.status_code}" for name, pattern, response in walk(Client(), garage_world.objects)
              if not says_no_store(response)
              and (pattern.callback.__module__, pattern.callback.__name__) not in LOGIN_REDIRECT_MAY_BE_STORED]
    assert not stored, f"without a session these answer without no-store: {stored}"
