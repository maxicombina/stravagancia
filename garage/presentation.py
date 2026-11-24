"""Pure presentation helpers for the mobile screens. No queries, no writes.

The domain certifies "soon" or "current" only with complete coverage. Partial
observed usage is a lower bound (see services.maintenance_due), so these helpers
show it as "al menos" and never turn an uncertain value into "Al día".
"""
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from math import pi

from .icons import item_icon_key
from .ordering import name_key

STATES = {
    "due": ("Vencido", "octagon"),
    "review": ("Revisar", "search"),
    "soon": ("Próximo", "alert"),
    "progress": ("En curso", "gauge"),
    "current": ("Al día", "check-circle"),
    "nodata": ("Sin datos", "help"),
    "snoozed": ("Pospuesto", "clock"),
}
SEVERITY = ("due", "review", "soon", "snoozed", "nodata", "progress", "current")
ATTENTION = frozenset({"due", "review", "soon"})
UNITS = {"distance_m": "km", "moving_time_s": "h", "ride_count": "salidas", "calendar_days": "días", "elevation_gain_m": "m"}
NAMES = {"distance_m": "Distancia", "moving_time_s": "Tiempo en movimiento", "ride_count": "Salidas",
         "calendar_days": "Calendario", "elevation_gain_m": "Desnivel"}
# Elevation metres are marked «↑» wherever a figure stands alone, so they never read as a distance.
MARKS = {"elevation_gain_m": "↑ "}
# The words of a usage reading (UsageBaseline): its metrics (NAMES), its scopes and its declared sources (garage-047 F05).
# One source for the reading forms in web_forms and for the screens that show a reading (templatetags.garage_ui).
SCOPES = [("lifetime", "Toda la vida"), ("acquisition", "Desde mi adquisición"), ("service", "Desde una intervención concreta")]
# The reading form takes km, hours or rides (web_forms.BaselineWebForm), so each option names its unit.
METRICS = [("distance_m", f"{NAMES['distance_m']} (km)"), ("moving_time_s", f"{NAMES['moving_time_s']} (horas)"),
           ("ride_count", NAMES["ride_count"])]
# When it shows the exact field instead, whose label says «metros o segundos», no option names km or hours.
EXACT_METRICS = [(key, NAMES[key]) for key, _ in METRICS]
SOURCE_CHOICES = [("manual", "Lectura manual propia"), ("manual_garmin_reading", "Lectura manual de Garmin")]
SMALL_RING, LARGE_RING = 22, 62


def number(value, *, decimals=0, rounding=ROUND_HALF_UP):
    """Spanish grouping: 2840 -> '2.840', 92.4 -> '92,4'. Trailing ',0' is dropped."""
    if value is None:
        return "—"
    quantum = Decimal(1).scaleb(-decimals)
    rounded = Decimal(value).quantize(quantum, rounding=rounding)
    sign = "-" if rounded < 0 else ""
    integer, _, fraction = f"{abs(rounded):f}".partition(".")
    groups = []
    while len(integer) > 3:
        groups.insert(0, integer[-3:])
        integer = integer[:-3]
    groups.insert(0, integer)
    text = ".".join(groups)
    if fraction and fraction.strip("0"):
        text += "," + fraction.rstrip("0")
    return sign + text


def quantity(name, value, *, up=False, down=False):
    """Display a metric value already converted to its unit (km, h, rides, days, metres).

    up=True rounds towards larger values, for upper bounds such as "como máx."."""
    if value is None:
        return "—"
    value = Decimal(value)
    if name in {"ride_count", "calendar_days"}:
        return number(value.to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR))
    rounding = ROUND_CEILING if up else ROUND_FLOOR if down else ROUND_HALF_UP
    if name == "elevation_gain_m":
        return number(value, rounding=rounding)  # whole metres, as the forms take them
    return number(value, decimals=0 if abs(value) >= 100 else 1, rounding=rounding)


def _floor_percent(ratio):
    return int((ratio * 100).to_integral_value(rounding=ROUND_FLOOR))


def ring(ratio, radius):
    """SVG stroke-dasharray for a progress ring; never draws past a full turn."""
    circumference = Decimal(str(2 * pi * radius))
    filled = circumference * min(max(ratio or Decimal(0), Decimal(0)), Decimal(1))
    return f"{filled:.2f} {circumference:.2f}"


