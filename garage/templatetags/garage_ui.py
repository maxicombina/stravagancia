"""Template helpers for the mobile shell: platform, active tab, icons, Spanish numbers and dates."""
from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone
from decimal import Decimal

from django import template
from django.utils.html import format_html, format_html_join

from garage.assets import asset_url
from garage.forms import LocalDateTimeField
from garage.icons import ICON_LABELS, category_icon_key, item_icon_key
from garage.presentation import (NAMES, SCOPES, SOURCE_CHOICES, STATES, WearMetric, number, power_figures as ride_power_figures, quantity,
                                 sensor_figures as ride_sensor_figures, thresholds as rule_thresholds, tile_rows as rows_of_tiles)
from garage.services.lifecycle import AVAILABLE, IN_USE, MOUNTED, RETIRED, RETIRES_TEXT
from garage.sports import sport_label as modality_label
from garage.timezones import DEFAULT_ZONE, user_time_zone

register = template.Library()

TABS = (
    ("rides", ("usage-ride", "ride-review", "history")),
    ("workshop", ("maintenance", "service-")),
    ("stats", ("statistics",)),
    ("more", ("more", "category-", "usage-profile", "export")),
)
THEME_COOKIE = "garage_theme"
FORCED_THEMES = ("light", "dark")
WEEKDAYS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
MONTHS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
LIFE_ICONS = {MOUNTED: "bike", AVAILABLE: "box", IN_USE: "user", RETIRED: "archive"}
UNUSED_ICON = "sparkle"


def tab_for(url_name):
    for tab, prefixes in TABS:
        if any((url_name or "").startswith(prefix) for prefix in prefixes):
            return tab
    return "garage"


@register.simple_tag
def asset(path):
    return asset_url(path)


@register.simple_tag(takes_context=True)
def current_tab(context):
    if context.get("tab"):
        return context["tab"]
    match = getattr(context.get("request"), "resolver_match", None)
    return tab_for(match.url_name if match else "")


@register.simple_tag(takes_context=True)
def client_os(context):
    request = context.get("request")
    agent = request.META.get("HTTP_USER_AGENT", "") if request is not None else ""
    return "android" if "Android" in agent else "ios"


@register.simple_tag(takes_context=True)
def client_theme(context):
    """The theme this browser chose, `light` or `dark`; "" follows the system. A page the same for everyone asks for `auto_theme`."""
    request = context.get("request")
    if request is None or context.get("auto_theme"):
        return ""
    theme = request.COOKIES.get(THEME_COOKIE)
    return theme if theme in FORCED_THEMES else ""


# ImportRun.State keeps its English choice labels (changing them would need a migration).
RUN_STATES = {"pending": "Pendiente", "running": "En curso", "paused": "En pausa", "completed": "Completado",
              "failed": "Con error", "cancelled": "Cancelado"}


@dataclass(frozen=True)
class FieldGroup:
    """Fields that form.html draws together. `zone` marks the time zone, drawn inside its fold."""
    fields: tuple
    zone: bool = False

    @property
    def row(self):
        """Several fields side by side, in a `.field-row` (F20)."""
        return len(self.fields) > 1


@register.filter
def form_layout(form):
    """The visible fields of a form.html form, in groups and in the order they are drawn (garage-047 F01, F20).

    One field per group, except the rows a form declares in `field_rows` (tuples of field names): those go side
    by side, in the declared order, where the first of them would go. A row forms only when all its fields are
    visible; with one missing (a threshold kept in metres or seconds), each goes on its own line.
    The time zone goes alone, as `zone`, right after the last visible date and time field
    (`LocalDateTimeField`): those are the values it says how to read. Without one, it goes last.
    """
    visible = form.visible_fields()
    fields = [field for field in visible if field.name != "time_zone"]
    by_name = {field.name: field for field in fields}
    rows = {name: names for names in getattr(form, "field_rows", ()) if all(name in by_name for name in names) for name in names}
    groups, drawn = [], set()
    for field in fields:
        names = rows.get(field.name, (field.name,))
        if names not in drawn:
            drawn.add(names)
            groups.append(FieldGroup(tuple(by_name[name] for name in names)))
    zone = next((field for field in visible if field.name == "time_zone"), None)
    if zone is not None:
        dates = [index for index, group in enumerate(groups) if any(isinstance(field.field, LocalDateTimeField) for field in group.fields)]
        groups.insert(dates[-1] + 1 if dates else len(groups), FieldGroup((zone,), zone=True))
    return groups


