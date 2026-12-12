#!/usr/bin/env python3
"""W01: no-deployment static guard for IAMINA's two-project web topology.

Only asserts checked-in configuration. It neither contacts services nor proves
that project Root Directory, auth, API connectivity or Neon are configured.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check_web_topology(root: Path = ROOT) -> list[str]:
    problems: list[str] = []
    def read_config(rel: str) -> dict:
        try:
            return json.loads((root / rel).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError) as exc:
            problems.append(f"{rel}: missing/invalid JSON ({type(exc).__name__})")
            return {}

    front = read_config("frontend/vercel.json")
    back = read_config("backend/vercel.json")
    monorepo = read_config("vercel.json")
    for name, config in [
        ("frontend/vercel.json", front),
        ("backend/vercel.json", back),
        ("vercel.json", monorepo),
    ]:
        if config.get("git", {}).get("deploymentEnabled") is not False:
            problems.append(f"{name}: automatic Git deployment must be disabled")

    if front.get("buildCommand") != "bash vercel_build.sh":
        problems.append("frontend: Flutter web build command is unexpected")
    if front.get("outputDirectory") != "build/web":
        problems.append("frontend: static SPA outputDirectory must be build/web")
    if front.get("functions"):
        problems.append("frontend: static SPA manifest must not define function overrides")
    rewrites = front.get("rewrites", [])
    expected_api = {"source": "/api/v1/:path*", "destination": "/api/index.js?forward=:path*"}
    if (len(rewrites) != 2 or rewrites[0] != expected_api
            or rewrites[1] != {"source": "/(.*)", "destination": "/index.html"}):
        problems.append("frontend: Preview same-origin API relay must precede SPA fallback")
    if "api/index.py" not in back.get("functions", {}):
        problems.append("backend: expected Django WSGI api/index.py function absent")
    if back.get("outputDirectory") == "build/web":
        problems.append("backend: must not publish Flutter SPA as its output")
    if back.get("regions") != ["cdg1"]:
        problems.append("backend: cdg1 region baseline unexpectedly changed; review residency/latency before altering")
    if "cd frontend && bash vercel_build.sh" != monorepo.get("buildCommand"):
        problems.append("monorepo: root fallback build contract drift")
    try:
        entry = (root / "backend/api/index.py").read_text(encoding="utf-8")
        if "from amina.wsgi import application" not in entry or "app = application" not in entry:
            problems.append("backend: Django WSGI entrypoint contract drift")
        proxy = (root / "frontend/api/index.js").read_text(encoding="utf-8")
        for must in ("VERCEL_ENV !== 'preview'", "VERCEL_PROJECT_ID !== EXPECTED_PROJECT",
                     "x-vercel-oidc-token", "x-vercel-trusted-oidc-idp-token",
                     "IAMINA_REVIEW_PREVIEW_API_BASE_URL", "redirect: 'manual'"):
            if must not in proxy:
                problems.append("frontend: synthetic OIDC API bridge security contract missing " + must)
        build = (root / "frontend/vercel_build.sh").read_text(encoding="utf-8")
        if 'VERCEL_PROJECT_ID' not in build or 'API_BASE_URL' not in build:
            problems.append("frontend: project gate or API origin define missing")
        # Hosted DEV must never route to the historical W01 admission bridge.
        # Keep the independent relay checks above for the archived topology.
        hosted_start = 'if [ -n "${VERCEL_PROJECT_ID:-}" ] || [ -n "${VERCEL_ENV:-}" ] || [ -n "${VERCEL:-}" ]; then'
        hosted_end = '\n# Defensive normalization:'
        if build.count(hosted_start) != 1 or build.count(hosted_end) != 1:
            problems.append("frontend: protected DEV hosted build gate missing")
        else:
            hosted = build.split(hosted_start, 1)[1].split(hosted_end, 1)[0]
            required = (
                'if [ "${VERCEL_PROJECT_ID:-}" != "$IAMINA_REVIEW_VERCEL_PROJECT_ID" ]; then',
                'case "${VERCEL_ENV:-}" in',
                'preview|production) ;;',
                '--dart-define=API_BASE_URL=https://iamina-dev-unrouted.invalid',
                '--dart-define=IAMINA_D1_CUTOVER_CANDIDATE=true',
                '--dart-define=IAMINA_D1_SYNTHETIC_ENTRY=false',
                '--dart-define=IAMINA_D2_GUEST_CANDIDATE=true',
                '--dart-define=ENABLE_FIREBASE_MIGRATION=false',
                '--dart-define=IAMINA_REMOTE_ACCOUNT_ENROLLMENT=false',
                '--dart-define=IAMINA_REMOTE_ACCOUNT_SIGN_IN=false',
                '--dart-define=IAMINA_REMOTE_ACCOUNT_LOGIN_ENABLED=false',
                '--dart-define=IAMINA_W01_SESSION_PROBE=false',
            )
            for must in required:
                if hosted.count(must) != 1:
                    problems.append("frontend: protected DEV hosted build contract missing " + must)
            # Reject duplicate or overriding defines, dynamic origins and
            # accidental fallthrough to the historical local/demo build.
            defines = [line.strip().removesuffix("\\").strip()
                       for line in hosted.splitlines()
                       if "--dart-define=" in line]
            if defines != list(required[3:]):
                problems.append("frontend: protected DEV build defines drift")
            if hosted.count("exit 64") != 2 or not hosted.rstrip().endswith("exit 0\nfi"):
                problems.append("frontend: protected DEV project/environment refusal or exit drift")
        if "DATABASE_URL" in build or "NEON_DATABASE_URL" in build:
            problems.append("frontend: SQL credentials must never appear in web build")
    except FileNotFoundError as exc:
        problems.append(f"required source missing: {exc.filename}")
    return problems


if __name__ == "__main__":
    errors = check_web_topology()
    if errors:
        for issue in errors:
            print(f"FAIL W01: {issue}")
        raise SystemExit(1)
    print("PASS W01 static topology guard: three Git deploy switches OFF, SPA/API separation and WSGI baseline.")
    print("LIMIT: this does NOT establish live Web/API/PostgreSQL connectivity, encrypted web storage or patient authorization.")