@dataclass(frozen=True)
class WearMetric:
    metric: object
    state: str
    ratio: Decimal | None

    @classmethod
    def build(cls, metric):
        ratio = None if metric.value is None or metric.threshold <= 0 else metric.value / metric.threshold
        if metric.status in {"due", "soon", "current"}:
            state = metric.status
        elif metric.value is None:
            state = "nodata"
        else:
            state = "review" if metric.value * 10 >= metric.threshold * 9 else "progress"
        return cls(metric, state, ratio)

    @property
    def name(self):
        return self.metric.name

    @property
    def title(self):
        return NAMES[self.name]

    @property
    def unit(self):
        return UNITS[self.name]

    @property
    def unit_text(self):
        """'km', or '↑ m' for elevation."""
        return MARKS.get(self.name, "") + self.unit

    @property
    def lower_bound(self):
        """Observed value that may still miss real rides. An estimated reading is
        not a guaranteed minimum, so it is never shown as one."""
        return self.metric.value is not None and self.metric.coverage != "complete" and not self.metric.is_estimated

    @property
    def estimated(self):
        return self.metric.is_estimated

    @property
    def missing_text(self):
        """'3 sin desnivel': elevation observed as a minimum because some rides lack it (garage-030 phase 3 review)."""
        if self.name != "elevation_gain_m" or self.metric.value is None or not self.metric.missing_values:
            return ""
        return f"{number(self.metric.missing_values)} sin desnivel"

    @property
    def unrecorded(self):
        """No ride since the reference records elevation: unknown («sin datos»), not 0."""
        return bool(getattr(self.metric, "unrecorded", False))

    @property
    def percent(self):
        return None if self.ratio is None else _floor_percent(self.ratio)

    @property
    def percent_text(self):
        if self.percent is None:
            return "?"
        if self.estimated:
            return f"≈ {self.percent} %"
        return f"{'≥ ' if self.lower_bound else ''}{self.percent} %"

    @property
    def bar(self):
        """Width for a CSS meter, capped at 100 %."""
        return "0%" if self.ratio is None else f"{min(self.ratio, Decimal(1)) * 100:.1f}%"

    @property
    def bar_width(self):
        """0-100 for an SVG meter (no inline styles)."""
        return "0" if self.ratio is None else f"{min(self.ratio, Decimal(1)) * 100:.1f}"

    @property
    def value_text(self):
        return quantity(self.name, self.metric.display_value)

    @property
    def threshold_text(self):
        return quantity(self.name, self.metric.display_threshold)

    @property
    def threshold_label(self):
        """'4.000 km', or '↑ 6.000 m' for elevation: the threshold with its unit."""
        return f"{MARKS.get(self.name, '')}{self.threshold_text} {self.unit}"

    @property
    def remaining_text(self):
        # With a lower-bound value the remaining figure is an upper bound: never understate it.
        # Days left are rounded up, as the days gone are rounded down, so the two add up to the threshold (garage-047 F17).
        return quantity(self.name, self.metric.display_remaining, up=self.lower_bound or self.name == "calendar_days")

    @property
    def overrun_text(self):
        if self.metric.value is None or self.metric.value < self.metric.threshold:
            return None
        # A lower-bound overrun is a minimum: never overstate it.
        return quantity(self.name, self.metric._display(self.metric.value - self.metric.threshold), down=self.lower_bound)

    @property
    def big(self):
        """Headline figure: overrun when due, remaining otherwise."""
        if self.state == "nodata":
            return "—"
        if self.state == "due":
            return "+" + self.overrun_text
        return self.remaining_text

    @property
    def big_class(self):
        """Smaller type for a long figure in the large ring: 36 px hold 5 characters, «+24.600» would cross it."""
        length = len(self.big)
        return "longest" if length >= 8 else "longer" if length == 7 else "long" if length == 6 else ""

    @property
    def _caption_parts(self):
        """What the caption says and what qualifies it: the two places where it can part."""
        if self.state == "nodata":
            return ("sin datos",)
        if self.state == "due":
            said = f"{self.unit_text} de más"
            return (said, "(estimado)") if self.estimated else (said, "como mín.") if self.lower_bound else (said,)
        if self.estimated:
            return (self.unit_text, "estimados")
        return (self.unit_text, "como máx." if self.lower_bound else "quedan")

    @property
    def big_caption(self):
        return " ".join(self._caption_parts)

    @property
    def big_caption_lines(self):
        """The caption in the large ring, where text does not wrap: 14 characters fit under the figure, «salidas estimados» already reaches the ring."""
        return self._caption_parts if len(self.big_caption) > 14 else (self.big_caption,)

    @property
    def word(self):
        return STATES[self.state][0]

    @property
    def icon(self):
        return STATES[self.state][1]

    @property
    def over_class(self):
        """Deepens a due color past 150 % and 200 %, by the percent shown so that color and figure never disagree."""
        if self.state != "due" or self.percent is None:
            return ""
        return "over-200" if self.percent >= 200 else "over-150" if self.percent >= 150 else ""

    @property
    def small_ring(self):
        return ring(self.ratio, SMALL_RING)

    @property
    def large_ring(self):
        return ring(self.ratio, LARGE_RING)


