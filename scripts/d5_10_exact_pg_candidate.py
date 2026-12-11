"""Synthetic PG16 migration, recovery and existing consumer qualification."""
import os
import sys
from pathlib import Path

URL = "postgresql://postgres:postgres@127.0.0.1:5432/iamina_d5_10_ci"
if (__name__ != "__main__" or not __debug__ or
        os.environ.get("GITHUB_ACTIONS") != "true" or
        os.environ.get("DATABASE_URL") != URL or
        os.environ.get("DJANGO_SETTINGS_MODULE") != "amina.settings" or
        os.environ.get("IAMINA_D1_HTTP_MODE") != "quarantine" or
        os.environ.get("VERCEL") or Path(".env").exists()):
    raise SystemExit("D5-10 isolated lab guard refused")

import json
from decimal import Decimal
from uuid import UUID
import django
django.setup()
from django.contrib.auth.models import User
from django.db import connection, transaction, IntegrityError
from django.db.migrations.executor import MigrationExecutor
from django.test import Client
from django.utils import timezone
from diabetes.models import LogEntry
from diabetes.api.v1.schemas import LogEntrySchema
from diabetes.services.clinical.sql_analytics import compute_kpis, compute_daily_averages
from diabetes.services.clinical.personal_response import _median_glucose
from diabetes.contracts.glucose_quantity_candidate import GlucoseQuantityCandidate
from d5_08_verify_drift_wire import consume

assert connection.vendor == "postgresql"
assert connection.settings_dict["HOST"] == "127.0.0.1"
assert connection.settings_dict["NAME"] == "iamina_d5_10_ci"
connection.ensure_connection()
assert 160000 <= connection.pg_version < 170000
assert not User.objects.exists() and not LogEntry.objects.exists()
OLD = ("diabetes", "0035_diabetesprofile_optional_type_codes")
NEW = ("diabetes", "0036_d5_exact_glucose_candidate")

def migrate(target):
    executor = MigrationExecutor(connection)
    executor.migrate([target])
    return executor.loader.project_state([target]).apps

def relation():
    with connection.cursor() as cur:
        cur.execute("SELECT pg_relation_filenode('diabetes_logentry'::regclass), atttypmod FROM pg_attribute WHERE attrelid='diabetes_logentry'::regclass AND attname='blood_sugar'")
        return cur.fetchone()

def historical_snapshot():
    with connection.cursor() as cur:
        cur.execute("""SELECT id, patient_id, client_uuid::text, blood_sugar::text,
                              source, logged_at, created_at, glycemic_context, meal_type
                       FROM diabetes_logentry ORDER BY id""")
        return cur.fetchall()

def expect_integrity(fn):
    try:
        with transaction.atomic():
            fn()
    except IntegrityError:
        return
    raise AssertionError("mutation unexpectedly accepted")

def envelope(i, raw, unit="mg/dL"):
    return {"version": "v1", "client_uuid": f"12345678-1234-4234-9234-{i:012}",
            "original_value": raw, "original_unit": unit,
            "provenance": "user_entered", "conversion_policy": "glucose-molar-mass-v1"}

def candidate_write(user, e):
    q = GlucoseQuantityCandidate(e["original_value"], e["original_unit"])
    return LogEntry.objects.create(patient=user, source="manual",
        client_uuid=UUID(e["client_uuid"]), blood_sugar=q.canonical_mg_dl,
        glucose_quantity_evidence=e, logged_at=timezone.now())

def assert_old(snapshot, kpis, daily, owner):
    # All historical values, original storage scale and metadata stay intact.
    assert historical_snapshot() == snapshot
    assert compute_kpis(owner.pk) == kpis
    assert compute_daily_averages(owner.pk) == daily

