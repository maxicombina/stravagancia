"""Private HTML access to usage defaults, versions and per-ride exceptions."""
from urllib.parse import urlencode
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Prefetch, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from .models import ActivitySource, Bike, Item, Ride, UsageOverride, UsageProfile
from .ordering import by_name, positions
from .services.ownership import get_inventory, scoped_inventory
from .services.usage_profiles import resolve_ride_usage, delete_usage_override
from .usage_forms import ProfileWebForm, OverrideWebForm
from .views import search_text, show_errors, form_page


def items_by_name():
    """A profile's items as they are listed: in Spanish order (garage-047 F10), not by Item.Meta.ordering."""
    return Prefetch('items', queryset=by_name(Item.objects.all()))


@never_cache
@login_required
@require_http_methods(['GET'])
def profile_list(request):
    query = scoped_inventory(request.user, UsageProfile).select_related('bike').prefetch_related(items_by_name()).order_by('-started_at', '-pk')
    page = Paginator(query, 20).get_page(request.GET.get('page'))
    return render(request, 'garage/usage_profiles.html', {'title': 'Perfiles de uso', 'page': page,
                                                         'back_url': reverse('garage:more'), 'back_label': 'Más'})


@never_cache
@login_required
@require_http_methods(['GET'])
def profile_detail(request, pk):
    profile = get_inventory(request.user, UsageProfile, pk)
    versions = scoped_inventory(request.user, UsageProfile).filter(series_id=profile.series_id).prefetch_related(items_by_name()).order_by('started_at', 'pk')
    return render(request, 'garage/usage_profile.html', {'title': profile.name, 'profile': profile, 'versions': versions,
                                                        'back_url': reverse('garage:usage-profile-list'), 'back_label': 'Perfiles de uso'})


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def profile_edit(request, pk=None, correction=False):
    profile = get_inventory(request.user, UsageProfile, pk) if pk else None
    form = ProfileWebForm(request.POST if request.method == 'POST' else None,
                          user=request.user, profile=profile, correction=correction)
    if request.method == 'POST' and form.is_valid():
        try:
            saved = form.save()
        except ValidationError as error:
            # Service fields use started_at, whereas the web form uses at.
            if hasattr(error, 'error_dict') and 'started_at' in error.error_dict:
                error.error_dict['at'] = error.error_dict.pop('started_at')
            show_errors(form, error)
        else:
            messages.success(request, 'Perfil guardado. Las excepciones por salida se conservan.')
            return redirect('garage:usage-profile-detail', pk=saved.pk)
    back = reverse('garage:usage-profile-detail', args=[profile.pk]) if profile else reverse('garage:usage-profile-list')
    title = 'Corregir versión histórica' if correction else ('Nueva versión del perfil' if profile else 'Crear perfil de uso')
    return form_page(request, form, title, back,
        'Los cambios ordinarios crean una vigencia desde ahora o futura. Aplicar o corregir el histórico requiere fecha y confirmación explícitas; puede cambiar el material de salidas pasadas.')


def resolved_context(request, ride):
    resolution = resolve_ride_usage(request.user, ride.pk)
    items = by_name(scoped_inventory(request.user, Item).filter(pk__in=resolution.item_ids))
    return resolution, items


def ride_filters(q, pending, bike):
    """The filters of Salidas as query parameters; an empty search is no filter."""
    return {**({'q': q} if q else {}), **({'pending': '1'} if pending else {}), **({'bike': bike.pk} if bike else {})}


def ride_list_url(filters):
    url = reverse('garage:usage-ride-list')
    return f'{url}?{urlencode(filters)}' if filters else url


