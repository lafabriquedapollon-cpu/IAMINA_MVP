"""D5-13 PG16 exact descriptive candidate; no product admission or clinical KPI switch."""
import os,sys
from pathlib import Path
URL="postgresql://postgres:postgres@127.0.0.1:5432/iamina_d5_13_ci"
if (__name__!="__main__" or not __debug__ or os.environ.get("GITHUB_ACTIONS")!="true"
    or os.environ.get("DATABASE_URL")!=URL or os.environ.get("DJANGO_SETTINGS_MODULE")!="amina.settings"
    or os.environ.get("IAMINA_D1_HTTP_MODE")!="quarantine" or os.environ.get("VERCEL") or Path(".env").exists()):
    raise SystemExit("D5-13 isolation refused")
import json
from decimal import Decimal
import django
django.setup()
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from diabetes.models import LogEntry
from diabetes.services.d5_dev_snapshot import decode_snapshot
from diabetes.contracts.glucose_boundary_candidate import SQL_BAND
from diabetes.services.clinical.sql_analytics import compute_kpis
assert connection.vendor=="postgresql" and connection.settings_dict["HOST"]=="127.0.0.1"
assert connection.settings_dict["NAME"]=="iamina_d5_13_ci"
assert not User.objects.exists() and not LogEntry.objects.exists()
a,b=[User.objects.create_user(username=f"d5-13-{x}") for x in ("a","b")]
payload=json.loads(Path(sys.argv[1]).read_text())
uid,e,values,band=decode_snapshot(payload)
row=LogEntry.objects.create(patient=a,client_uuid=uid,glucose_quantity_evidence=e,**values)
row.refresh_from_db()
assert row.blood_sugar==Decimal("100") and band=="IN"
legacy=LogEntry.objects.create(patient=a,blood_sugar=Decimal("69.99"))
LogEntry.objects.create(patient=b,blood_sugar=Decimal("600"))
with connection.cursor() as cur:
    cur.execute("SELECT avg(value),count(*),count(*) FILTER (WHERE band='IN') FROM (SELECT value,"+SQL_BAND+""" AS band FROM
    (SELECT blood_sugar AS value FROM diabetes_logentry WHERE patient_id=%s AND glucose_quantity_evidence IS NOT NULL) q) p""",[a.pk])
    assert cur.fetchone()==(Decimal("100"),1,1)
legacy.refresh_from_db()
assert legacy.blood_sugar==Decimal("69.99") and legacy.glucose_quantity_evidence is None
assert compute_kpis(a.pk).log_count==2
assert Client().post("/api/v1/logs",data="{}",content_type="application/json").status_code==503
print("D5_13_PG_EXACT_DESCRIPTIVE=PASS; candidate-only partition, legacy preserved, owner isolation, quarantine")
