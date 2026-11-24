"""Pace, per-ride figures, sensors, power and energy of a set of rides (garage-051, spec D1–D7, D10, D33 and §6.1); pure, no queries.

A row is a ride, or any object with `pk`, `started_at`, `sport_type`, `distance_m`,
`moving_time_s`, `elevation_gain_m`, the measured power and energy (POWER_METRICS) and
the statistics fields (STATISTICS_METRICS). Unknown is never zero: a figure no ride of
the set can give is None, and each figure says in how many rides it was computed. Every
ratio is a ratio of sums, never a mean of ratios, in Decimal with 50 digits; rounding
is only for painting. Strava's estimates only stand in for a ride's missing measured
power or energy, and each figure counts the rides that gave one (its «≈», D10).
"""
from dataclasses import dataclass
from decimal import Decimal, localcontext

# D1 (P3, the recommended): a trainer app's virtual km and an e-bike's motor say nothing
# of the rider's pace, so these modalities (garage/sports.py keys) are left out of
# «Ritmo» only; every per-ride figure counts them. A trainer ride stored as `cycling`
# (Strava's `trainer: true`, a FIT file) cannot be told apart and counts.
PACE_LEFT_OUT = frozenset({"virtual_ride", "indoor_cycling", "e_bike_ride", "e_mountain_bike_ride"})


@dataclass(frozen=True)
class Figure:
    value: Decimal | None
    rides: int = 0
    estimated: int = 0  # of those rides, how many gave Strava's estimate: «≈» when above 0 (D10)


@dataclass(frozen=True)
class PerRide:
    """Average over the rides with the value (a known 0 counts, unknown does not), and the maximum with its ride."""
    average: Decimal | None
    maximum: Decimal | None
    ride: object = None
    rides: int = 0
    estimated: int = 0  # rides of the average that gave Strava's estimate: «≈» on the average when above 0 (D10)
    maximum_estimated: bool = False  # the maximum is its ride's estimate: «≈» on the maximum (D10)


@dataclass(frozen=True)
class RideSummary:
    rides: int
    pace_left_out: int  # rides of the set out of «Ritmo» by their modality (D1)
    speed: Figure  # km/h: Σ distance / Σ moving time, rides with both above 0 (D2)
    climb_percent: Figure  # %: 100 × Σ elevation / Σ distance, known elevation and distance above 0 (D3)
    climb_per_km: Figure  # m/km over the same rides as climb_percent
    climb_per_hour: Figure  # m/h: Σ elevation / Σ moving hours, known elevation and time above 0 (D4)
    distance: PerRide  # metres (D5)
    moving_time: PerRide  # seconds
    elevation: PerRide  # metres
    # B12. Weighted by the moving time, Σ(value × time) / Σ time, over the rides with the value and a time above 0 (D7):
    heart_rate: Figure  # ppm
    cadence: Figure  # rpm
    temperature: Figure  # °C, may be negative
    power: Figure  # W: each ride's measured average power or, without one, Strava's estimate (D10)
    # The highest of the rides with the value; the top speed only over the rides of «Ritmo» (D1):
    max_speed: Figure  # km/h
    max_heart_rate: Figure  # ppm
    max_power: Figure  # W, measured only (D10)
    energy_total: Figure  # kJ: Σ each ride's measured energy or, without one, Strava's estimate (D33)
    energy: PerRide  # kJ, the same energy per ride (D5, D10)
    normalized_power: PerRide  # W, measured only: per ride, never one figure of the period (D7)


def _positive(value):
    return value is not None and value > 0


def _in_pace(ride):
    return (ride.sport_type or "").strip().lower() not in PACE_LEFT_OUT


def _order(ride):
    # D5: on a tie, the earliest start and then the lowest id.
    return (ride.started_at is None, ride.started_at, ride.pk)


def _field(name):
    """A reader of one stored value: (value or None, never an estimate)."""
    return lambda ride: (getattr(ride, name), False)


def _measured_or_estimated(measured, estimate):
    """A reader of one figure per ride (D10): the measured value if known (a known 0 too), otherwise Strava's estimate."""
    def read(ride):
        value = getattr(ride, measured)
        if value is not None:
            return value, False
        value = getattr(ride, estimate)
        return value, value is not None
    return read


