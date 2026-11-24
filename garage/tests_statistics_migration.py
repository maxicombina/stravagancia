"""Migration 0013 (garage-051): sensor and estimated columns and the weekly goal; additive and reversible."""
from datetime import date, datetime, timedelta, timezone as datetime_timezone
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

BEFORE = [("garage", "0012_elevation_power")]
AFTER = [("garage", "0013_sensors_and_weekly_goal")]
# Spec §6.2, in its order. Only the temperature may be negative.
NEW_FIELDS = ("max_speed_mps", "average_heart_rate_bpm", "max_heart_rate_bpm", "average_cadence_rpm",
              "average_temperature_c", "estimated_average_power_w", "estimated_energy_kj")
UNSIGNED = tuple(field for field in NEW_FIELDS if field != "average_temperature_c")
GOAL_COLUMNS = {"id", "owner_id", "created_at", "updated_at", "valid_from", "distance_m"}
OLD_ROWS = ("Ride", "ActivitySource", "ItemUsage", "MaintenanceRule", "MaintenanceSnooze")
MONDAY = date(2026, 11, 16)


def migrate(targets):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    return executor.loader.project_state(targets).apps


def columns(table):
    with connection.cursor() as cursor:
        return {column.name for column in connection.introspection.get_table_description(cursor, f"garage_{table}")}


def tables():
    with connection.cursor() as cursor:
        return set(connection.introspection.table_names(cursor))


def snapshot(apps):
    """Every column of the rows that existed before 0013, in a stable order."""
    return {name: list(apps.get_model("garage", name).objects.order_by("pk").values()) for name in OLD_ROWS}