@register.filter
def zone_name(value):
    """The zone a fold's summary names: what the field holds, trimmed; «—» while empty, as garage.js writes it (F01)."""
    return str(value or "").strip() or "—"


@register.filter
def run_state(run):
    """Spanish label of an import job state."""
    return RUN_STATES.get(getattr(run, "state", run), "Desconocido")


@register.filter
def sport_label(key):
    """Spanish label of a cycling modality key (garage/sports.py); other keys as stored."""
    return modality_label(key)


@register.filter
def item_icon(item):
    """Sprite key of an item: its category's icon, else deduced from the names (garage/icons.py)."""
    return item_icon_key(item)


@register.filter
def category_icon(category):
    """Sprite key of a category: its own icon, else what its name suggests, else a tag (garage-041)."""
    return category_icon_key(category)


@register.filter
def icon_label(key):
    """Spanish name of an icon key; empty for unknown keys."""
    return ICON_LABELS.get(key, "")


@register.filter
def state_word(state):
    """Spanish word of a state of presentation.STATES; empty for unknown keys."""
    return STATES.get(state, ("", ""))[0]


@register.filter
def state_icon(state):
    """Sprite key of a state of presentation.STATES; empty for unknown keys."""
    return STATES.get(state, ("", ""))[1]


@register.filter
def thresholds(rule):
    return rule_thresholds(rule)


@register.filter
def thresholds_or(rule):
    """'3.000 km o 365 días': whichever comes first."""
    return rule_thresholds(rule, separator=" o ")


@register.filter
def rule_name(rule):
    """«Vida útil» for a component's useful-life rule (garage-033), else its intervention type."""
    from garage.services.lifespan import is_life
    return "Vida útil" if is_life(rule) else rule.service_type.name


@register.filter
def is_life(rule):
    from garage.services.lifespan import is_life as life
    return life(rule)


@register.filter
def nodata_reason(due):
    from garage.services.workshop import nodata_reason as reason
    return reason(due)


@register.filter
def num(value, decimals=0):
    return number(value, decimals=int(decimals))


@register.filter
def figure(value, name):
    """A metric's value in its unit, written as its ring writes it (garage-047 F22): 2744 km -> '2.744', 92.44 -> '92,4', days rounded down."""
    return quantity(name, value)


@register.filter
def remaining_figure(metric):
    """What is left of a rule's metric (MaintenanceMetric), the same figure as its ring (garage-047 F22).

    A minimum's remaining is rounded up («Queda como máximo»), and so are days left (F17): the rule of `WearMetric.remaining_text`.
    """
    return WearMetric.build(metric).remaining_text


@register.filter
def money(value):
    """Two fixed decimals: 32.9 -> '32,90'."""
    if value is None:
        return "—"
    text = number(value, decimals=2)
    whole, _, cents = text.partition(",")
    return f"{whole},{(cents + '00')[:2]}"


@register.filter
def km(meters):
    """Meters to a km figure: 92400 -> '92,4', 2840000 -> '2.840'."""
    return "—" if meters is None else quantity("distance_m", Decimal(meters) / Decimal(1000))


@register.filter
def duration(seconds):
    """Seconds to '3 h 41' (or '41 min' under an hour)."""
    if seconds is None:
        return "—"
    minutes = int(seconds) // 60
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d}" if hours else f"{minutes} min"


@register.filter
def hours(seconds):
    return "—" if seconds is None else quantity("moving_time_s", Decimal(seconds) / Decimal(3600))


@register.filter
def metric_m(metres):
    """Whole metres with Spanish grouping (garage-030 phase 3): 1234.4 -> '1.234 m'. Templates write the «↑»."""
    return "—" if metres is None else f"{quantity('elevation_gain_m', Decimal(metres))} m"


@register.filter
def power_figures(ride):
    """Known power and energy of one ride as (figure, caption) pairs: only for its own screens."""
    return ride_power_figures(ride)


@register.filter
def sensor_figures(ride):
    """Known max speed, pulse, cadence and temperature of one ride (garage-051 D27), never the estimates: its own screens."""
    return ride_sensor_figures(ride)


@register.filter
def tile_rows(tiles):
    """(figure, caption) tiles in rows of up to four (garage-051 D26); each row takes its classes from `stats_class`."""
    return rows_of_tiles(tiles)