POWER = _measured_or_estimated("average_power_w", "estimated_average_power_w")
ENERGY = _measured_or_estimated("energy_kj", "estimated_energy_kj")


def _known(rides, read):
    """(ride, value, estimated) of the rides with a value, in the order of D5."""
    entries = ((ride, *read(ride)) for ride in sorted(rides, key=_order))
    return [entry for entry in entries if entry[1] is not None]


def _per_ride(rides, read):
    known = _known(rides, read)
    if not known:
        return PerRide(None, None)
    ride, maximum, estimated = max(known, key=lambda entry: entry[1])  # the first of equal maxima: the earliest
    total = sum((value for _, value, _ in known), Decimal(0))
    return PerRide(total / len(known), maximum, ride, len(known), sum(flag for *_, flag in known), estimated)


def _weighted(rides, read):
    known = [entry for entry in _known(rides, read) if _positive(entry[0].moving_time_s)]
    if not known:
        return Figure(None)
    seconds = sum((ride.moving_time_s for ride, _, _ in known), Decimal(0))
    total = sum((value * ride.moving_time_s for ride, value, _ in known), Decimal(0))
    return Figure(total / seconds, len(known), sum(flag for *_, flag in known))


def _highest(rides, name, factor=1):
    known = [value for ride in rides if (value := getattr(ride, name)) is not None]
    return Figure(max(known) * factor, len(known)) if known else Figure(None)


def _sum(rides, read):
    known = _known(rides, read)
    if not known:
        return Figure(None)
    return Figure(sum((value for _, value, _ in known), Decimal(0)), len(known), sum(flag for *_, flag in known))


def summarize(rides):
    rides = list(rides)
    with localcontext() as ctx:
        ctx.prec = 50
        pace = [ride for ride in rides if _in_pace(ride)]
        moving = [ride for ride in pace if _positive(ride.distance_m) and _positive(ride.moving_time_s)]
        speed = Figure(None)
        if moving:
            distance = sum((ride.distance_m for ride in moving), Decimal(0))
            seconds = sum((ride.moving_time_s for ride in moving), Decimal(0))
            speed = Figure(distance * 3600 / (seconds * 1000), len(moving))
        over_distance = [ride for ride in pace if ride.elevation_gain_m is not None and _positive(ride.distance_m)]
        climb_percent = climb_per_km = Figure(None)
        if over_distance:
            climb = sum((ride.elevation_gain_m for ride in over_distance), Decimal(0))
            distance = sum((ride.distance_m for ride in over_distance), Decimal(0))
            climb_percent = Figure(100 * climb / distance, len(over_distance))
            climb_per_km = Figure(1000 * climb / distance, len(over_distance))
        over_time = [ride for ride in pace if ride.elevation_gain_m is not None and _positive(ride.moving_time_s)]
        climb_per_hour = Figure(None)
        if over_time:
            climb = sum((ride.elevation_gain_m for ride in over_time), Decimal(0))
            seconds = sum((ride.moving_time_s for ride in over_time), Decimal(0))
            climb_per_hour = Figure(climb * 3600 / seconds, len(over_time))
        return RideSummary(len(rides), len(rides) - len(pace), speed, climb_percent, climb_per_km, climb_per_hour,
                           _per_ride(rides, _field("distance_m")), _per_ride(rides, _field("moving_time_s")),
                           _per_ride(rides, _field("elevation_gain_m")),
                           heart_rate=_weighted(rides, _field("average_heart_rate_bpm")),
                           cadence=_weighted(rides, _field("average_cadence_rpm")),
                           temperature=_weighted(rides, _field("average_temperature_c")),
                           power=_weighted(rides, POWER),
                           max_speed=_highest(pace, "max_speed_mps", Decimal("3.6")),
                           max_heart_rate=_highest(rides, "max_heart_rate_bpm"),
                           max_power=_highest(rides, "max_power_w"),
                           energy_total=_sum(rides, ENERGY), energy=_per_ride(rides, ENERGY),
                           normalized_power=_per_ride(rides, _field("weighted_power_w")))
