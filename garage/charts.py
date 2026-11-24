"""Server-rendered SVG geometry for small charts. Pure functions, no queries."""
from dataclasses import dataclass
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal, localcontext
from math import ceil, floor, log10

from .presentation import number

LEFT, RIGHT, TOP, BASE = 34, 8, 20, 140
# The fewest periods a trend is drawn through (garage-051 D24), and how its words name them.
TREND_POINTS = 4
PERIOD_WORDS = {"mes": ("meses completos", "demasiados meses"), "semana": ("semanas completas", "demasiadas semanas")}
# How the summary of a chart without data names its periods (garage-051 D20).
THESE_PERIODS = {"mes": "estos meses", "semana": "estas semanas"}
NBSP = "\u00a0"


def _f(value):
    """Locale-independent SVG coordinate."""
    return f"{value:.2f}"


@dataclass(frozen=True)
class ChartPoint:
    index: int
    x: str
    y: str | None
    label: str
    tip: str
    partial: bool


@dataclass(frozen=True)
class LineChart:
    width: int
    height: int
    x_end: int
    month_y: int
    ticks: tuple
    points: tuple[ChartPoint, ...]
    solid: tuple[str, ...]
    areas: tuple[str, ...]
    dashed: tuple | None
    value_labels: tuple
    end_point: ChartPoint | None
    dots: tuple
    band: str
    summary: str
    empty: bool
    trend_line: tuple | None = None
    trend_text: str = ""
    # The goal (garage-051 D22, D25): one step polyline per run of periods that have one, and the words of its key.
    reference_lines: tuple = ()
    reference_text: str = ""


@dataclass(frozen=True)
class Trend:
    """Least-squares line through the periods of a chart that count (D24), or why there is none.

    slope and intercept are in the buckets' own unit (metres) per position of a period in the
    chart; first and last are the positions of the first and the last period that entered.
    """
    slope: Decimal | None = None
    intercept: Decimal | None = None
    first: int | None = None
    last: int | None = None
    reason: str | None = None  # without a line: "periods", "first_ride" or "missing"

    def at(self, position):
        return self.intercept + self.slope * position


def trend(buckets, *, since):
    """The trend of a chart's buckets, each at its own position; an empty period is 0 and counts.

    Left out: the period in progress, those that start before `since` (the owner's first ride
    with a start, None without any: of before it Garage knows nothing, so the period holding it
    counts only if it starts right then), the unknown ones and those with rides lacking the value
    (a minimum). With fewer than TREND_POINTS left, no line and the first reason that applied.
    """
    complete = [(index, bucket) for index, bucket in enumerate(buckets) if not bucket.partial]
    if len(complete) < TREND_POINTS:
        return Trend(reason="periods")
    known = [(index, bucket) for index, bucket in complete if since is not None and bucket.start >= since]
    if len(known) < TREND_POINTS:
        return Trend(reason="first_ride")
    points = [(index, bucket.value) for index, bucket in known if bucket.value is not None and bucket.missing == 0]
    if len(points) < TREND_POINTS:
        return Trend(reason="missing")
    with localcontext() as ctx:
        ctx.prec = 50
        count, sum_x, sum_y = len(points), sum(index for index, _ in points), sum((value for _, value in points), Decimal(0))
        sum_xx, sum_xy = sum(index * index for index, _ in points), sum((index * value for index, value in points), Decimal(0))
        # One division of exact sums: b = (kΣxy − ΣxΣy) / (kΣx² − (Σx)²), then a = (Σy − bΣx) / k.
        slope = (count * sum_xy - sum_x * sum_y) / (count * sum_xx - sum_x * sum_x)
        intercept = (sum_y - slope * sum_x) / count
    return Trend(slope, intercept, points[0][0], points[-1][0])


def trend_text(line, *, unit="km", divisor=Decimal(1000), per="mes", measure="distancia"):
    """Its words: the slope per period, half up to a whole unit of the chart («estable» at 0), or why there is no line."""
    complete, too_many = PERIOD_WORDS[per]
    if line.slope is None:
        return {"periods": f"Sin tendencia: el gráfico tiene menos de {TREND_POINTS} {complete}.",
                "first_ride": f"Sin tendencia: hacen falta al menos {TREND_POINTS} {complete} desde tu primera salida.",
                "missing": f"Sin tendencia: hay salidas sin {measure} en {too_many}."}[line.reason]
    with localcontext() as ctx:
        ctx.prec = 50
        step = (line.slope / divisor).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    if step == 0:
        return "Tendencia: estable"
    return f"Tendencia: {'sube' if step > 0 else 'baja'} {number(abs(step))} {unit} por {per}"


