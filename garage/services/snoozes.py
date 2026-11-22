"""Postpone a rule's alert by km, hours, rides, days or elevation, whichever comes first (garage-034, garage-030 phase 3).

A snooze starts now and never rewrites history. It remembers the rule's
reference at that moment: when the reference changes (an intervention, also a
backdated one, or another anchor) the count restarted and the snooze no longer
applies. It also ends when its first amount is reached (both computed in
services.maintenance_due), by hand, when another snooze of the rule replaces it,
or when the rule moves to another target or type.

A bike or an item is postponed at once (garage-053) by postponing, in one
transaction and from one instant, each rule of it and of what is mounted in it
that needs attention: one ordinary snooze per rule, nothing new stored.
"""
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from garage.models import SNOOZE_AMOUNTS, Bike, Item, MaintenanceRule, MaintenanceSnooze
from garage.presentation import ATTENTION, by_severity, wear
from .baselines import _instant
from .home import HomeAlert, _retired
from .lifespan import is_life
from .maintenance import maintenance_reference
from .maintenance_due import maintenance_due
from .ownership import InventoryWriteError, _lock_owner, get_inventory
from .parts import ScopeChanged, _rules, _scope


def _open(owner, rule):
    return MaintenanceSnooze.objects.filter(owner=owner, rule=rule, ended_at__isnull=True).first()


def _close(snooze, at):
    snooze.ended_at = at
    snooze.full_clean()
    snooze.save(update_fields=["ended_at", "updated_at"])


def _when(at):
    """`at` or now, read after taking the owner lock: a request that waited for it never goes back in time."""
    now = timezone.now()
    at = now if at is None else _instant(at, "at")
    if at > now:
        raise InventoryWriteError({"__all__": "Un aplazamiento empieza ahora: no puede ser futuro."})
    return at


def open_snooze(actor, rule):
    """The rule's open record (it may already be used up or no longer apply), or None."""
    with transaction.atomic():
        owner = _lock_owner(actor)
        return _open(owner, get_inventory(owner, MaintenanceRule, getattr(rule, "pk", rule)))


def snooze_rule(actor, rule, *, distance_m=None, moving_time_s=None, ride_count=None, calendar_days=None, elevation_gain_m=None,
                at=None, notes=""):
    """Postpone one owned rule from `at` (now). An open snooze of the rule ends at that instant."""
    if at is not None:
        _instant(at, "at")
    amounts = {"distance_m": distance_m, "moving_time_s": moving_time_s, "ride_count": ride_count, "calendar_days": calendar_days,
               "elevation_gain_m": elevation_gain_m}
    if all(value is None for value in amounts.values()):
        raise InventoryWriteError({"__all__": "Indica cuántos km, horas, salidas, días o metros de desnivel quieres posponer."})
    try:
        with transaction.atomic():
            owner = _lock_owner(actor)
            at = _when(at)
            rule = get_inventory(owner, MaintenanceRule, getattr(rule, "pk", rule))
            event, reference = maintenance_reference(owner, rule, at=at)
            if reference is None:
                raise InventoryWriteError({"__all__": "La regla aún no cuenta desde ninguna fecha: no hay aviso que posponer."})
            history = MaintenanceSnooze.objects.filter(owner=owner, rule=rule).aggregate(start=Max("started_at"), end=Max("ended_at"))
            latest = max((value for value in history.values() if value is not None), default=None)
            if latest is not None and at < latest:
                raise InventoryWriteError({"__all__": "Ya hay un aplazamiento posterior: un aplazamiento nuevo empieza después."})
            previous = _open(owner, rule)
            if previous is not None:
                _close(previous, at)
            snooze = MaintenanceSnooze(owner=owner, rule=rule, started_at=at, notes=notes, reference_at=reference,
                                       reference_event_id=event.pk if event else None, **amounts)
            try:
                snooze.full_clean()
            except ValidationError as error:
                raise InventoryWriteError(error.error_dict) from error
            snooze.save()
            return snooze
    except IntegrityError as error:
        name = getattr(getattr(error.__cause__, "diag", None), "constraint_name", "") or ""
        if name.startswith("garage_snooze_"):
            raise InventoryWriteError({"__all__": "No se pudo posponer: vuelve a intentarlo."}) from error
        raise


