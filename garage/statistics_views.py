from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db.models import Count, Q, Sum
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from .charts import line_chart, trend
from .local_forms import localize
from .maintenance_forms import _shown
from .models import ServiceEvent
from .presentation import LARGE_RING, _floor_percent, number, quantity, ring
from .services.goals import current_weekly_goal, goal_of_week, set_weekly_goal
from .services.monthly import SHORT_MONTHS, monthly_usage
from .services.ownership import InventoryWriteError, scoped_inventory
from .services.statistics import statistics
from .services.weekly import weekly_buckets
from .statistics_forms import StatisticsForm, WeeklyGoalForm
from .timezones import user_time_zone

PERIODS = (("12m", "12 meses"), ("year", "Este año"), ("last", "Año pasado"), ("all", "Todo"))
# What the monthly chart sums (garage-030 phase 3): ?chart=elevation switches it to metres of climbing.
CHARTS = {"km": ("Km", "distance_m", {}),
          "elevation": ("Desnivel", "elevation_gain_m", {"unit": "m", "divisor": Decimal(1), "title": "Desnivel (m)", "measure": "desnivel"})}
# The chart by month or, in the periods that end now, by week: its last WEEKS (garage-051 D20).
GROUPS = (("month", "Por mes"), ("week", "Por semana"))
WEEKLY_PERIODS = ("12m", "year", "all")
WEEKS = 12
LEGACY = ("bike", "category", "item", "started_from", "started_to", "time_zone")
TOP_ITEMS = 8
KM = Decimal(1000)
# How an earlier week went (garage-051 D23), when only one of them is told: «Semana anterior: cumplido.».
ONE_WEEK = {"met": "cumplido.", "missed": "no cumplido.", "unknown": "sin saber (hay salidas sin distancia)."}


def period_bounds(period, zone, now):
    """[start, end) in the viewer's zone, plus the chart's last month and length.

    One computation shared by the figures and the chart, so both always add up.
    """
    local = now.astimezone(zone)
    if period == "year":
        return datetime(local.year, 1, 1, tzinfo=zone), now, (local.year, local.month), local.month
    if period == "last":
        return datetime(local.year - 1, 1, 1, tzinfo=zone), datetime(local.year, 1, 1, tzinfo=zone), (local.year - 1, 12), 12
    if period == "all":
        return None, now, (local.year, local.month), 12
    year, month = local.year, local.month - 11
    if month < 1:
        year, month = year - 1, month + 12
    return datetime(year, month, 1, tzinfo=zone), now, (local.year, local.month), 12


@dataclass(frozen=True)
class ThisWeek:
    """«Esta semana» (garage-051 D22, D23): the week in progress in the viewer's zone, with every ride of every bike.

    `distance_m` is the known sum of its rides, a minimum when `missing` of them lack a distance; `goal_m`, the goal of
    the week or None. `before` holds each earlier week that counts, oldest first: its Monday and how it went, "met",
    "missed" or "unknown".
    What is done and its percent are rounded down and what is left up, so it never says «cumplido» before it is.
    """
    monday: date
    distance_m: Decimal
    missing: int
    rides: int
    goal_m: Decimal | None
    before: tuple = ()

    @property
    def sunday(self):
        return self.monday + timedelta(days=6)

    @property
    def span(self):
        """«lun 16 – dom 22 nov»; across two months, «lun 28 sep – dom 4 oct»."""
        month = SHORT_MONTHS[self.monday.month - 1]
        last = SHORT_MONTHS[self.sunday.month - 1]
        return f"lun {self.monday.day}{'' if month == last else ' ' + month} – dom {self.sunday.day} {last}"

    @property
    def met(self):
        """The known sum reaches the goal, in exact metres (D23)."""
        return self.goal_m is not None and self.distance_m >= self.goal_m

    @property
    def _minimum(self):
        return "≥ " if self.missing else ""

    @property
    def done_text(self):
        return self._minimum + quantity("distance_m", self.distance_m / KM, down=True)

    @property
    def goal_text(self):
        """The goal as it was set, one decimal from 100 km up too, as the goal page confirms it: «de 150,5 km», never «de 151 km»."""
        return number(self.goal_m / KM, decimals=1)

    @property
    def ratio(self):
        return self.distance_m / self.goal_m

    @property
    def percent(self):
        return _floor_percent(self.ratio)

    @property
    def percent_text(self):
        return f"{self._minimum}{self.percent} %"

    @property
    def ring(self):
        return ring(self.ratio, LARGE_RING)

    @property
    def over_class(self):
        """Deeper past 150 % and 200 % of the percent shown, the thresholds of the maintenance rings (WearMetric.over_class)."""
        return "over-200" if self.percent >= 200 else "over-150" if self.percent >= 150 else ""

    @property
    def big_class(self):
        """Smaller type for a long figure inside the ring, as WearMetric.big_class."""
        length = len(self.done_text)
        return "longest" if length >= 8 else "longer" if length == 7 else "long" if length == 6 else ""

    @property
    def left_text(self):
        left = quantity("distance_m", (self.goal_m - self.distance_m) / KM, up=True)
        return (f"{'Queda' if left == '1' else 'Quedan'}{' como mucho' if self.missing else ''} {left} km; "
                f"la semana acaba el domingo {self.sunday.day}.")

    @property
    def count_text(self):
        """«Cumplido en 7 de las 11 semanas anteriores.», one week's own words, or nothing without any (D23).

        Nothing either without a goal this week: that panel is the week's km, «Sin objetivo semanal.» and its link (§6.7).
        """
        if self.goal_m is None or not self.before:
            return ""
        if len(self.before) == 1:
            monday, outcome = self.before[0]
            # «Semana anterior» only for last week: weeks without a goal may stand between it and the one that counts.
            if monday == self.monday - timedelta(weeks=1):
                return f"Semana anterior: {ONE_WEEK[outcome]}"
            return f"Semana del {monday.day} {SHORT_MONTHS[monday.month - 1]}: {ONE_WEEK[outcome]}"
        outcomes = [outcome for _, outcome in self.before]
        unknown = outcomes.count("unknown")
        text = f"Cumplido en {outcomes.count('met')} de las {len(outcomes)} semanas anteriores."
        return text + (f" {unknown} sin saber: hay salidas sin distancia." if unknown else "")