def _trend_ends(line):
    """(position, value) at both ends of the line; where it crosses 0, it stops."""
    with localcontext() as ctx:
        ctx.prec = 50
        first, last = Decimal(line.first), Decimal(line.last)
        start, end = line.at(first), line.at(last)
        # Every value is 0 or more, so the line is above 0 at the mean: at most one end is below.
        if start < 0:
            first, start = -line.intercept / line.slope, Decimal(0)
        elif end < 0:
            last, end = -line.intercept / line.slope, Decimal(0)
    return (first, start), (last, end)


def _nice_scale(maximum, max_intervals=4):
    """Smallest 1-2-2.5-5 step whose multiple covers maximum in at most max_intervals."""
    magnitude = 10 ** floor(log10(maximum / max_intervals))
    for step in (factor * magnitude for factor in (1, 2, 2.5, 5, 10, 20)):
        intervals = ceil(maximum / step)
        if intervals <= max_intervals:
            return step, max(intervals, 1)
    return 20 * magnitude, 1


def _fmt(value, rounding=ROUND_HALF_UP):
    return number(value, decimals=0 if abs(value) >= 100 else 1, rounding=rounding)


def _done(value, missing):
    """A period's value beside its goal, as «Esta semana» says it (garage-051 D22, D30): rounded down, so the chart never reads
    as met before it is, and a minimum («≥») when some of its rides lack the value. A no-break space keeps «≥» with its figure.
    """
    return f"{'≥' + NBSP if missing else ''}{_fmt(value, ROUND_FLOOR)}"


def _goal(value, unit):
    """The goal as it was set, with its one decimal from 100 up too, as the goal page confirms it (garage-051 D21).

    Its no-break spaces keep «objetivo 140 km» whole when a narrow bubble wraps: the line breaks only after «·».
    """
    return f"{NBSP}· objetivo{NBSP}{number(value, decimals=1)}{NBSP}{unit}"