def end_snooze(actor, rule, *, at=None):
    """Stop postponing: the alert is shown again. Returns whether a snooze was open."""
    if at is not None:
        _instant(at, "at")
    with transaction.atomic():
        owner = _lock_owner(actor)
        at = _when(at)
        snooze = _open(owner, get_inventory(owner, MaintenanceRule, getattr(rule, "pk", rule)))
        if snooze is None:
            return False
        if at < snooze.started_at:
            raise InventoryWriteError({"__all__": "No puede terminar antes de empezar."})
        _close(snooze, at)
        return True


def close_moved(owner, rule, at):
    """A rule moved to another target or type: its open snooze belonged to the old alert. Caller holds the lock."""
    snooze = _open(owner, rule)
    if snooze is not None:
        _close(snooze, max(at, snooze.started_at))


@dataclass(frozen=True)
class TargetAlerts:
    """A bike or an item and what is mounted in it at `at`: what postponing it at once covers (garage-053).

    Every list holds HomeAlert, in the order of the bike screen (the gravest first).
    """
    target: object
    retired: bool
    offered: tuple  # each rule whose real state needs attention, postponed or not: what is postponed at once
    postponed: tuple  # each rule a snooze applies to, whatever its state: snoozed, latent and inactive
    snoozed: tuple  # shown «Pospuesto»
    latent: tuple  # active ahead of time on a rule that does not warn now: if it falls due meanwhile, it will not warn
    inactive: tuple  # used up, uncalculated or to review: hiding nothing now
    calm: int  # in progress or up to date, without the latent ones
    nodata: int  # without data, without the latent ones
    usage_pending: bool  # an offered piece's usage is still to be calculated
    shown: tuple  # the rule ids of `offered`, as the page sends them back


def _target(owner, target):
    return get_inventory(owner, Bike if isinstance(target, Bike) else Item, target.pk)


def _retired_error(target, verb):
    word = "retirada" if isinstance(target, Bike) else "retirado"
    return InventoryWriteError({"__all__": f"{target.name} está {word}: no se {verb} en bloque."})


def _place(rule, parent, target):
    """«bici» on a bike's rule; nothing on the target and its direct parts; «sobre {parent}» deeper."""
    if rule.bike_id:
        return "bici"
    return "" if parent is None or parent == target else f"sobre {parent.name}"


def target_alerts(actor, target, *, at=None):
    """What needs attention, and what is postponed, in an owned bike or item and in what is mounted in it at `at`. No writes."""
    with transaction.atomic():
        owner = _lock_owner(actor)
        at = _instant(timezone.now() if at is None else at, "at")
        target = _target(owner, target)
        pairs = _rules(owner, _scope(owner, target, at))  # a retired target has an empty scope
        dues = {due.rule.pk: due for due in maintenance_due(owner, at=at)} if pairs else {}
    parents = {rule.pk: parent for rule, parent in pairs}
    alerts = [HomeAlert(item_wear, _place(item_wear.rule, parents[item_wear.rule.pk], target))
              for item_wear in by_severity([wear(dues[rule.pk]) for rule, _ in pairs])]
    offered = tuple(alert for alert in alerts if alert.wear.real_state in ATTENTION)
    postponed = tuple(alert for alert in alerts if alert.wear.snooze is not None)
    latent = tuple(alert for alert in postponed if alert.wear.snooze.active and alert.wear.real_state not in ATTENTION)
    ahead = {alert.wear.rule.pk for alert in latent}
    rest = [alert for alert in alerts if alert.wear.rule.pk not in ahead]
    return TargetAlerts(
        target=target, retired=_retired(target, at), offered=offered, postponed=postponed,
        snoozed=tuple(alert for alert in postponed if alert.wear.state == "snoozed"), latent=latent,
        inactive=tuple(alert for alert in postponed if not alert.wear.snooze.active),
        calm=sum(alert.wear.state in {"progress", "current"} for alert in rest), nodata=sum(alert.wear.state == "nodata" for alert in rest),
        usage_pending=any(alert.wear.rule.item_id is not None and not alert.wear.due.materialization_current for alert in offered),
        shown=tuple(alert.wear.rule.pk for alert in offered))