SINGULAR = {"salidas": "salida", "días": "día"}


@dataclass(frozen=True)
class Wear:
    due: object
    metrics: tuple[WearMetric, ...]
    headline: WearMetric | None
    snooze_metrics: tuple[WearMetric, ...] = ()

    @property
    def real_state(self):
        return self.headline.state if self.headline else "nodata"

    @property
    def snooze(self):
        return getattr(self.due, "snooze", None)

    @property
    def snoozed(self):
        """Postponed (garage-034): only an alert that needs attention, while the snooze is active."""
        return self.real_state in ATTENTION and self.snooze is not None and self.snooze.active

    @property
    def state(self):
        return "snoozed" if self.snoozed else self.real_state

    @property
    def real_word(self):
        return STATES[self.real_state][0]

    @property
    def real_icon(self):
        return STATES[self.real_state][1]

    @property
    def snooze_left(self):
        """'como máx. 150 km o 5 días': what is left of the snooze; the first to run out ends it.

        Observed km, hours and rides are a minimum, so what is left of them is at most that."""
        parts = []
        for metric in self.snooze_metrics:
            # Days are rounded up: half a day left is still «1 día», never «0 días» while it is postponed.
            text = quantity(metric.name, metric.metric.display_remaining, up=True) if metric.name == "calendar_days" else metric.remaining_text
            unit = SINGULAR.get(metric.unit, metric.unit) if text == "1" else metric.unit
            parts.append(f"{'como máx. ' if metric.lower_bound else ''}{MARKS.get(metric.name, '')}{text} {unit}")
        return " o ".join(parts)

    @property
    def snooze_verb(self):
        """«queda 1 día», «quedan 5 días o 0,5 km»."""
        return "queda" if self.snooze_left and " o " not in self.snooze_left and self.snooze_left.split(" ")[-2] == "1" else "quedan"

    @property
    def snooze_reached(self):
        """'2 días': only the amounts that ran out, exact as they were postponed."""
        from types import SimpleNamespace
        names = ("distance_m", "moving_time_s", "ride_count", "calendar_days", "elevation_gain_m")
        reached = {metric.name: metric.metric.threshold for metric in self.snooze_metrics
                   if metric.metric.value is not None and metric.metric.value >= metric.metric.threshold}
        return thresholds(SimpleNamespace(**{name: reached.get(name) for name in names}), separator=" y ")

    @property
    def word(self):
        return STATES[self.state][0]

    @property
    def icon(self):
        return STATES[self.state][1]

    @property
    def over_class(self):
        """Only a rule shown as due deepens: «Pospuesto» never does, however far its metric has gone."""
        return self.headline.over_class if self.state == "due" else ""

    @property
    def rule(self):
        return self.due.rule

    @property
    def target(self):
        return self.due.rule.item or self.due.rule.bike

    @property
    def piece_icon(self):
        """Sprite key for the centre of the ring: the piece's icon, or the bike on a bike's rule. Reads item.category."""
        item = self.due.rule.item
        return item_icon_key(item) if item else "bike"

    @property
    def needs_attention(self):
        return self.state in ATTENTION

    @property
    def estimated(self):
        return any(metric.estimated for metric in self.metrics)

    @property
    def elevation(self):
        """The rule's elevation metric, or None without an elevation threshold."""
        return next((metric for metric in self.metrics if metric.name == "elevation_gain_m"), None)


