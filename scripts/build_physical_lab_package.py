"""Build an allowlisted, deterministic physical-lab source package from Git.

No deployment, network access, environment secrets, product settings or data.
Run from repository root: python scripts/build_physical_lab_package.py --sha SHA --out DIR
"""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_STORED

COPIED = (
    "amina/physical_lab_settings.py",
    "core/d1_physical_lab_web.py",
    "core/d1_physical_lab_candidate.py",
    "core/d1_prf_authority_candidate.py",
    "core/d1_prf_https_qualification_candidate.py",
    "core/d1_prf_transport_candidate.py",
) + tuple("core/physical_lab_static/" + name for name in (
    "index.html", "physical.css", "physical.mjs", "physical_transport.mjs",
    "d1_prf_guard_bridge_candidate.mjs", "d1_prf_counter_candidate.mjs",
    "d1_prf_possession_candidate.mjs", "d1_prf_vault_candidate.mjs",
    "d1_prf_lifecycle_candidate.mjs", "d1_admission_store.mjs",
    "d1_prf_provision_authority_candidate.mjs",
))
# Versions observed in the successful CI163 Linux/Python 3.12 run.
# Separate installation/pip check in CI qualifies this reduced dependency set.
REQUIREMENTS = """Django==6.1.3
asgiref==3.13.0
sqlparse==0.6.1
psycopg2-binary==2.9.13
dj-database-url==3.1.2
cryptography==50.0.2
cffi==2.1.1
pycparser==3.12
typing-extensions==4.16.0
tzdata==2026.6
certifi==2026.11.20
"""
ENTRYPOINT = """import os
from django.core.wsgi import get_wsgi_application

# This package has no product settings or fallback, even with no markers.
os.environ["DJANGO_SETTINGS_MODULE"] = "amina.physical_lab_settings"
app = get_wsgi_application()
"""
VERCEL = {
    "$schema": "https://openapi.vercel.sh/vercel.json",
    "git": {"deploymentEnabled": False},
    "regions": ["cdg1"],
    "functions": {"api/index.py": {"maxDuration": 60,
                                  "includeFiles": "core/physical_lab_static/**"}},
    # Native Django routing preserves PATH_INFO; a catch-all rewrite to
    # /api/index.py changes it and causes every laboratory route to return 404.
}
GENERATED = {
    "api/__init__.py": b"",
    "amina/__init__.py": b"",
    "core/__init__.py": b"",
    "api/index.py": ENTRYPOINT.encode(),
    "requirements.txt": REQUIREMENTS.encode(),
    "vercel.json": (json.dumps(VERCEL, sort_keys=True, indent=2) + "\n").encode(),
}


def git(*args):
    return subprocess.check_output(["git", *args])


def digest(data):
    return hashlib.sha256(data).hexdigest()


# Deliberately compile-time pins, not request/environment-selectable targets.
# The historical package stays unchanged; the cutover package has its own
# Vercel project, deployment namespace, DB host, name, role and flags.
CUTOVER_REPLACEMENTS = {
    "amina/physical_lab_settings.py": (
        ("prj_hnlWE6QdXtWvYVfwe2JVAqIKPUiP", "prj_O8FVBS6rzplqazW2y7QI8CtJbd5m"),
        ("iamina-d1-6-safari-django-preview-20261113-", "iamina-cutover-lab-20261201-"),
        ("synthetic-preview-v1", "cutover-preview-v1"),
        ('"synthetic-v1"', '"cutover-synthetic-v1"'),
        ("ep-misty-mode-bg8cgp32.c-9.eu-central-1.aws.neon.tech", "ep-shy-base-bhh5d9fu.c-10.eu-central-1.aws.neon.tech"),
        ("iamina_physical_lab", "iamina_cutover_lab"),
        ("d1_physical_runtime", "cutover_lab_runtime"),
    ),
    "core/d1_physical_lab_candidate.py": (
        ("ep-misty-mode-bg8cgp32.c-9.eu-central-1.aws.neon.tech", "ep-shy-base-bhh5d9fu.c-10.eu-central-1.aws.neon.tech"),
        ("iamina_physical_lab", "iamina_cutover_lab"),
        ("d1_physical_runtime", "cutover_lab_runtime"),
    ),
}


def target_bytes(name, data, target):
    if target == "physical" or name not in CUTOVER_REPLACEMENTS:
        return data
    for old, new in CUTOVER_REPLACEMENTS[name]:
        old, new = old.encode(), new.encode()
        if data.count(old) != 1:
            raise ValueError("cutover source pin drift: " + name)
        data = data.replace(old, new)
    return data


def build(sha, out, target="physical"):
    package_target = target
    if package_target not in ("physical", "cutover"):
        raise ValueError("unknown package target")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("full source SHA required")
    if git("rev-parse", "HEAD").decode().strip() != sha:
        raise ValueError("checked-out HEAD mismatch")
    # Reject any edited builder/checkout, including untracked files.
    if git("status", "--porcelain", "--untracked-files=all").strip():
        raise ValueError("clean source checkout required")
    out = Path(out).resolve()
    repo = Path(git("rev-parse", "--show-toplevel").decode().strip()).resolve()
    if out == repo or repo in out.parents or out.exists():
        raise ValueError("new output directory outside checkout required")
    payload = out / "payload"
    payload.mkdir(parents=True)
    records = {}
    for name in COPIED:
        source = "backend/" + name
        line = git("ls-tree", sha, "--", source).decode().strip()
        meta, actual = line.split("\t")
        mode, kind, blob = meta.split()
        if mode != "100644" or kind != "blob" or actual != source:
            raise ValueError("refused nonregular source")
        data = git("cat-file", "blob", blob)
        original = data
        data = target_bytes(name, data, package_target)
        records[name] = {"source": source, "git_blob": blob, "sha256": digest(data)}
        if data != original:
            records[name]["source_sha256"] = digest(original)
            records[name]["transformation"] = "cutover-pins-v1"
        destination = payload / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    for name, data in GENERATED.items():
        records[name] = {"source": "generated by scripts/build_physical_lab_package.py",
                         "sha256": digest(data)}
        destination = payload / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    archive = out / "physical-lab.zip"
    with ZipFile(archive, "w", compression=ZIP_STORED) as z:
        for name in sorted(records):
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, (payload / name).read_bytes())
    manifest = {"source_sha": sha, "archive_sha256": digest(archive.read_bytes()),
                "file_count": len(records), "files": records}
    if package_target == "cutover":
        manifest["target"] = "cutover"
    transformed = {name for name, record in records.items() if "transformation" in record}
    expected = set(CUTOVER_REPLACEMENTS) if package_target == "cutover" else set()
    if transformed != expected:
        raise ValueError("package transformation set mismatch")
    (out / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    print("PHYSICAL_PACKAGE_BUILT", sha, len(records), manifest["archive_sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sha", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--target", choices=("physical", "cutover"), default="physical")
    args = parser.parse_args()
    build(args.sha, args.out, args.target)
