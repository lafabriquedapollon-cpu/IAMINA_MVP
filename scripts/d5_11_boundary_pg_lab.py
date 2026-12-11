"""D5-11 isolated actual PG16 partition and independent Fraction oracle."""
import os
import sys
from pathlib import Path

URL = "postgresql://postgres:postgres@127.0.0.1:5432/iamina_d5_11_ci"
if (__name__ != "__main__" or not __debug__ or
        os.environ.get("GITHUB_ACTIONS") != "true" or
        os.environ.get("DATABASE_URL") != URL or
        os.environ.get("DJANGO_SETTINGS_MODULE") != "amina.settings" or
        os.environ.get("IAMINA_D1_HTTP_MODE") != "quarantine" or
        os.environ.get("VERCEL") or Path(".env").exists()):
    raise SystemExit("D5-11 lab guard refused")

import json
import re
from collections import Counter
from decimal import Decimal
from fractions import Fraction
from uuid import UUID
import django
django.setup()
from django.contrib.auth.models import User
from django.db import connection, transaction, IntegrityError
from django.test import Client
from diabetes.models import LogEntry
from diabetes.contracts.glucose_boundary_candidate import classify_token, SQL_BAND
from diabetes.services.clinical.sql_analytics import compute_kpis

assert connection.vendor == "postgresql"
assert connection.settings_dict["HOST"] == "127.0.0.1"
assert connection.settings_dict["NAME"] == "iamina_d5_11_ci"
connection.ensure_connection()
assert 160000 <= connection.pg_version < 170000
assert not User.objects.exists() and not LogEntry.objects.exists()

def oracle(raw, unit):
    # Independent rational reference, without candidate or float arithmetic.
    if (unit not in ("mg/dL", "mmol/L") or not 1 <= len(raw) <= 32
            or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", raw)):
        return None
    exact = Fraction(raw) * (Fraction(1801559, 100000) if unit == "mmol/L" else 1)
    if not 30 <= exact <= 600:
        return None
    intervals = {"L2": 30 <= exact < 54, "L1": 54 <= exact < 70,
                 "IN": 70 <= exact <= 180, "H1": 180 < exact <= 250,
                 "H2": 250 < exact <= 600}
    labels = [key for key, selected in intervals.items() if selected]
    assert len(labels) == 1
    return exact, labels[0]

cases = json.loads(Path(sys.argv[1]).read_text())
assert len(cases) == 53 and len({c["id"] for c in cases}) == 53
owner = User.objects.create_user(username="d5-11-boundary-a")
other = User.objects.create_user(username="d5-11-boundary-b")
legacy = LogEntry.objects.create(patient=owner, blood_sugar=Decimal("69.99"))
legacy.refresh_from_db()
legacy_before = (legacy.blood_sugar, legacy.glucose_quantity_evidence)
assert legacy_before == (Decimal("69.99"), None)
counts = Counter()
accepted = rejected = probe_accepted = 0

def envelope_for(i, raw, unit):
    uid = str(UUID(f"12345678-1234-4234-9234-{i:012}"))
    return {"version": "v1", "client_uuid": uid, "original_value": raw,
            "original_unit": unit, "provenance": "user_entered",
            "conversion_policy": "glucose-molar-mass-v1"}

def sql_band(value):
    with connection.cursor() as cur:
        cur.execute("SELECT " + SQL_BAND + " FROM (SELECT %s::numeric AS value) p", [value])
        return cur.fetchone()[0]

for i, case in enumerate(cases, 1):
    raw, unit, expected = case["raw"], case["unit"], case["band"]
    reference = oracle(raw, unit)
    candidate = classify_token(raw, unit)
    assert (reference[1] if reference else None) == expected, case["id"]
    assert (candidate[1] if candidate else None) == expected, case["id"]
    if candidate:
        assert Fraction(candidate[0]) == reference[0] == Fraction(case["exact"]), case["id"]
        assert sql_band(candidate[0]) == expected
        if not case["v1"]:
            probe_accepted += 1
            continue
        e = envelope_for(i, raw, unit)
        row = LogEntry.objects.create(patient=owner, source="manual", client_uuid=e["client_uuid"],
            blood_sugar=candidate[0], glucose_quantity_evidence=e)
        row.refresh_from_db()
        assert row.blood_sugar == candidate[0] and row.glucose_quantity_evidence == e
        counts[expected] += 1
        accepted += 1
    else:
        rejected += 1
        if case["v1"]:
            exact = Decimal(raw) * (Decimal("18.01559") if unit == "mmol/L" else Decimal(1))
            assert sql_band(exact) is None
            e = envelope_for(i, raw, unit)
            try:
                with transaction.atomic():
                    LogEntry.objects.create(patient=owner, source="manual", client_uuid=e["client_uuid"],
                        blood_sugar=exact, glucose_quantity_evidence=e)
            except IntegrityError:
                pass
            else:
                raise AssertionError("out-of-bounds v1 write accepted")
            assert not LogEntry.objects.filter(client_uuid=e["client_uuid"]).exists()

LogEntry.objects.create(patient=other, blood_sugar=Decimal("600"))
with connection.cursor() as cur:
    cur.execute("SELECT band,count(*) FROM (SELECT " + SQL_BAND + """ AS band
        FROM (SELECT blood_sugar AS value FROM diabetes_logentry
              WHERE patient_id=%s AND glucose_quantity_evidence IS NOT NULL) source
        ) grouped GROUP BY band""", [owner.pk])
    assert dict(cur.fetchall()) == dict(counts)
    cur.execute("SELECT count(*) FROM diabetes_logentry WHERE patient_id=%s AND glucose_quantity_evidence IS NULL", [owner.pk])
    assert cur.fetchone()[0] == 1
legacy.refresh_from_db()
assert (legacy.blood_sugar, legacy.glucose_quantity_evidence) == legacy_before
assert LogEntry.objects.filter(patient=other).count() == 1
assert compute_kpis(owner.pk).log_count == accepted + 1
assert Client().post("/api/v1/logs", data="{}", content_type="application/json").status_code == 503
assert accepted == 30 and rejected == 17 and probe_accepted == 6
print(f"D5_11_PYTHON_PG_ORACLE=PASS {len(cases)}/{len(cases)}; stored_v1={accepted}; rejected={rejected}; probe_only={probe_accepted}", flush=True)
print(f"D5_11_PG_PARTITION=PASS {dict(sorted(counts.items()))}; legacy excluded from candidate; owner isolation and quarantine PASS", flush=True)
print("D5_11_CANDIDATE_PASS; no runtime or clinical release", flush=True)
