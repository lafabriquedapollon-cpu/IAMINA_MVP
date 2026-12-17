"""Synthetic PG16 candidate qualification. No product admission or external DB."""
import os
from pathlib import Path
from decimal import Decimal
from copy import deepcopy
from unittest.mock import patch
from uuid import uuid4

if (
    not __debug__
    or os.environ.get("GITHUB_ACTIONS") != "true"
    or os.environ.get("IAMINA_D1_HTTP_MODE") != "quarantine"
    or os.environ.get("DATABASE_URL") != "postgresql://postgres:postgres@127.0.0.1:5432/iamina_d5_12_ci"
    or os.environ.get("VERCEL")
    or Path(".env").exists()
    or Path("../.env").exists()
):
    raise RuntimeError("isolated synthetic CI required")

import django
django.setup()
from django.contrib.auth.models import User
from django.db import connection, IntegrityError, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from core.native_auth import issue_native_token, revoke_native_tokens, NativeTokenError
from diabetes.models import LogEntry
from diabetes.services.d5_dev_isolation import require_isolated_dev
from diabetes.services.d5_dev_snapshot import save_dev_snapshot
from diabetes.services.d5_dev_exact_read import read_dev_exact_glucose

require_isolated_dev(connection)
assert not User.objects.exists() and not LogEntry.objects.exists()

def refused(error, call):
    try:
        with transaction.atomic():
            call()
    except error:
        return
    raise AssertionError("expected refusal: " + error.__name__)

a = User.objects.create_user(username="d5-synthetic-a")
b = User.objects.create_user(username="d5-synthetic-b")
ta, tb = issue_native_token(a), issue_native_token(b)
uid = str(uuid4())
payload = {
    "envelope": {"version": "v1", "client_uuid": uid, "original_value": "7.83",
                 "original_unit": "mmol/L", "provenance": "user_entered",
                 "conversion_policy": "glucose-molar-mass-v1"},
    "context": {"logged_at": (timezone.now() - timezone.timedelta(minutes=5)).isoformat(),
                "glycemic_context": "", "meal_type": "", "meal_description": "",
                "meal_items": [], "meal_portions": []},
}
result, created = save_dev_snapshot(a, payload)
assert created and Decimal(result["canonical_exact"]) == Decimal("141.0620697")
row = LogEntry.objects.get(client_uuid=uid)
assert row.blood_sugar == Decimal("141.0620697")
assert row.glucose_quantity_evidence == payload["envelope"]
again, created = save_dev_snapshot(a, payload)
assert not created and again == result and LogEntry.objects.count() == 1
refused(ValueError, lambda: save_dev_snapshot(b, payload))
different = deepcopy(payload)
different["envelope"]["original_value"] = "7.84"
refused(ValueError, lambda: save_dev_snapshot(a, different))
noncanonical = deepcopy(payload)
noncanonical["envelope"]["original_value"] = "7.830"
refused(ValueError, lambda: save_dev_snapshot(a, noncanonical))
refused(IntegrityError, lambda: LogEntry.objects.filter(pk=row.pk).update(blood_sugar=Decimal("140")))
refused(IntegrityError, lambda: LogEntry.objects.filter(pk=row.pk).update(patient=b))
refused(IntegrityError, lambda: LogEntry.objects.filter(pk=row.pk).update(glucose_quantity_evidence=None))
legacy = LogEntry.objects.create(patient=a, blood_sugar=Decimal("100.126"))
legacy.refresh_from_db()
assert legacy.blood_sugar == Decimal("100.13") and legacy.glucose_quantity_evidence is None
refused(IntegrityError, lambda: LogEntry.objects.filter(pk=legacy.pk).update(glucose_quantity_evidence=payload["envelope"]))
bad = deepcopy(payload["envelope"])
bad["client_uuid"] = str(uuid4())
refused(IntegrityError, lambda: LogEntry.objects.create(patient=a, client_uuid=bad["client_uuid"],
    source="manual", blood_sugar=Decimal("140"), glucose_quantity_evidence=bad))
before = list(LogEntry.objects.order_by("pk").values())
for lang, label in [("fr", "Glycémie"), ("en", "Glucose"), ("ar", "سكر الدم")]:
    read = read_dev_exact_glucose(ta, uid, lang)
    assert read.resolution.reply == label + ": 7.83 mmol/L."
    assert read.fact.rendered_value == "7.83 mmol/L"
    assert read.fact.egress_policy.value == "local_only"
    assert read.fact.provenance_ref.startswith("d5-v1:" + uid + ":")
refused(ValueError, lambda: read_dev_exact_glucose(tb, uid, "fr"))
refused(ValueError, lambda: read_dev_exact_glucose(ta, str(uuid4()), "fr"))
refused(ValueError, lambda: read_dev_exact_glucose(ta, uid, "ar-MA"))
refused(NativeTokenError, lambda: read_dev_exact_glucose("invalid", uid, "fr"))
with patch.dict(os.environ, {"VERCEL": "1"}):
    refused(RuntimeError, lambda: save_dev_snapshot(a, payload))
    refused(RuntimeError, lambda: read_dev_exact_glucose(ta, uid, "fr"))
revoke_native_tokens(a)
refused(NativeTokenError, lambda: read_dev_exact_glucose(ta, uid, "fr"))
assert list(LogEntry.objects.order_by("pk").values()) == before
# Reverse must fail without deleting exact evidence; candidate is not reversible with rows.
refused(RuntimeError, lambda: MigrationExecutor(connection).migrate([("diabetes", "0035_diabetesprofile_optional_type_codes")]))
assert LogEntry.objects.get(pk=row.pk).blood_sugar == Decimal("141.0620697")
print("D5_STORAGE_READ_DELTA_PASS exact_write retry conflict owner_isolation immutability legacy_rounding read_fr_en_ar revoke rollback_refusal no_mutation")
