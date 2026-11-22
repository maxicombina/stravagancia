"""A rule's alert from the phone: register the job or postpone it (garage-034).

Also a bike or a piece at once, with what it carries (garage-053): one page
that postpones every alert it shows, or stops postponing it all.
"""
from types import SimpleNamespace
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .maintenance_views import _uuids
from .models import SNOOZE_AMOUNTS, Bike, Item, MaintenanceRule
from .presentation import thresholds, wear
from .services.lifespan import is_life
from .services.maintenance_due import maintenance_due
from .services.ownership import get_inventory
from .services.snoozes import end_snooze, end_target, snooze_rule, snooze_target, target_alerts
from .snooze_forms import EACH_TENTH, SnoozeForm, presets, target_presets
from .templatetags.garage_ui import item_icon, rule_name
from .timezones import user_time_zone


def target_url(rule):
    return reverse("garage:item-detail", args=[rule.item_id]) if rule.item_id else reverse("garage:bike-detail", args=[rule.bike_id])


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def snooze_edit(request, pk):
    rule = get_inventory(request.user, MaintenanceRule, pk)
    target = rule.item or rule.bike
    name = rule_name(rule)
    back = target_url(rule)
    options = presets(rule)
    form = SnoozeForm()
    if request.method == "POST" and request.POST.get("action") == "end":
        try:
            ended = end_snooze(request.user, rule)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            if ended:
                messages.success(request, f"{name} de {target.name} vuelve a avisar.")
        return redirect(back)
    errors = []  # not tied to the typed amounts (a shortcut, or the rule itself)
    if request.method == "POST":
        preset = request.POST.get("preset")
        amounts, notes = None, ""
        if preset is None:
            form = SnoozeForm(request.POST)
            if form.is_valid():
                amounts, notes = form.amounts, form.cleaned_data["notes"]
        elif preset in options:
            amounts = options[preset][1]
        else:
            errors.append("Elige uno de los atajos.")
        if amounts is not None:
            try:
                saved = snooze_rule(request.user, rule, notes=notes, **{key: amounts.get(key) for key in SNOOZE_AMOUNTS})
            except ValidationError as error:
                errors.extend(error.messages)
            else:
                messages.success(request, f"{name} de {target.name}: pospuesto {thresholds(saved, separator=' o ')}, lo primero que llegue.")
                return redirect(back)
    due = next((due for due in maintenance_due(request.user) if due.rule.pk == rule.pk), None)
    if due is None:  # deleted meanwhile
        raise Http404
    target_param = {"item" if rule.item_id else "bike": target.pk, "type": rule.service_type_id}
    edit_url = reverse("garage:item-lifespan", args=[rule.item_id]) if is_life(rule) else reverse("garage:maintenance-rule-edit", args=[rule.pk])
    return render(request, "garage/snooze.html", {
        "form": form, "errors": errors, "rule": rule, "target": target, "name": name, "w": wear(due),
        "presets": [(key, label, thresholds(SimpleNamespace(**{field: values.get(field) for field in SNOOZE_AMOUNTS}), separator=" o "))
                    for key, (label, values) in options.items()],
        "icon": item_icon(target) if rule.item_id else "bike", "title": f"Aviso: {name}", "back_url": back, "back_label": target.name,
        "event_url": reverse("garage:service-event-create") + "?" + urlencode(target_param), "edit_url": edit_url,
        "tab": "workshop", "user_tz": user_time_zone(request)})


TARGETS = {"bike": Bike, "item": Item}


def _amounts_text(values):
    return thresholds(SimpleNamespace(**{field: values.get(field) for field in SNOOZE_AMOUNTS}), separator=" o ")


def _postponed(target, created, each_tenth):
    """«Gravel: pospuestos 2 avisos, 7 días, lo primero que llegue.» (garage-053 D20)."""
    covered = "pospuesto 1 aviso" if len(created) == 1 else f"pospuestos {len(created)} avisos"
    amounts = "el 10 % de cada regla" if each_tenth else thresholds(created[0], separator=" o ")  # the same for all
    return f"{target.name}: {covered}, {amounts}, lo primero que llegue."


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def target_snooze(request, kind, pk):
    """Postpone at once what needs attention in a bike or a piece and in what it carries, or stop postponing it all."""
    target = get_inventory(request.user, TARGETS[kind], pk)
    back = reverse(f"garage:{kind}-detail", args=[target.pk])
    options = target_presets()
    form = SnoozeForm()
    errors = []  # not tied to the typed amounts: a shortcut, the list shown, a rule or the target itself
    if request.method == "POST" and request.POST.get("action") == "end":
        try:
            ended = end_target(request.user, target)
        except ValidationError as error:  # retired meanwhile: the page says so, and nothing closed
            errors.extend(error.messages)
        else:
            if ended:
                messages.success(request, f"{target.name}: ya no queda nada pospuesto.")
            else:
                messages.info(request, f"{target.name} no tenía nada pospuesto.")
            return redirect(back)
    elif request.method == "POST":
        preset = request.POST.get("preset")
        values, notes = None, ""
        if preset is None:
            form = SnoozeForm(request.POST)
            if form.is_valid():
                values, notes = {"amounts": {key: form.amounts.get(key) for key in SNOOZE_AMOUNTS}}, form.cleaned_data["notes"]
        elif preset in options:
            amounts = options[preset][1]
            values = {"each_tenth": True} if amounts is None else {"amounts": amounts}
        else:
            errors.append("Elige uno de los atajos.")
        if values is not None:
            try:
                created = snooze_target(request.user, target, shown=_uuids(request.POST.getlist("shown_rules")), notes=notes, **values)
            except ValidationError as error:
                errors.extend(error.messages)
            else:
                messages.success(request, _postponed(target, created, "each_tenth" in values))
                return redirect(back)
    alerts = target_alerts(request.user, target)  # after a refused save, the list as it is now
    return render(request, "garage/target_snooze.html", {
        "kind": kind, "target": alerts.target, "alerts": alerts, "form": form, "errors": errors,
        "restarts": any(alert.wear.snooze is not None for alert in alerts.offered),
        "presets": [(key, label, EACH_TENTH[1] if amounts is None else _amounts_text(amounts)) for key, (label, amounts) in options.items()],
        "icon": "bike" if kind == "bike" else item_icon(alerts.target), "here": alerts.target.pk if kind == "bike" else None,
        "title": "Posponer avisos", "back_url": back, "back_label": target.name})