@register.filter
def stats_class(count):
    """The classes of a row of tiles by how many there are (garage-051 D26): four as `four`, one as half a row (`two`), never a third.

    Three and two need nothing: three share a row, and `.stats` already sets two side by side.
    """
    count = int(count)
    return "stats four" if count == 4 else "stats two" if count == 1 else "stats"


@register.filter
def pace_cards(summary):
    """«Ritmo» of a RideSummary as (figure, caption) tiles (garage-051 D2–D4, D30): only the figures some ride gives (D6).

    A known 0 is painted (flat rides: «0 %»); an unknown figure has no tile, neither «0» nor «—».
    """
    if summary is None:
        return ()
    cards = []
    if summary.speed.value is not None:
        cards.append((number(summary.speed.value, decimals=1), "km/h media"))
    if summary.max_speed.value is not None:
        cards.append((number(summary.max_speed.value, decimals=1), "km/h máxima"))
    if summary.climb_percent.value is not None:
        cards.append((f"{number(summary.climb_percent.value, decimals=1)} %", f"de subida · {number(summary.climb_per_km.value)} m/km"))
    if summary.climb_per_hour.value is not None:
        cards.append((number(summary.climb_per_hour.value), "m de subida por hora"))
    return tuple(cards)


# The figures of «Ritmo» a coverage note may name, in the order of their tiles, with the word that joins each to its count.
PACE_COVERAGE = (("speed", "velocidad media", "de"), ("max_speed", "velocidad máxima", "en"), ("climb_percent", "% de subida", "en"),
                 ("climb_per_hour", "subida por hora", "en"))


@register.filter
def pace_note(summary):
    """The note under «Ritmo» (garage-051 §6.1, D1): the figures that do not reach every ride that counts, then those left out.

    «Velocidad media de 2 de 3 salidas; subida por hora en 2.» names only the partial ones, over the rides «Ritmo» counts;
    «1 salida de rodillo o e-bike (por su modalidad) no cuenta aquí.» says how many it leaves out. "" when neither applies.
    """
    if summary is None:
        return ""
    counted = summary.rides - summary.pace_left_out
    partial = [(name, joint, figure.rides) for field, name, joint in PACE_COVERAGE
               if (figure := getattr(summary, field)).value is not None and figure.rides < counted]
    sentences = []
    if partial:
        (name, joint, rides), rest = partial[0], partial[1:]
        first = f"{name[0].upper()}{name[1:]} {joint} {number(rides)} de {number(counted)} salidas"
        sentences.append(first + "".join(f"; {name} {joint} {number(rides)}" for name, joint, rides in rest) + ".")
    left_out = summary.pace_left_out
    if left_out:
        sentences.append(f"{number(left_out)} salida{'' if left_out == 1 else 's'} de rodillo o e-bike (por su modalidad) "
                         f"{'no cuenta' if left_out == 1 else 'no cuentan'} aquí.")
    return " ".join(sentences)


def _approx(text, estimated):
    """A figure with Strava's estimate in it (garage-051 D10, D30): «≈» before it, and «estimada» for a screen reader.

    A no-break space holds the mark to its figure: on a tile a third of a row wide, a normal space left «≈» alone on a line.
    Not a `.nowrap` span: inside a tile's figure, `.stats span` would paint it as the caption.
    """
    return format_html('≈\u00a0{}<span class="sr-only"> (estimada)</span>', text) if estimated else text


@register.filter
def per_ride_rows(summary):
    """«Por salida» of a RideSummary as (label, average, maximum, ride of the maximum) rows (garage-051 D5, D7, D10, D30).

    Only the figures some ride has (D6): km with one decimal, the time as `duration`, the climb in whole metres after «↑», energy
    and normalized power in whole kJ and W. An average with an estimate in it, or a maximum that is its ride's estimate, has «≈».
    """
    if summary is None:
        return ()
    shown = (("Distancia", summary.distance, lambda metres: f"{number(Decimal(metres) / Decimal(1000), decimals=1)} km"),
             ("Tiempo en movimiento", summary.moving_time, duration),
             ("Desnivel", summary.elevation, lambda metres: f"↑ {metric_m(metres)}"),
             ("Energía", summary.energy, lambda kj: f"{number(kj)} kJ"),
             ("Potencia normalizada", summary.normalized_power, lambda watts: f"{number(watts)} W"))
    return tuple((label, _approx(text(figure.average), figure.estimated), _approx(text(figure.maximum), figure.maximum_estimated), figure.ride)
                 for label, figure, text in shown if figure.maximum is not None)


