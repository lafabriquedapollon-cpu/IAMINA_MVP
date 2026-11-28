"""Offline smoke of the standalone package, run in its reduced venv."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

root = Path(sys.argv[1]).resolve()
manifest = json.loads((root / "manifest.json").read_text())
payload = root / "payload"
digest = lambda data: hashlib.sha256(data).hexdigest()
assert digest((root / "physical-lab.zip").read_bytes()) == manifest["archive_sha256"]
with ZipFile(root / "physical-lab.zip") as z:
    assert sorted(z.namelist()) == sorted(manifest["files"])
    for name, record in manifest["files"].items():
        assert digest(z.read(name)) == record["sha256"]
        assert z.read(name) == (payload / name).read_bytes()
assert {str(p.relative_to(payload)) for p in payload.rglob("*") if p.is_file()} == set(manifest["files"])
assert not (payload / "amina/settings.py").exists()
assert not (payload / "amina/vercel_settings.py").exists()
assert not (payload / "amina/wsgi.py").exists()
assert not (payload / "manage.py").exists()
assert json.loads((payload / "vercel.json").read_text())["git"]["deploymentEnabled"] is False
base = {
    "VERCEL": "1", "VERCEL_ENV": "preview",
    "VERCEL_PROJECT_ID": "prj_hnlWE6QdXtWvYVfwe2JVAqIKPUiP",
    "VERCEL_URL": "iamina-d1-6-safari-django-preview-20261113-84yi058tz.vercel.app",
    "IAMINA_PHYSICAL_E2E": "synthetic-v1",
    "IAMINA_D1_SAFARI_LAB_ONLY": "synthetic-preview-v1",
    "IAMINA_ENV": "development",
    "IAMINA_PHYSICAL_OPERATOR_SHA256": "a"*64,
    "IAMINA_PHYSICAL_ISSUER_PKCS8": "a"*180,
    "SECRET_KEY": "synthetic-not-a-secret-" + "x"*32,
    "DATABASE_URL": "postgresql://d1_physical_runtime:unused@ep-misty-mode-bg8cgp32.c-9.eu-central-1.aws.neon.tech/iamina_physical_lab?sslmode=verify-full&sslrootcert=system",
    "DJANGO_SETTINGS_MODULE": "amina.vercel_settings",
}
program = """
import sys
sys.path.insert(0, sys.argv[1])
from django.db.backends.base.base import BaseDatabaseWrapper
def forbid(*args, **kwargs):
    raise AssertionError("network DB connection forbidden in package smoke")
BaseDatabaseWrapper.connect = forbid
try:
    from api.index import app
except ValueError as exc:
    assert str(exc) == "Physical lab configuration refused"
    assert "amina.settings" not in sys.modules
    assert "amina.vercel_settings" not in sys.modules
    print("REFUSED")
else:
    from django.conf import settings
    from django.test import Client
    from core.d1_physical_lab_web import MODULES
    import psycopg2
    from psycopg2.extensions import libpq_version, parse_dsn
    assert callable(app) and settings.SETTINGS_MODULE == "amina.physical_lab_settings"
    assert settings.ROOT_URLCONF == "core.d1_physical_lab_web" and not settings.INSTALLED_APPS
    assert "amina.settings" not in sys.modules and "amina.vercel_settings" not in sys.modules
    assert libpq_version() >= 160000
    assert parse_dsn("sslmode=verify-full sslrootcert=system")["sslrootcert"] == "system"
    assert settings.DATABASES["default"]["OPTIONS"]["sslrootcert"] == "system"
    client = Client(HTTP_HOST=settings.ALLOWED_HOSTS[0], HTTP_X_FORWARDED_PROTO="https")
    for path in ["/"] + ["/assets/" + n for n in sorted(MODULES | {"physical.css"})]:
        result = client.get(path, secure=True)
        assert result.status_code == 200 and result["Cache-Control"] == "no-store", path
        assert "frame-ancestors 'none'" in result["Content-Security-Policy"]
    assert client.get("/api/v1/patients", secure=True).status_code == 404
    assert client.get("/admin/", secure=True).status_code == 404
    assert client.get("/assets/../settings.py", secure=True).status_code != 200
    print("ISOLATED", libpq_version())
"""
cases = {
    "valid": base,
    "all_markers_missing": {},
    "missing_flag": {k:v for k,v in base.items() if k != "IAMINA_PHYSICAL_E2E"},
    "wrong_project": {**base, "VERCEL_PROJECT_ID": "wrong"},
    "production": {**base, "VERCEL_ENV": "production"},
    "wrong_db": {**base, "DATABASE_URL": "postgresql://owner:unused@wrong.test/other"},
    "missing_issuer": {k:v for k,v in base.items() if k != "IAMINA_PHYSICAL_ISSUER_PKCS8"},
}
for name, config in cases.items():
    env = {k:os.environ[k] for k in ("PATH","SYSTEMROOT","WINDIR") if k in os.environ}
    env.update(config)
    result = subprocess.run([sys.executable, "-I", "-B", "-c", program, str(payload)],
                            cwd=payload, env=env, text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, (name, result.stderr)
    assert result.stdout.strip().startswith("ISOLATED " if name == "valid" else "REFUSED"), (name,result.stdout)
    print("PHYSICAL_PACKAGE_CASE_PASS", name, result.stdout.strip())
print("PHYSICAL_PACKAGE_PASS", len(cases), manifest["source_sha"], manifest["archive_sha256"])