def this_week(rides, goals, first_start, *, zone, at):
    """The panel «Esta semana» from what statistics() already read: its rides, goals and first start. Pure, no queries.

    The eleven weeks before it count when they have a goal and start at the owner's first ride or after it: of the
    days before it Garage knows nothing, so neither does the week that holds it, unless it was a Monday at 00:00 (D23).
    """
    buckets = weekly_buckets(rides, weeks=WEEKS, tz=zone, at=at).buckets
    current = buckets[-1]
    before = []
    for bucket in buckets[:-1]:
        target = goal_of_week(goals, bucket.monday)
        if target is None or first_start is None or bucket.start < first_start:
            continue
        known = bucket.value or Decimal(0)
        before.append((bucket.monday, "met" if known >= target else "unknown" if bucket.missing else "missed"))
    count = sum(ride.started_at is not None and current.start <= ride.started_at < current.end for ride in rides)
    return ThisWeek(current.monday, current.value or Decimal(0), current.missing, count, goal_of_week(goals, current.monday),
                    tuple(before))


def _share(value, maximum):
    """0-100 width for an SVG bar (no inline styles)."""
    if value is None or not maximum:
        return "0"
    return f"{min(Decimal(value) / Decimal(maximum), Decimal(1)) * 100:.1f}"


def _spending(user, start, end):
    """Declared intervention costs in [start, end) per currency, each event once."""
    events = scoped_inventory(user, ServiceEvent).filter(performed_at__lt=end)
    if start is not None:
        events = events.filter(performed_at__gte=start)
    totals = events.aggregate(unknown=Count("id", filter=Q(amount__isnull=True)))
    rows = events.filter(amount__isnull=False).values("currency").annotate(total=Sum("amount"), count=Count("id")).order_by("currency")
    return list(rows), totals["unknown"]