old_apps = migrate(OLD)
OldEntry = old_apps.get_model("diabetes", "LogEntry")
a = User.objects.create_user(username="d5-10-legacy-a")
b = User.objects.create_user(username="d5-10-candidate-b")
c = User.objects.create_user(username="d5-10-boundary-c")
for i, raw in enumerate(("30.00","53.99","54.00","69.99","70.00","103.25","180.00","600.00"), 100):
    OldEntry.objects.create(patient_id=a.pk, blood_sugar=Decimal(raw),
                            client_uuid=UUID(envelope(i, raw)["client_uuid"]),
                            source="manual", logged_at=timezone.now())
snapshot = historical_snapshot()
old_kpis = compute_kpis(a.pk)
old_daily = compute_daily_averages(a.pk)
assert old_kpis.log_count == 8 and len(old_daily) == 1
old_node, old_typmod = relation()
assert old_typmod != -1
migrate(NEW)
new_node, new_typmod = relation()
assert new_typmod == -1
assert new_node == old_node, "physical heap rewrite"
assert_old(snapshot, old_kpis, old_daily, a)
assert not LogEntry.objects.filter(glucose_quantity_evidence__isnull=False).exists()
print("D5_10_FORWARD_NO_REWRITE_LEGACY=PASS", flush=True)

# Reverse before exact writes, prove restoration of the old typmod and values,
# then re-apply without changing the surviving historical records.
migrate(OLD)
assert relation()[1] == old_typmod
assert_old(snapshot, old_kpis, old_daily, a)
migrate(NEW)
assert_old(snapshot, old_kpis, old_daily, a)
print("D5_10_EMPTY_REVERSE_REAPPLY=PASS", flush=True)

# Existing non-versioned writers still use their historical two-decimal storage.
legacy = LogEntry.objects.create(patient=a, blood_sugar=Decimal("112.345"),
                                 source="manual", logged_at=timezone.now())
legacy.refresh_from_db()
assert legacy.blood_sugar == Decimal("112.35")
assert legacy.glucose_quantity_evidence is None
legacy_id = legacy.pk
legacy.delete()
assert_old(snapshot, old_kpis, old_daily, a)

rows = json.loads(Path(sys.argv[1]).read_text())
assert len(rows) == 14 and sum(consume(r) for r in rows) == 12
accepted = []
for wire in rows:
    e = wire["envelope"]
    if not consume(wire):
        expect_integrity(lambda: candidate_write(b, e))
        assert not LogEntry.objects.filter(client_uuid=wire["uuid"]).exists()
        continue
    q = GlucoseQuantityCandidate(e["original_value"], e["original_unit"])
    row = candidate_write(b, e)
    row.refresh_from_db()
    assert row.blood_sugar == q.canonical_mg_dl
    assert row.glucose_quantity_evidence == e
    schema = LogEntrySchema.model_validate(row)
    assert schema.blood_sugar == float(q.canonical_mg_dl)
    assert q.display("mg/dL") == wire["mgDisplay"]
    assert q.display("mmol/L") == wire["mmolDisplay"]
    accepted.append(row)
assert len(accepted) == 12
# Existing ORM and SQL consumers use the same column; no second measure or
# COALESCE fallback can silently mix rounded and exact candidate values.
qs = LogEntry.objects.filter(patient=b).order_by("pk")
assert list(qs.values_list("blood_sugar", flat=True)) == [r.blood_sugar for r in accepted]
kpis = compute_kpis(b.pk)
daily = compute_daily_averages(b.pk)
assert kpis.log_count == 12 and daily[0]["entries"] == 12
assert abs(daily[0]["avg_glucose"] - float(sum(r.blood_sugar for r in accepted) / 12)) < 1e-10
assert _median_glucose(list(qs)) == _median_glucose(accepted)
assert compute_kpis(a.pk) == old_kpis
print("D5_10_DRIFT_PG_ORM_SQL=PASS 14/14; legacy_unchanged=8", flush=True)