# «Sensores y potencia» (garage-051 §6.7 point 7, D7, D10, D33): the figures of a RideSummary in the order of their tiles, as
# (field, decimals, caption, name in the coverage note).
SENSOR_CARDS = (("heart_rate", 0, "ppm de pulso medio", "pulso medio"), ("max_heart_rate", 0, "ppm de pulso máximo", "pulso máximo"),
                ("cadence", 0, "rpm de cadencia media", "cadencia"), ("temperature", 1, "°C de media", "temperatura"),
                ("power", 0, "W de potencia media", "potencia media"), ("max_power", 0, "W de potencia máxima", "potencia máxima"),
                ("energy_total", 0, "kJ de energía", "energía"))


@register.filter
def sensor_cards(summary):
    """«Sensores y potencia» of a RideSummary as (figure, caption) tiles: only the figures some ride gives (D6), a known 0 too.

    Whole ppm, rpm, W and kJ; °C with one decimal and its sign, half up, so a mean that rounds to nothing is «0», never «-0,0» (D30).
    The average power and the energy have «≈» when a ride gave Strava's estimate (D10, D33); the maximum power is measured only.
    """
    if summary is None:
        return ()
    return tuple((_approx(number(figure.value, decimals=decimals), figure.estimated), caption)
                 for field, decimals, caption, _ in SENSOR_CARDS if (figure := getattr(summary, field)).value is not None)


def _rides(count):
    return f"{number(count)} salida{'' if count == 1 else 's'}"


@register.filter
def sensor_notes(summary):
    """The notes under «Sensores y potencia» (garage-051 §6.1, D10, D33), each a paragraph; none when nothing needs saying.

    The coverage names, over every ride of the set, the tiles that do not reach all of them, the pulse once when both its figures
    cover the same rides («Pulso en 40 de 80 salidas; cadencia en 12.»), and says when the energy is only a minimum. The other
    says in how many rides the «≈» figures are Strava's estimate, naming each figure when their rides differ.
    """
    if summary is None:
        return ()
    partial = [(name, figure.rides) for field, _, _, name in SENSOR_CARDS
               if field != "energy_total" and (figure := getattr(summary, field)).value is not None and figure.rides < summary.rides]
    if len(partial) > 1 and partial[:2] == [("pulso medio", partial[0][1]), ("pulso máximo", partial[0][1])]:
        partial[:2] = [("pulso", partial[0][1])]
    coverage = []
    if partial:
        (name, rides), rest = partial[0], partial[1:]
        coverage.append(f"{name[0].upper()}{name[1:]} en {number(rides)} de {number(summary.rides)} salidas"
                        + "".join(f"; {name} en {number(rides)}" for name, rides in rest) + ".")
    energy = summary.energy_total
    if energy.value is not None and energy.rides < summary.rides:
        coverage.append(f"Energía en {number(energy.rides)} de {number(summary.rides)} salidas: el total es un mínimo.")
    notes = [" ".join(coverage)] if coverage else []
    marked = [(name, figure) for name, figure in (("la potencia media", summary.power), ("la energía", energy)) if figure.estimated]
    if marked:
        if len({(figure.estimated, figure.rides) for _, figure in marked}) == 1:
            where = f" en {number(marked[0][1].estimated)} de {_rides(marked[0][1].rides)}"
        else:
            (name, figure), rest = marked[0], marked[1:]
            where = (f": {name}, en {number(figure.estimated)} de {_rides(figure.rides)}"
                     + "".join(f"; {name}, en {number(figure.estimated)} de {number(figure.rides)}" for name, figure in rest))
        notes.append(f"≈: estimada por Strava (sin potenciómetro){where}. No cuenta para el mantenimiento.")
    return tuple(notes)


# A usage reading (UsageBaseline) in Spanish (garage-047 F05): the model's choice labels are English, and changing them
# would need a migration. The words come from presentation.
READING_SCOPES, READING_SOURCES = dict(SCOPES), dict(SOURCE_CHOICES)


@register.filter
def reading_metric(metric):
    """«Distancia», «Tiempo en movimiento» or «Salidas» for a reading's metric key."""
    return NAMES.get(metric, metric)