@login_required
@never_cache
@require_GET
def statistics_page(request):
    zone = user_time_zone(request)
    now = timezone.now()
    custom = any(key in request.GET for key in LEGACY)
    period = "custom" if custom else request.GET.get("period", "12m")
    if period not in dict(PERIODS) and not custom:
        period = "12m"
    chart_key = request.GET.get("chart", "km")
    if chart_key not in CHARTS:
        chart_key = "km"
    # «Año pasado» only has months, and «Personalizado» no chart: there ?group=week is ignored...
    asked = "week" if request.GET.get("group") == "week" else "month"
    group = asked if period in WEEKLY_PERIODS else "month"
    report = chart = series = None
    context = {"title": "Estadísticas", "tab": "stats", "periods": PERIODS, "period": period, "user_tz": zone,
               "last_year": now.astimezone(zone).year - 1, "chart_key": chart_key,
               "charts": [(key, label) for key, (label, _, _) in CHARTS.items()],
               "chart_metric": CHARTS[chart_key][1], "group": group, "groups": GROUPS if period in WEEKLY_PERIODS else (),
               # ...but the chips carry it on, as they carry chart: a visit to «Año pasado» keeps the view by week (D20).
               "asked_group": asked}
    if custom:
        # The detailed form as before: explicit zone and bounds.
        form = localize(StatisticsForm(request.GET, user=request.user), zone)
        if form.is_valid():
            # The summary covers every ride; with a bike, category or item filter only the detailed report applies.
            filtered = any(form.cleaned_data.get(key) for key in ("bike", "category", "item"))
            try:
                # The goals only for «Esta semana», which a filter leaves out (garage-051 D22).
                report = statistics(request.user, weekly_goals=not filtered,
                                    **{key: form.cleaned_data[key] for key in ("bike", "category", "item", "started_from", "started_to")})
            except InventoryWriteError as error:
                for field, errors in error.message_dict.items():
                    form.add_error(field, errors)
            else:
                # Dates on the page follow the zone the bounds were written in.
                context["user_tz"] = ZoneInfo(form.cleaned_data["time_zone"])
                context["filtered"] = filtered
                context["open_end"] = form.cleaned_data.get("started_to") is None
    else:
        start, end, through, months = period_bounds(period, zone, now)
        initial = {"started_from": start.astimezone(zone).replace(tzinfo=None) if start else None,
                   "started_to": end.astimezone(zone).replace(tzinfo=None).replace(microsecond=0) if period == "last" else None,
                   "time_zone": zone.key}
        form = localize(StatisticsForm(user=request.user, initial=initial), zone)
        if start is None or start < end:
            # With the owner's weekly goals, one query in the same snapshot (garage-051 D28).
            report = statistics(request.user, started_from=start, started_to=end, weekly_goals=True)
            _, metric, options = CHARTS[chart_key]
            if group == "week":
                # From every ride of the owner that statistics() already loaded: no query, and no monthly_usage (D28).
                series = weekly_buckets(report.rides, metric=metric, weeks=WEEKS, tz=zone, at=now)
            else:
                series = monthly_usage(request.user, all_rides=True, tz=zone, at=now, months=months, through=through, metric=metric)
            # The goal of each week, only by week and in km: a goal of km per week (garage-051 D22).
            reference = ([goal_of_week(report.weekly_goals, bucket.monday) for bucket in series.buckets]
                         if group == "week" and chart_key == "km" else None)
            # With its trend since the owner's first ride (garage-051 D24), which statistics() read with every ride.
            chart = line_chart(series.buckets, per="semana" if group == "week" else "mes",
                               trend=trend(series.buckets, since=report.first_start), reference=reference, **options)
            # Rides of these periods without elevation (garage-030 phase 3 review): the chart is a minimum.
            context["chart_missing"] = sum(bucket.missing for bucket in series.buckets) if chart_key == "elevation" else 0
        # else: the very first instant of the year, nothing can have happened yet.
    if report is not None and not context.get("filtered"):
        # The week in progress in the viewer's zone, whatever the period or the zone of a custom one (garage-051 D19, D22).
        context["week"] = this_week(report.rides, report.weekly_goals, report.first_start, zone=zone, at=now)
    if report is not None:
        # Stable sorts: equal figures keep the Spanish order of report.rows (garage-047 F10).
        bikes = sorted((row for row in report.rows if row.kind == "bike"), key=lambda row: -(row.observed[0].value or 0))
        top = max([row.observed[0].value or 0 for row in bikes] + [report.no_bike[0].value or 0 if report.no_bike else 0])
        items = sorted((row for row in report.rows if row.kind == "item" and row.observed[0].value),
                       key=lambda row: -row.observed[0].value)
        spending, unknown_costs = _spending(request.user, report.start, report.end)
        context.update(bikes=[{"row": row, "share": _share(row.observed[0].value, top)} for row in bikes if row.observed[2].value],
                       no_bike_share=_share(report.no_bike[0].value if report.no_bike else None, top),
                       items=items[:TOP_ITEMS], spending=spending, unknown_costs=unknown_costs)
    context.update(form=form, report=report, chart=chart, series=series)
    return render(request, "garage/statistics.html", context)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def weekly_goal_page(request):
    """The viewer's own weekly km goal (garage-051 D21, §6.5): no pk, so only one's own is ever edited."""
    zone = user_time_zone(request)
    back = reverse("garage:statistics")
    if request.method == "POST" and request.POST.get("action") == "remove":
        set_weekly_goal(request.user, None, tz=zone)
        messages.success(request, "Sin objetivo semanal desde esta semana.")
        return redirect(back)
    form = WeeklyGoalForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        km = form.cleaned_data["km"]
        try:
            set_weekly_goal(request.user, km * 1000, tz=zone)
        except ValidationError as error:
            for message in error.messages:
                form.add_error(None, message)
        else:
            messages.success(request, f"Objetivo semanal: {number(km, decimals=1)} km desde esta semana.")
            return redirect(back)
    goal = current_weekly_goal(request.user, tz=zone)
    if not form.is_bound and goal is not None:
        form.initial["km"] = _shown(goal, Decimal(1000))
    return render(request, "garage/weekly_goal.html", {"title": "Objetivo semanal", "tab": "stats", "form": form, "goal": goal,
                                                       "back_url": back, "back_label": "Estadísticas"})