def _rank(metric):
    ratio = metric.ratio if metric.ratio is not None else Decimal(-1)
    return SEVERITY.index(metric.state), -ratio


def wear(due):
    metrics = tuple(WearMetric.build(metric) for metric in due.metrics)
    snooze = getattr(due, "snooze", None)
    return Wear(due, metrics, min(metrics, key=_rank, default=None),
                tuple(WearMetric.build(metric) for metric in snooze.metrics) if snooze is not None else ())


def by_severity(wears):
    def key(item):
        ratio = item.headline.ratio if item.headline and item.headline.ratio is not None else Decimal(-1)
        # The target is a bike or an item, which no single query sorts together (garage-047 F10).
        return SEVERITY.index(item.state), -ratio, name_key(str(item.target)), str(item.rule.pk)
    return sorted(wears, key=key)


def thresholds(rule, separator=" · "):
    """'3.000 km · 100 h · 30 salidas · 365 días · 20.000 m', exact: never rounded.

    Distance is always exact in km (metres have 3 decimals). A time that has no
    exact value in hours with 6 decimals is shown in seconds. Elevation is in
    metres (the forms take whole metres; a decimal one stays exact).
    """
    parts = []
    distance, moving = rule.distance_m, rule.moving_time_s
    if distance is not None:
        parts.append(f"{number(Decimal(distance) / 1000, decimals=6)} km")
    if moving is not None:
        hours = Decimal(moving) / 3600
        exact = hours == hours.quantize(Decimal("0.000001")) and hours * 3600 == Decimal(moving)
        parts.append(f"{number(hours, decimals=6)} h" if exact else f"{number(moving, decimals=3)} s")
    for name, singular, plural in (("ride_count", "salida", "salidas"), ("calendar_days", "día", "días")):
        value = getattr(rule, name)
        if value is not None:
            parts.append(f"{number(value)} {singular if value == 1 else plural}")
    elevation = getattr(rule, "elevation_gain_m", None)
    if elevation is not None:
        parts.append(f"{number(elevation, decimals=3)} m de desnivel")
    return separator.join(parts)


def ride_speed(ride):
    """Average km/h over the moving time, or None without both figures."""
    if not ride.distance_m or not ride.moving_time_s:
        return None
    return Decimal(ride.distance_m) * 3600 / (Decimal(ride.moving_time_s) * 1000)


def power_figures(ride):
    """((figure, caption), …) of the ride's known power and energy (garage-030 phase 3), for its own screens only.

    «Ø» average, «máx» maximum, «NP» normalized (weighted) power, whole W and kJ.
    """
    figures = []
    for field, mark, caption in (("average_power_w", "Ø ", "W media"), ("max_power_w", "máx ", "W máxima"),
                                 ("weighted_power_w", "NP ", "W normalizada")):
        value = getattr(ride, field, None)
        if value is not None:
            figures.append((mark + number(value), caption))
    if getattr(ride, "energy_kj", None) is not None:
        figures.append((number(ride.energy_kj), "kJ"))
    return tuple(figures)


# garage-051 §6.7: the ride's measured sensors, in their order, as (field, factor to the unit shown, decimals, caption).
SENSOR_FIGURES = (("max_speed_mps", Decimal("3.6"), 1, "km/h máxima"), ("average_heart_rate_bpm", 1, 0, "ppm de pulso medio"),
                  ("max_heart_rate_bpm", 1, 0, "ppm de pulso máximo"), ("average_cadence_rpm", 1, 0, "rpm de cadencia"),
                  ("average_temperature_c", 1, 1, "°C"))


def sensor_figures(ride):
    """((figure, caption), …) of the ride's known max speed, pulse, cadence and temperature (garage-051 D27), for its own screens.

    Only what it has (a known 0 too), never Strava's estimates (D11). km/h and °C with one decimal, ppm and rpm whole,
    half up (D30), as Estadísticas paints them (§6.1).
    """
    figures = []
    for field, factor, decimals, caption in SENSOR_FIGURES:
        value = getattr(ride, field, None)
        if value is not None:
            figures.append((number(Decimal(value) * factor, decimals=decimals), caption))
    return tuple(figures)


def tile_rows(tiles, size=4):
    """Tiles in rows of up to four (garage-051 D26): five are a row of four and one of one."""
    tiles = tuple(tiles)
    return tuple(tiles[start:start + size] for start in range(0, len(tiles), size))