@never_cache
@login_required
@require_http_methods(['GET'])
def ride_list(request):
    q = search_text(request)
    pending = request.GET.get('pending') == '1'
    rides = scoped_inventory(request.user, Ride).select_related('bike').order_by('-started_at', '-pk')
    if pending:
        from .services.home import pending_rides
        rides = pending_rides(request.user).select_related('bike').order_by('-started_at', '-pk')
    bike = None
    if 'bike' in request.GET:
        # Own bike only; foreign or malformed identifiers are 404.
        try:
            bike = get_inventory(request.user, Bike, UUID(request.GET['bike']))
        except ValueError:
            raise Http404 from None
        rides = rides.filter(bike=bike)
    if q:
        rides = rides.filter(Q(name__icontains=q) | Q(sport_type__icontains=q))
    page = Paginator(rides, 20).get_page(request.GET.get('page'))
    # One locked resolver snapshot for the whole page instead of one per row.
    from .services.ride_review import resolve_rides
    resolutions = resolve_rides(request.user, list(page))
    names = {item.pk: item for item in by_name(scoped_inventory(request.user, Item).filter(
        pk__in={pk for resolution in resolutions.values() for pk in resolution.item_ids}))}
    rank = positions(names.values())  # each row's gear in the Spanish order of that query (garage-047 F10)
    from .services.strava_sources import ride_origins
    origins = ride_origins(request.user, [ride.pk for ride in page])
    rows = [{'ride': ride, 'resolution': resolutions[ride.pk], 'origin': origins[ride.pk][0], 'duplicate': origins[ride.pk][1],
             'items': sorted((names[pk] for pk in resolutions[ride.pk].item_ids), key=lambda item: rank[item.pk])}
            for ride in page]
    return render(request, 'garage/usage_rides.html', {'title': 'Salidas', 'tab': 'rides', 'rows': rows, 'pending': pending, 'bike': bike,
                   'has_strava': any('Strava' in row['origin'] for row in rows),
                   'page': page, 'q': q, 'query': urlencode({'q': q, **ride_filters(q, pending, bike)}),
                   # Each link changes one filter and keeps the others; without «page», it goes back to the first one.
                   'only_pending_url': f'?{urlencode(ride_filters(q, True, bike))}',
                   'all_rides_url': ride_list_url(ride_filters(q, False, bike)),
                   'without_bike_url': ride_list_url(ride_filters(q, pending, None))})


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def ride_detail(request, pk):
    ride = get_inventory(request.user, Ride, pk)
    form = OverrideWebForm(request.POST if request.method == 'POST' else None, user=request.user, ride=ride)
    if request.method == 'POST' and form.is_valid():
        try:
            form.save()
        except ValidationError as error:
            show_errors(form, error)
        else:
            messages.success(request, 'Excepción guardada.')
            return redirect('garage:usage-ride-detail', pk=ride.pk)
    resolution, items = resolved_context(request, ride)
    overrides = by_name(scoped_inventory(request.user, UsageOverride).filter(ride=ride).select_related('item'), 'item__name')
    sources = list(scoped_inventory(request.user, ActivitySource).filter(ride=ride).order_by('source_kind', 'started_at', 'pk'))
    active = [source for source in sources if source.withdrawn_at is None]
    from .services.strava_sources import origin_label
    from .presentation import ride_speed
    return render(request, 'garage/usage_ride.html', {'title': ride.name or 'Salida propia', 'ride': ride, 'tab': 'rides',
                   'speed': ride_speed(ride),
                   'back_url': reverse('garage:ride-review', args=[ride.pk]), 'back_label': 'Revisión',
                   'resolution': resolution, 'items': items, 'overrides': overrides, 'form': form,
                   'sources': sources, 'can_separate': len(active) > 1, 'has_strava': any(s.source_kind == 'strava' for s in sources),
                   'origin': origin_label({source.source_kind for source in active}) if active else ('Manual' if ride.manual_overrides else 'Sin fuentes activas')})


@never_cache
@login_required
@require_POST
def override_delete(request, pk):
    override = get_inventory(request.user, UsageOverride, pk)
    ride_id = override.ride_id
    delete_usage_override(request.user, pk)
    messages.success(request, 'Excepción eliminada. Vuelven a aplicarse perfiles y montajes vigentes.')
    return redirect('garage:usage-ride-detail', pk=ride_id)