def line_chart(buckets, *, unit="km", divisor=Decimal(1000), width=320, height=170, title=None, per="mes", measure="distancia",
               trend=None, reference=None):
    """Line chart of periods, months by default (`per` names them): last bucket is the one in progress (dashed segment).

    Missing months break the line. Labels mark the maximum and the month in
    progress only; every value stays available in the tooltip and a table.
    `title` names the figure in the summary (default: the unit, «Km»).

    `trend`, from trend(), adds its dotted line and its words (`per` names the period and
    `measure` what a ride may lack); `reference` holds a value per period, or None, that the
    scale covers too and that keeps a chart of zeros, or of periods without data, from being empty
    (garage-051 D25); with no period above 0 there is no maximum to label or to name. It is the
    goal: a step across the band of each period that has one, a break where one has none, and its
    value in the period's tip. Beside its goal, a period's value is the one of _done() wherever the
    chart writes it: its tip, its label and the summary's maximum.
    Without either, the chart is the one of before.
    """
    values = [None if b.value is None else Decimal(b.value) / divisor for b in buckets]
    known = [v for v in values if v is not None]
    references = [Decimal(value) / divisor for value in reference or () if value is not None]
    ends = _trend_ends(trend) if trend is not None and trend.slope is not None else ()
    maximum = max(known + references + [value / divisor for _, value in ends], default=Decimal(0))
    band = (width - LEFT - RIGHT) / max(len(buckets), 1)
    empty = maximum <= 0
    # A reference alone keeps the chart (D25), but only a period above 0 is a maximum to mark and name.
    peaked = max(known, default=Decimal(0)) > 0
    step, intervals = _nice_scale(float(maximum)) if not empty else (1, 1)
    top = step * intervals
    plot = BASE - TOP

    def y(value):
        return BASE - float(value) / top * plot

    goals = [None if value is None else Decimal(value) / divisor for value in reference or ()][:len(buckets)]
    goals += [None] * (len(buckets) - len(goals))
    # Each period's value as the chart writes it: rounded down beside its goal, never read as met before it is (D22).
    texts = [None if value is None else _fmt(value) if goal is None else _done(value, bucket.missing)
             for bucket, value, goal in zip(buckets, values, goals)]
    points = []
    for index, (bucket, value) in enumerate(zip(buckets, values)):
        x = LEFT + band * (index + 0.5)
        if value is None:
            tip = f"{bucket.name}: sin datos"
        else:
            tip = f"{bucket.name}{' (en curso)' if bucket.partial else ''}: {texts[index]} {unit}"
        if goals[index] is not None:
            tip += _goal(goals[index], unit)
        points.append(ChartPoint(index, _f(x), None if value is None or empty else _f(y(value)), bucket.label, tip, bucket.partial))
    # (line y, label baseline y, text); the first tick is the baseline.
    ticks = () if empty else tuple((_f(y(step * k)), _f(y(step * k) + 3.7), number(Decimal(str(step * k)), decimals=2)) for k in range(intervals + 1))
    solid, areas, dots, run = [], [], [], []
    for point in points + [None]:
        closes_run = point is None or point.y is None or point.partial
        if point is not None and point.y is not None and not point.partial:
            run.append(point)
        if closes_run and run:
            if len(run) == 1 and not (point is not None and point.partial and point.y is not None):
                dots.append(run[0])  # an isolated month draws no line: mark it
            solid.append(" ".join(f"{p.x},{p.y}" for p in run))
            areas.append(f"M{run[0].x} {BASE}" + "".join(f"L{p.x} {p.y}" for p in run) + f"L{run[-1].x} {BASE}Z")
            run = []
    last = points[-1] if points else None
    dashed = None
    if last is not None and last.partial and last.y is not None and len(points) > 1 and points[-2].y is not None:
        dashed = (points[-2].x, points[-2].y, last.x, last.y)
    labels = []
    if peaked:
        peak = max((p for p in points if p.y is not None), key=lambda p: (values[p.index], -p.index))
        labels.append((peak.x, _f(float(peak.y) - 8), texts[peak.index]))
        if last is not None and last.y is not None and last.index != peak.index:
            labels.append((last.x, _f(float(last.y) - 8), texts[last.index]))
    end_point = last if last is not None and last.y is not None else None
    trend_line = None
    if ends and not empty:
        (x1, y1), (x2, y2) = ((LEFT + band * (float(position) + 0.5), y(value / divisor)) for position, value in ends)
        trend_line = (_f(x1), _f(y1), _f(x2), _f(y2))
    words = trend_text(trend, unit=unit, divisor=divisor, per=per, measure=measure) if trend is not None else ""
    reference_lines, run = [], []
    for index, goal in enumerate(goals + [None]):
        if goal is not None and not empty:
            run.append((index, goal))
            continue
        if run:
            # From the left edge of the first band to the right edge of the last; a change of goal rises or falls at its band's edge.
            steps = [(LEFT + band * run[0][0], run[0][1])]
            for (_, before), (position, level) in zip(run, run[1:]):
                if level != before:
                    steps += [(LEFT + band * position, before), (LEFT + band * position, level)]
            steps.append((LEFT + band * (run[-1][0] + 1), run[-1][1]))
            reference_lines.append(" ".join(f"{_f(x)},{_f(y(level))}" for x, level in steps))
            run = []
    shown = [goal for goal in goals if goal is not None]
    reference_text = f"Objetivo: {number(shown[-1], decimals=1)} {unit}" if reference_lines else ""
    if empty:
        summary = f"Aún no hay salidas en {THESE_PERIODS[per]}."
    else:
        summary = f"{title or unit.capitalize()} por {per} de {buckets[0].name} a {buckets[-1].name}."
        if peaked:
            summary += f" Máximo en {buckets[peak.index].name} con {texts[peak.index]} {unit}."
    return LineChart(width, height, width - RIGHT, height - 13, ticks, tuple(points), tuple(solid), tuple(areas), dashed,
                     tuple(labels), end_point, tuple(dots), _f(band), summary, empty, trend_line, words, tuple(reference_lines),
                     reference_text)