# Adversarial direct SQL/ORM attempts (independent from the writer).
first = accepted[0]
assert not LogEntry.objects.filter(patient=a, pk=first.pk).exists()
expect_integrity(lambda: LogEntry.objects.filter(pk=first.pk).update(patient=a))
expect_integrity(lambda: LogEntry.objects.filter(pk=first.pk).update(blood_sugar=Decimal("100")))
expect_integrity(lambda: LogEntry.objects.filter(pk=first.pk).update(glucose_quantity_evidence=None))
expect_integrity(lambda: LogEntry.objects.filter(pk=first.pk).update(source="import"))
expect_integrity(lambda: LogEntry.objects.filter(pk=first.pk).update(client_uuid=UUID(envelope(300,"100")["client_uuid"])))
expect_integrity(lambda: LogEntry.objects.filter(pk=snapshot[0][0]).update(
    glucose_quantity_evidence=envelope(100,"30.00")))
bad = envelope(301,"100")
expect_integrity(lambda: LogEntry.objects.create(patient=b, source="manual",
    client_uuid=UUID(bad["client_uuid"]), blood_sugar=Decimal("101"), glucose_quantity_evidence=bad))
bad2 = dict(envelope(302,"100"), original_unit="g/L")
expect_integrity(lambda: LogEntry.objects.create(patient=b, source="manual",
    client_uuid=UUID(bad2["client_uuid"]), blood_sugar=Decimal("100"), glucose_quantity_evidence=bad2))
bad3 = dict(envelope(303,"100"), original_value=None)
expect_integrity(lambda: LogEntry.objects.create(patient=b, source="manual",
    client_uuid=UUID(bad3["client_uuid"]), blood_sugar=Decimal("100"), glucose_quantity_evidence=bad3))
first.refresh_from_db()
assert first.glucose_quantity_evidence == accepted[0].glucose_quantity_evidence
assert LogEntry.objects.filter(patient=b).count() == 12
print("D5_10_IMMUTABILITY_LEGACY_GUARD=PASS", flush=True)

# Existing boundary rules are observed, not changed or certified.
# Two exact decimals round onto a binary64 boundary; separately, existing
# SQL level-1 zones omit fractional intervals 69..70 and 180..181.
boundary_tokens = ("53.99999999999999999999999999","54","69.99999999999999999999999999",
                   "70","180","180.0001","181","250","250.0001")
boundary = [candidate_write(c, envelope(400+i, raw)) for i, raw in enumerate(boundary_tokens)]
def band(v):
    return 2 if v < 54 else (1 if v < 70 else 0)
differences = sum(band(r.blood_sugar) != band(float(r.blood_sugar)) for r in boundary)
assert differences == 2
observed = compute_kpis(c.pk)
assert observed.log_count == 9
assert observed.tbr_pct == 33.3 and observed.tir_pct == 22.2 and observed.tar_pct == 44.4
assert observed.tbr_level2_pct == 11.1 and observed.tbr_level1_pct == 11.1
assert observed.tar_level1_pct == 22.2 and observed.tar_level2_pct == 11.1
assert observed.gri is None
print("D5_10_BOUNDARY_OBSERVATION=PASS; exact_vs_binary_disagreements=2; SQL_zone_gaps=2; clinical_gate=HOLD", flush=True)

# Product admission remains quarantined. This is NOT an activated write path.
assert Client().get("/api/v1/logs").status_code == 503
assert Client().post("/api/v1/logs", data="{}", content_type="application/json").status_code == 503
# Reverse would silently round new measurements; explicitly refuse and retain rows.
before = historical_snapshot()
try:
    migrate(OLD)
except RuntimeError as exc:
    assert str(exc) == "Rollback refused: exact glucose evidence exists"
else:
    raise AssertionError("lossy rollback was not refused")
assert historical_snapshot() == before
assert LogEntry.objects.filter(glucose_quantity_evidence__isnull=False).count() == 21
assert relation()[1] == -1
assert compute_kpis(a.pk) == old_kpis
print("D5_10_LOSSY_REVERSE_REFUSED_QUARANTINE=PASS", flush=True)
print("D5_10_CANDIDATE_PASS; product activation, clinical review, full consumers and FUE HOLD", flush=True)