def snooze_target(actor, target, *, shown, amounts=None, each_tenth=False, notes="", at=None):
    """Postpone from `at` (now) every alert that `target_alerts` offers: all or nothing, each as `snooze_rule` does.

    Exactly one of `amounts` (SNOOZE_AMOUNTS keys, common to all) or `each_tenth`
    (each rule its own «10 %»). `shown` are the rule ids the person saw: if what
    needs attention now differs, ScopeChanged and nothing is saved. Returns the
    snoozes created, all with the same start.
    """
    if amounts and set(amounts) - set(SNOOZE_AMOUNTS):
        raise TypeError("Unsupported snooze amount.")
    given = amounts is not None and any(value is not None for value in amounts.values())
    if given == bool(each_tenth):
        raise InventoryWriteError({"__all__": "Indica cuántos km, horas, salidas, días o metros de desnivel quieres posponer."})
    if at is not None:
        _instant(at, "at")
    from garage.snooze_forms import presets  # a rule's «10 %», the same as on its own page
    with transaction.atomic():
        owner = _lock_owner(actor)
        at = _when(at)  # one instant for every rule, read once after the lock
        target = _target(owner, target)
        if _retired(target, at):
            raise _retired_error(target, "pospone")
        current = target_alerts(owner, target, at=at)
        if set(current.shown) != set(shown):
            raise ScopeChanged({"__all__": "Lo que avisa ha cambiado desde que abriste la página: revisa la lista y vuelve a posponer."})
        if not current.offered:
            raise InventoryWriteError({"__all__": "Nada que posponer: no hay avisos vencidos, para revisar ni próximos."})
        created = []
        for alert in current.offered:
            rule = alert.wear.rule
            values = presets(rule)["tenth"][1] if each_tenth else amounts
            try:
                created.append(snooze_rule(owner, rule, at=at, notes=notes, **values))
            except InventoryWriteError as error:  # leaving the transaction undoes the rules already postponed
                label = f"{alert.target.name} · {'Vida útil' if is_life(rule) else rule.service_type.name}: "
                raise InventoryWriteError({"__all__": [label + message for message in error.messages]}) from error
        return tuple(created)


def end_target(actor, target, *, at=None):
    """Stop postponing everything in an owned bike or item and in what is mounted in it at `at` (now).

    Closes every open snooze of those rules, whatever its state, never before its
    start, and returns how many. A retired target is refused and nothing closes:
    retiring does not end snoozes, and its scope would be empty.
    """
    if at is not None:
        _instant(at, "at")
    with transaction.atomic():
        owner = _lock_owner(actor)
        at = _when(at)
        target = _target(owner, target)
        if _retired(target, at):
            raise _retired_error(target, "deja de posponer")
        rules = [rule.pk for rule, _ in _rules(owner, _scope(owner, target, at))]
        snoozes = list(MaintenanceSnooze.objects.filter(owner=owner, rule_id__in=rules, ended_at__isnull=True))
        for snooze in snoozes:
            _close(snooze, max(at, snooze.started_at))
        return len(snoozes)


__all__ = ["SNOOZE_AMOUNTS", "TargetAlerts", "close_moved", "end_snooze", "end_target", "open_snooze", "snooze_rule", "snooze_target",
           "target_alerts"]
