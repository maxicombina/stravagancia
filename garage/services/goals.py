"""Weekly km goal with history (garage-051, spec D21 and §6.5).

A row holds from its Monday (a local date in the viewer's zone) until the next row; a week
before the first row takes the first one, so the first goal also holds backwards. A NULL
distance is «no goal from this Monday», and the first row always has one.
"""
from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from garage.models import WeeklyGoal
from .baselines import _instant
from .ownership import InventoryWriteError, _lock_owner
from .weekly import current_monday


def goal_of_week(goals, monday):
    """Metres of the goal of the week starting on `monday`, or None. Pure: the owner's rows already read."""
    goals = list(goals)
    if not goals:
        return None
    held = [goal for goal in goals if goal.valid_from <= monday]
    row = max(held, key=lambda goal: goal.valid_from) if held else min(goals, key=lambda goal: goal.valid_from)
    return row.distance_m


def _this_monday(at, tz):
    # Read after the owner's lock: what is saved is the week in progress then, never a future one.
    now = timezone.now()
    instant = now if at is None else _instant(at, "at")
    if instant > now:
        raise InventoryWriteError({"at": "El objetivo vale desde la semana en curso, nunca desde una futura."})
    return current_monday(instant, tz if isinstance(tz, ZoneInfo) else ZoneInfo(tz))


def current_weekly_goal(actor, *, tz, at=None):
    """Metres of the goal of the week in progress in `tz`, or None."""
    with transaction.atomic():
        owner = _lock_owner(actor)
        return goal_of_week(WeeklyGoal.objects.filter(owner=owner), _this_monday(at, tz))


def set_weekly_goal(actor, distance_m, *, tz, at=None):
    """The goal from this week on, in metres; None removes it from this week on. Earlier weeks keep theirs.

    Writes nothing when that goal already holds this week. A row of next Monday (only after
    a change of zone near Monday midnight) goes: the last save rules from this week. A row
    of a Monday after that only comes from an earlier call with a later `at` (a zone moves
    the Monday by one week at most): it is history, so a change before it is refused.
    """
    if distance_m is not None and (isinstance(distance_m, bool) or not isinstance(distance_m, (int, Decimal))):
        raise InventoryWriteError({"distance_m": "Indica los metros con un decimal exacto, nunca un float."})
    with transaction.atomic():
        owner = _lock_owner(actor)
        monday = _this_monday(at, tz)
        goals = list(WeeklyGoal.objects.filter(owner=owner))
        later = [goal for goal in goals if monday < goal.valid_from <= monday + timedelta(weeks=1)]
        if not later and goal_of_week(goals, monday) == distance_m:
            return
        if any(goal.valid_from > monday + timedelta(weeks=1) for goal in goals):
            raise InventoryWriteError({"at": "Ya hay un objetivo desde una semana posterior; el historial no se reescribe."})
        if later:
            WeeklyGoal.objects.filter(owner=owner, pk__in=[goal.pk for goal in later]).delete()
        row = next((goal for goal in goals if goal.valid_from == monday), None)
        if distance_m is None and not any(goal.valid_from < monday for goal in goals):
            # Nothing earlier to keep: back to no rows, so that the next first goal covers the earlier weeks again.
            if row is not None:
                row.delete()
            return
        row = row or WeeklyGoal(owner=owner, valid_from=monday)
        row.distance_m = distance_m
        try:
            row.full_clean()
        except ValidationError as error:
            raise InventoryWriteError(error.message_dict) from error
        row.save()