@register.filter
def reading_scope(scope):
    """«Toda la vida», «Desde mi adquisición» or «Desde una intervención concreta» for a reading's scope key."""
    return READING_SCOPES.get(scope, scope)


@register.filter
def reading_source(source):
    """The declared source of a reading: the two the forms offer in Spanish, any other as it was written."""
    return READING_SOURCES.get(source, source)


@register.filter
def reading_value(reading):
    """'83 h', '2.841 km', '12 salidas' or '1 salida', after «≈ » when the reading is estimated."""
    value = reading.value
    if reading.metric == "distance_m":
        text = f"{km(value)} km"
    elif reading.metric == "moving_time_s":
        text = f"{hours(value)} h"
    else:  # ride_count: the only other metric a reading may have (garage_baseline_valid_metric)
        text = f"{number(value)} {'salida' if value == 1 else 'salidas'}"
    return f"≈ {text}" if reading.is_estimated else text


def _local(context, value):
    zone = context.get("user_tz")
    if zone is None:
        request = context.get("request")
        zone = user_time_zone(request) if request is not None else DEFAULT_ZONE
    try:
        return value.astimezone(zone)
    except OverflowError:
        # Year 9999 seen from a zone ahead of UTC would leave the calendar: show it in UTC.
        return value.astimezone(dt_timezone.utc)


@register.simple_tag(takes_context=True)
def local_date(context, value, style="short"):
    """'11 oct 2026'; style 'weekday' adds 'sáb'; 'day' and 'month' give '11' and 'oct' alone. Empty for unknown instants. Plain dates stay as they are."""
    if value is None or value == "":
        return ""
    local = _local(context, value) if isinstance(value, datetime) else value
    if style == "day":
        return str(local.day)
    if style == "month":
        return MONTHS[local.month - 1]
    text = f"{local.day} {MONTHS[local.month - 1]} {local.year}"
    if isinstance(local, datetime) and local.tzinfo is dt_timezone.utc:
        text += " (UTC)"  # overflow fallback
    return f"{WEEKDAYS[local.weekday()]} {text}" if style == "weekday" else text


@register.simple_tag(takes_context=True)
def life_text(context, lifecycle):
    """An item's state line (garage-042): «Disponible», «En Gravel desde el 3 mar 2026»… Dates in the viewer's zone.

    A retirement still to come is added at the end: «Disponible · se retira el 21 oct 2026».
    """
    if lifecycle is None:
        return ""
    text = lifecycle.text if lifecycle.since is None else f"{lifecycle.text} {local_date(context, lifecycle.since)}"
    if lifecycle.retires is not None:
        text += f" · {RETIRES_TEXT} {local_date(context, lifecycle.retires)}"
    return text


@register.simple_tag
def life_chip(lifecycle):
    """An item's state in one word and its icon, for the header of its screen (D19). The Material list keeps its own grey chip."""
    if lifecycle is None:
        return ""
    icon, variant = (UNUSED_ICON, " unused") if lifecycle.unused else (LIFE_ICONS[lifecycle.state], "")
    return format_html('<span class="chip life{}"><svg class="ic xs" aria-hidden="true"><use href="#i-{}"/></svg>{}</span>', variant, icon, lifecycle.word)


@register.simple_tag(takes_context=True)
def local_time(context, value):
    if value is None:
        return ""
    local = _local(context, value)
    return f"{local.hour}:{local.minute:02d}"


def _datetime_text(local, minute=False):
    text = f"{local.day} {MONTHS[local.month - 1]} {local.year}, {local.hour}:{local.minute:02d}"
    if not minute and (local.second or local.microsecond):
        text += f":{local.second:02d}" + (f",{local.microsecond:06d}" if local.microsecond else "")
    if local.tzinfo is dt_timezone.utc:  # only the overflow fallback: viewer zones are ZoneInfo
        text += " (UTC)"
    other = local.replace(fold=1 - local.fold)
    if other.utcoffset() != local.utcoffset():
        offset = local.strftime("%z")
        text += f" (UTC{offset[:3]}:{offset[3:]})"
    return text


def datetime_text(value, zone, minute=False):
    """Plain '17 oct 2026, 10:30' in `zone`, for option labels built outside templates. `minute` as in `local_datetime`."""
    return "" if value is None else _datetime_text(_local({"user_tz": zone}, value), minute)