class StatisticsMigrationTests(TransactionTestCase):
    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def rejects(self, model, pk, constraint, **values):
        with self.assertRaises(IntegrityError) as caught, transaction.atomic():
            model.objects.filter(pk=pk).update(**values)
        self.assertEqual(caught.exception.__cause__.diag.constraint_name, constraint)

    def test_existing_rows_survive_new_checks_apply_and_it_reverses(self):
        apps = migrate(BEFORE)
        get = lambda name: apps.get_model("garage", name)  # noqa: E731
        user = apps.get_model("auth", "User").objects.create(username="statistics-migration")
        start = datetime(2026, 1, 2, 10, tzinfo=datetime_timezone.utc)
        bike = get("Bike").objects.create(owner=user, name="Gravel")
        category = get("Category").objects.create(owner=user, name="Piezas")
        chain = get("Item").objects.create(owner=user, name="Cadena", category=category)
        ride = get("Ride").objects.create(
            owner=user, started_at=start, bike=bike, name="Vuelta", sport_type="gravel_ride", notes="Nota",
            distance_m=Decimal("1234.567"), moving_time_s=Decimal("3600"), elevation_gain_m=Decimal("250.5"),
            average_power_w=Decimal("180"), energy_kj=Decimal("650"), manual_overrides={"name": "Vuelta"},
            field_provenance={"distance_m": {"kind": "fit", "source_id": "fit", "updated_at": "2026-01-02T10:00:00+00:00"}})
        fit = get("ActivitySource").objects.create(owner=user, ride=ride, file_hash="a" * 64, session_index=0,
                                                   parser_version="fitdecode-0.11.0", started_at=start,
                                                   distance_m=Decimal("1234.567"), average_power_w=Decimal("180"))
        strava = get("ActivitySource").objects.create(owner=user, ride=ride, source_kind="strava", external_id=99, file_hash="b" * 64,
                                                      session_index=0, parser_version="strava-api-v3", started_at=start,
                                                      distance_m=Decimal("1230"), elevation_gain_m=Decimal("248"), gear_id="b1")
        get("ItemUsage").objects.create(owner=user, item=chain, ride=ride, started_at=start, bike=bike,
                                        distance_m=Decimal("1234.567"), elevation_gain_m=Decimal("250.5"), resolution=[])
        kind = get("ServiceType").objects.create(owner=user, name="Revisión")
        rule = get("MaintenanceRule").objects.create(owner=user, item=chain, service_type=kind, distance_m=Decimal("5000"))
        get("MaintenanceSnooze").objects.create(owner=user, rule=rule, started_at=start, reference_at=start, calendar_days=7)
        before = snapshot(apps)
        self.assertTrue(all(before.values()))
        for table in ("ride", "activitysource"):
            self.assertFalse(set(NEW_FIELDS) & columns(table))
        self.assertNotIn("garage_weeklygoal", tables())

        apps = migrate(AFTER)
        get = lambda name: apps.get_model("garage", name)  # noqa: E731
        Ride, Source = get("Ride"), get("ActivitySource")
        for table in ("ride", "activitysource"):
            self.assertTrue(set(NEW_FIELDS) <= columns(table))
        for table in ("itemusage", "maintenancerule", "maintenancesnooze"):  # nothing new reaches usage or maintenance
            self.assertFalse(set(NEW_FIELDS) & columns(table))
        self.assertIn("garage_weeklygoal", tables())
        self.assertEqual(columns("weeklygoal"), GOAL_COLUMNS)
        # The rows of before: every old column intact, every new one unknown.
        for name, rows in before.items():
            self.assertEqual(list(get(name).objects.order_by("pk").values(*rows[0])), rows)
        for model, pk in ((Ride, ride.pk), (Source, fit.pk), (Source, strava.pk)):
            self.assertEqual(model.objects.filter(pk=pk).values_list(*NEW_FIELDS).get(), (None,) * len(NEW_FIELDS))

        # CHECKs: the format of the column, not the plausibility of a reading (that is D8, when reading Strava).
        for model, pk, prefix in ((Ride, ride.pk, "garage_ride"), (Source, fit.pk, "garage_activitysource"),
                                  (Source, strava.pk, "garage_activitysource")):
            for field in UNSIGNED:  # a heart rate of -1, a negative estimate…
                self.rejects(model, pk, f"{prefix}_{field}_valid", **{field: Decimal("-1")})
                self.rejects(model, pk, f"{prefix}_{field}_valid", **{field: Decimal("-0.001")})
                model.objects.filter(pk=pk).update(**{field: Decimal("0")})
            for value in ("-100.001", "100.001", "-1000"):
                self.rejects(model, pk, f"{prefix}_average_temperature_c_valid", average_temperature_c=Decimal(value))
            for value in ("-100", "-30", "-0.001", "0", "100"):
                model.objects.filter(pk=pk).update(average_temperature_c=Decimal(value))
                self.assertEqual(model.objects.filter(pk=pk).values_list("average_temperature_c", flat=True).get(), Decimal(value))

        # Reversible, also with a goal and new values stored: the columns and the table go, the old data stays.
        get("WeeklyGoal").objects.create(owner_id=user.pk, valid_from=MONDAY, distance_m=Decimal("65000"))
        Ride.objects.filter(pk=ride.pk).update(average_heart_rate_bpm=Decimal("142"), estimated_energy_kj=Decimal("1180"))
        apps = migrate(BEFORE)
        for table in ("ride", "activitysource"):
            self.assertFalse(set(NEW_FIELDS) & columns(table))
        self.assertNotIn("garage_weeklygoal", tables())
        self.assertEqual(snapshot(apps), before)

    def test_weekly_goal_constraints(self):
        apps = migrate(AFTER)
        Goal, User = apps.get_model("garage", "WeeklyGoal"), apps.get_model("auth", "User")
        owner, other = User.objects.create(username="goal-owner"), User.objects.create(username="goal-other")
        goal = Goal.objects.create(owner=owner, valid_from=MONDAY, distance_m=Decimal("65000"))

        # From 1 to 2.000 km, in metres; NULL is «no goal from this Monday».
        for distance in (Decimal("1000"), Decimal("2000000"), Decimal("65000.5"), None):
            Goal.objects.filter(pk=goal.pk).update(distance_m=distance)
            self.assertEqual(Goal.objects.get(pk=goal.pk).distance_m, distance)
        for distance in ("0", "999.999", "2000000.001", "-65000"):
            self.rejects(Goal, goal.pk, "garage_weeklygoal_distance_valid", distance_m=Decimal(distance))

        # valid_from is a Monday (ISO day 1): never a Tuesday, a Saturday or a Sunday.
        self.assertEqual(MONDAY.isoweekday(), 1)
        for day in (MONDAY + timedelta(days=1), MONDAY + timedelta(days=5), MONDAY - timedelta(days=1)):
            self.rejects(Goal, goal.pk, "garage_weeklygoal_monday", valid_from=day)
        Goal.objects.filter(pk=goal.pk).update(valid_from=MONDAY - timedelta(days=7))
        Goal.objects.filter(pk=goal.pk).update(valid_from=MONDAY)
        # A goal always has its Monday: NULL would pass «ISO day 1» (unknown is accepted) and would
        # never collide in the unique constraint, so it is the column itself that refuses it.
        for write in (lambda: Goal.objects.filter(pk=goal.pk).update(valid_from=None),
                      lambda: Goal.objects.create(owner=other, valid_from=None, distance_m=Decimal("65000"))):
            with self.assertRaises(IntegrityError) as caught, transaction.atomic():
                write()
            self.assertEqual(caught.exception.__cause__.pgcode, "23502")  # not_null_violation
            self.assertEqual(caught.exception.__cause__.diag.column_name, "valid_from")
        self.assertEqual(Goal.objects.get(pk=goal.pk).valid_from, MONDAY)
        self.assertFalse(Goal.objects.filter(owner=other).exists())

        # One row per owner and Monday; another Monday, or someone else's same Monday, is fine.
        with self.assertRaises(IntegrityError) as caught, transaction.atomic():
            Goal.objects.create(owner=owner, valid_from=MONDAY, distance_m=Decimal("80000"))
        self.assertEqual(caught.exception.__cause__.diag.constraint_name, "garage_weeklygoal_one_per_week")
        Goal.objects.create(owner=owner, valid_from=MONDAY + timedelta(days=7), distance_m=None)
        Goal.objects.create(owner=other, valid_from=MONDAY, distance_m=Decimal("65000"))
        self.assertEqual(sorted(Goal.objects.values_list("owner__username", "valid_from")),
                         [("goal-other", MONDAY), ("goal-owner", MONDAY), ("goal-owner", MONDAY + timedelta(days=7))])

    def test_weekly_goal_model_validates_what_the_database_enforces(self):
        from garage.models import WeeklyGoal

        owner = get_user_model().objects.create(username="goal-model")
        later = WeeklyGoal(owner=owner, valid_from=MONDAY + timedelta(days=7), distance_m=None)
        later.full_clean()
        later.save()
        first = WeeklyGoal(owner=owner, valid_from=MONDAY, distance_m=Decimal("65000"))
        first.full_clean()
        first.save()
        self.assertEqual([goal.valid_from for goal in WeeklyGoal.objects.filter(owner=owner)],
                         [MONDAY, MONDAY + timedelta(days=7)])  # ordered by the Monday it starts
        self.assertIn(MONDAY.isoformat(), str(first))

        for values, constraint in (({"valid_from": MONDAY + timedelta(days=1)}, "garage_weeklygoal_monday"),
                                   ({"valid_from": MONDAY - timedelta(days=1)}, "garage_weeklygoal_monday"),
                                   ({"valid_from": MONDAY + timedelta(days=14), "distance_m": Decimal("999.999")},
                                    "garage_weeklygoal_distance_valid"),
                                   ({"valid_from": MONDAY + timedelta(days=14), "distance_m": Decimal("2000000.001")},
                                    "garage_weeklygoal_distance_valid")):
            candidate = WeeklyGoal(owner=owner, **{"distance_m": Decimal("65000"), **values})
            with self.assertRaises(ValidationError) as caught:
                candidate.full_clean()
            self.assertIn(constraint, str(caught.exception))
        with self.assertRaises(ValidationError) as caught:
            WeeklyGoal(owner=owner, valid_from=MONDAY, distance_m=Decimal("80000")).full_clean()
        self.assertEqual([error.code for error in caught.exception.error_dict["__all__"]], ["unique_together"])
        # Without a Monday there is no goal: the field is required, before any CHECK (which would let NULL pass).
        with self.assertRaises(ValidationError) as caught:
            WeeklyGoal(owner=owner, valid_from=None, distance_m=Decimal("65000")).full_clean()
        self.assertEqual(list(caught.exception.error_dict), ["valid_from"])
        self.assertEqual(WeeklyGoal.objects.filter(owner=owner).count(), 2)
