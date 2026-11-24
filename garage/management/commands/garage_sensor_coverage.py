"""Coverage of garage-051's statistics fields for one owner (D34): counts only, and writes nothing.

For each field of STATISTICS_METRICS and each modality: how many of the owner's rides have it, and how many of the
owner's active Strava sources (not withdrawn) do, out of how many. «Has it» is not null: a 0 is a reading. A ride
counts by its own modality and a source by Strava's. Never a value, a name nor a date: a modality outside Garage's
cycling keys may be typed by hand, so it is counted as «otra modalidad» without printing it.

After the seven, the measured average power, counted the same way: a Strava source has it only with a power meter
(device_watts true), and then its estimates are null by design. Without it the seven cannot tell a power meter from
missing estimates; with it, the sources without a meter are the total minus the measured ones (spec §10.6).
"""
from django.core.management.base import BaseCommand
from django.db.models import Count

from garage.models import ActivitySource, Ride
from garage.ride_values import STATISTICS_METRICS
from garage.sports import CYCLING_KEYS

from .garage_import_probikegarage import owner

OTHER = "otra modalidad"
BLANK = "sin modalidad"
MEASURED_POWER = "average_power_w"
FIELDS = (*STATISTICS_METRICS, MEASURED_POWER)
LABELS = {MEASURED_POWER: f"{MEASURED_POWER} (medida, con potenciómetro)"}


def modality(sport_type):
    key = (sport_type or "").strip().lower()
    if not key:
        return BLANK
    return key if key in CYCLING_KEYS else OTHER


def counts(queryset):
    """{modality: {"total": rows, field: rows with the field}}, in one grouped query."""
    groups = {}
    rows = queryset.order_by().values("sport_type").annotate(
        total=Count("pk"), **{f"with_{field}": Count(field) for field in FIELDS})
    for row in rows:
        group = groups.setdefault(modality(row["sport_type"]), dict.fromkeys(("total", *FIELDS), 0))
        group["total"] += row["total"]
        for field in FIELDS:
            group[field] += row[f"with_{field}"]
    return groups


def table(groups):
    order = sorted(key for key in groups if key not in (OTHER, BLANK)) + [key for key in (OTHER, BLANK) if key in groups]
    total = sum(group["total"] for group in groups.values())
    lines = []
    for field in FIELDS:
        parts = [f"todas {sum(group[field] for group in groups.values())}/{total}"]
        parts += [f"{key} {groups[key][field]}/{groups[key]['total']}" for key in order]
        lines.append(f"{LABELS.get(field, field)}: " + " · ".join(parts))
    return lines, total


def plural(count, singular, many):
    return f"{count} {singular if count == 1 else many}"


class Command(BaseCommand):
    help = ("Cuenta, por cada campo de estadísticas de garage-051 y por modalidad, en cuántas salidas del propietario hay "
            "dato y en cuántas de sus fuentes de Strava activas, de cuántas; después, lo mismo de la potencia media "
            "medida (con potenciómetro). Nunca valores, nombres ni fechas. No escribe nada.")

    def add_arguments(self, parser):
        parser.add_argument("--owner", required=True, type=int, help="ID del usuario de Garage")

    def handle(self, *args, **options):
        actor = owner(options["owner"])
        rides, ride_total = table(counts(Ride.objects.filter(owner_id=actor.pk)))
        sources, source_total = table(counts(ActivitySource.objects.filter(
            owner_id=actor.pk, source_kind="strava", withdrawn_at__isnull=True)))
        self.stdout.write("\n".join([
            "Cobertura de los campos de estadísticas: sólo recuentos, sin valores, nombres ni fechas.",
            "",
            "Salidas con dato / salidas, por modalidad de la salida:",
            *rides,
            "",
            "Fuentes de Strava activas con dato / fuentes, por modalidad de la fuente (la de Strava):",
            *sources,
            "",
            f"Total: {plural(ride_total, 'salida', 'salidas')} y "
            f"{plural(source_total, 'fuente de Strava activa', 'fuentes de Strava activas')}.",
        ]))