@register.simple_tag(takes_context=True)
def local_datetime(context, value, precision=""):
    """'17 oct 2026, 10:30' in the viewer's zone inside <time datetime="…Z"> with the exact instant.

    Seconds (and microseconds) appear only when present; in the repeated hour at
    the end of summer time the offset is named so the text stays unambiguous.
    With "minute", the text is cut to the minute, never rounded (garage-047 F22): for the
    instants the server stamps with `now()`, whose seconds nobody wrote. `datetime` stays exact.
    """
    if value is None or value == "":
        return ""
    exact = value.astimezone(dt_timezone.utc).isoformat().replace("+00:00", "Z")
    return format_html('<time datetime="{}">{}</time>', exact, _datetime_text(_local(context, value), precision == "minute"))


@register.simple_tag(takes_context=True)
def local_bound(context, value):
    """A period bound: the date when it is a local midnight, else the exact local date and time."""
    if value is None:
        return ""
    if not isinstance(value, datetime):
        return local_date(context, value)
    local = _local(context, value)
    if (local.hour, local.minute, local.second, local.microsecond) == (0, 0, 0, 0):
        return local_date(context, value)
    return local_datetime(context, value)


def bound_text(value, zone):
    """`local_bound` of an instant as plain text in `zone`, for messages built outside templates (garage-047 F21)."""
    if value is None:
        return ""
    context = {"user_tz": zone}
    local = _local(context, value)
    if (local.hour, local.minute, local.second, local.microsecond) == (0, 0, 0, 0):
        return local_date(context, value)
    return _datetime_text(local)


def _span_parts(span):
    parts = []
    for metric in span.metrics:
        if metric.value is None:
            continue
        mark = "≈ " if metric.estimated else "" if metric.complete else "≥ "
        value = metric.display_value
        if metric.name == "distance_m":
            parts.append(f"{mark}{quantity('distance_m', value, down=not metric.complete)} km")
        elif metric.name == "moving_time_s":
            parts.append(f"{mark}{quantity('moving_time_s', value, down=not metric.complete)} h")
        elif metric.name == "elevation_gain_m":
            parts.append(f"↑ {mark}{quantity('elevation_gain_m', value, down=not metric.complete)} m")
        else:
            count = int(value)
            parts.append(f"{mark}{number(count)} {'salida' if count == 1 else 'salidas'}")
    days = int(span.days)
    return parts, f"{number(days)} {'día' if days == 1 else 'días'}"


@register.filter
def span_text(span):
    """'≥ 3.240 km · ≥ 120 h · ≥ 45 salidas · ↑ ≥ 21.000 m · 210 días' (garage-036, garage-030 phase 3).

    Observed km, hours, rides and elevation are a minimum (≥) unless a reading fixes them;
    an estimated reading is «≈»; unknown figures are left out; days are exact.
    """
    if span is None:
        return ""
    parts, days = _span_parts(span)
    return " · ".join([*parts, days]) if parts else f"{days} · uso desconocido"


@register.filter
def unbroken(text, separator=" · "):
    """Each part of a line, whole: at 320 px a normal space left «≥» at the end of a line and its figure on the next."""
    return format_html_join(separator, '<span class="nowrap">{}</span>', ((part,) for part in text.split(separator) if part))


@register.filter
def span_short(span):
    """'≥ 3.240 km' or, without known km, '210 días': for one-line lists.

    A minimum shown as «≥ 0 km» says nothing, so the days are shown instead (garage-047 F18).
    Decided on the figure shown: a minimum of 0,04 km is rounded down to «0».
    """
    if span is None:
        return ""
    parts, days = _span_parts(span)
    km = next((part for part in parts if part.endswith(" km")), None)
    return days if km is None or km == "≥ 0 km" else km


@register.filter
def whole_days(days):
    """Whole days elapsed, never rounded up: '1 día', '210 días'."""
    count = int(days)
    return f"{number(count)} {'día' if count == 1 else 'días'}"


@register.filter
def metric_km(metric):
    """'≥ 99,9', '≈ 1.000' or '1.000' km of a statistics metric; a minimum is rounded down."""
    if metric is None or metric.value is None:
        return "—"
    mark = "≈ " if metric.estimated else "" if metric.complete else "≥ "
    return mark + quantity("distance_m", metric.display_value, down=not metric.complete)
