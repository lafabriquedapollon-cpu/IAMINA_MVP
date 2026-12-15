"""Paired cold guest startup and navigation diagnostic; no live origin or patients."""
import hashlib
import json
import os
from pathlib import Path
from statistics import median
from time import perf_counter

from playwright.sync_api import sync_playwright
from d2_guest_ui_fue import COPY, static_response, text_visible, nav, assert_direction
from d2_guest_browser_probe import PROOF, enable_semantics, shot
from h4_egress_guard import attach_direct_transport_guard
from h4_websocket_guard import attach_websocket_guard

ORIGIN = "https://iamina-review-d2-ci-fixture.vercel.app"
roots = {k: Path(os.environ["D2_" + k.upper() + "_WEB"]).resolve()
         for k in ("before", "after")}
rows = []
groups = []
build_hashes = {k: hashlib.sha256((p/"main.dart.js").read_bytes()).hexdigest()
                for k, p in roots.items()}
PROOF.mkdir(parents=True, exist_ok=True)

def visit(browser, engine, lang, variant, trial):
    locale, home, _, _, profile, add, *rest = COPY[lang]
    languages = rest[-1]
    blocked, errors = [], []
    row = dict(engine=engine, lang=lang, variant=variant, trial=trial,
               build_sha256=build_hashes[variant], browser_version=browser.version,
               source_sha=os.environ["EXPECTED_SHA"], result="FAIL")
    rows.append(row)
    with browser.new_context(locale=locale, viewport={"width":390,"height":844},
                             device_scale_factor=1, has_touch=True,
                             service_workers="block") as ctx:
        ctx.route("**/*", lambda r: static_response(r, roots[variant], ORIGIN, blocked))
        attach_websocket_guard(ctx, blocked)
        attach_direct_transport_guard(ctx, blocked)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        try:
            t = perf_counter()
            page.goto(ORIGIN, wait_until="domcontentloaded", timeout=60000)
            enable_semantics(page)
            text_visible(page, add)
            row["cta_ms"] = round((perf_counter()-t)*1000, 2)
            row["capture"] = shot(page, f"perf-{engine}-{lang}-{variant}-{trial}")
            row["render_witness_ms"] = round((perf_counter()-t)*1000, 2)
            assert_direction(page, lang, 390)
            t = perf_counter()
            nav(page, profile, True)
            profile_tap = perf_counter()
            text_visible(page, languages)
            profile_ready = perf_counter()
            nav(page, home, True)
            home_tap = perf_counter()
            text_visible(page, add)
            home_ready = perf_counter()
            row["roundtrip_ms"] = round((home_ready-t)*1000, 2)
            # Segment diagnostics only. The same interaction sequence and
            # original round-trip gate apply to BEFORE and AFTER.
            row["profile_action_ms"] = round((profile_tap-t)*1000, 2)
            row["profile_ready_ms"] = round((profile_ready-profile_tap)*1000, 2)
            row["home_action_ms"] = round((home_tap-profile_ready)*1000, 2)
            row["home_ready_ms"] = round((home_ready-home_tap)*1000, 2)
            assert not errors and not blocked
            row["result"] = "PASS"
        except Exception as err:
            # Keep failures as failures; do not retry or discard samples.
            row["failure_type"] = type(err).__name__
            row["failure"] = str(err)[:400]
        finally:
            row["errors"], row["blocked"] = errors, blocked
            (PROOF/"visual-perf.json").write_text(json.dumps(rows, indent=2))
            print("UX_PERF_TRIAL", engine, lang, variant, trial, row["result"],
                  row.get("cta_ms"), row.get("roundtrip_ms"),
                  row.get("failure_type", ""), flush=True)

# Use a fresh browser process AND context for each cold sample, equally
# for BEFORE and AFTER. Launch time is outside the measured interval.
# The former reused WebKit process closed during the baseline trial.
with sync_playwright() as pw:
    for engine in ("chromium", "webkit"):
        for lang in ("fr", "ar"):
            for trial in range(3):
                order = ("before","after") if trial % 2 == 0 else ("after","before")
                for variant in order:
                    count = len(rows)
                    try:
                        with getattr(pw, engine).launch(headless=True) as browser:
                            visit(browser, engine, lang, variant, trial)
                    except Exception as err:
                        # Include launch/context/close failures in the matrix.
                        if len(rows) == count:
                            rows.append(dict(engine=engine, lang=lang, variant=variant,
                                trial=trial, source_sha=os.environ["EXPECTED_SHA"],
                                build_sha256=build_hashes[variant], result="FAIL"))
                        rows[-1].update(result="FAIL", failure_type=type(err).__name__,
                                        failure=str(err)[:400])
                        print("UX_PERF_LIFECYCLE_FAIL", engine, lang, variant, trial,
                              type(err).__name__, flush=True)
                    finally:
                        (PROOF/"visual-perf.json").write_text(json.dumps(rows, indent=2))
            selected = [r for r in rows if r["engine"]==engine and r["lang"]==lang]
            result = dict(engine=engine, lang=lang, metrics={},
                          completed=sum(r["result"]=="PASS" for r in selected),
                          expected=6)
            for metric, factor, tolerance in (("cta_ms",1.15,150),
                    ("render_witness_ms",1.15,150),("roundtrip_ms",1.20,100)):
                before_values = [r[metric] for r in selected
                    if r["variant"]=="before" and r["result"]=="PASS"]
                after_values = [r[metric] for r in selected
                    if r["variant"]=="after" and r["result"]=="PASS"]
                complete = len(before_values)==len(after_values)==3
                before = median(before_values) if before_values else None
                after = median(after_values) if after_values else None
                result["metrics"][metric] = dict(before=before,after=after,
                    before_count=len(before_values),after_count=len(after_values),
                    pass_budget=complete and after <= factor*before+tolerance)
            groups.append(result)
            (PROOF/"visual-perf-summary.json").write_text(json.dumps(groups,indent=2))
            print("UX_PERF_GROUP", json.dumps(result), flush=True)
assert len(rows)==24 and all(r["result"]=="PASS" for r in rows), "Incomplete cold visits"
assert len(groups)==4 and all(m["pass_budget"] for g in groups for m in g["metrics"].values()), "Paired performance budget exceeded"
print("UX_GUEST_PAIRED_PERF_PASS 24 cold visits, 4 groups", flush=True)
