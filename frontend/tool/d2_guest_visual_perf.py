"""Paired cold guest startup and navigation diagnostic; no live origin or patients."""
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
PROOF.mkdir(parents=True, exist_ok=True)

def visit(browser, engine, lang, variant, trial):
    locale, home, _, _, profile, add, *rest = COPY[lang]
    languages = rest[-1]
    blocked, errors = [], []
    row = dict(engine=engine, lang=lang, variant=variant, trial=trial,
               result="FAIL")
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
            text_visible(page, languages)
            nav(page, home, True)
            text_visible(page, add)
            row["roundtrip_ms"] = round((perf_counter()-t)*1000, 2)
            assert not errors and not blocked
            row["result"] = "PASS"
        finally:
            row["errors"], row["blocked"] = errors, blocked
            (PROOF/"visual-perf.json").write_text(json.dumps(rows, indent=2))

with sync_playwright() as pw:
    for engine in ("chromium", "webkit"):
        with getattr(pw, engine).launch(headless=True) as browser:
            for lang in ("fr", "ar"):
                for trial in range(3):
                    order = ("before","after") if trial % 2 == 0 else ("after","before")
                    for variant in order:
                        visit(browser, engine, lang, variant, trial)
                selected = [r for r in rows if r["engine"]==engine and r["lang"]==lang]
                result = dict(engine=engine, lang=lang, metrics={})
                for metric, factor, tolerance in (("cta_ms",1.15,150),
                        ("render_witness_ms",1.15,150),("roundtrip_ms",1.20,100)):
                    before = median(r[metric] for r in selected if r["variant"]=="before")
                    after = median(r[metric] for r in selected if r["variant"]=="after")
                    result["metrics"][metric] = dict(before=before,after=after,
                        pass_budget=after <= factor*before+tolerance)
                groups.append(result)
(PROOF/"visual-perf-summary.json").write_text(json.dumps(groups,indent=2))
assert len(rows)==24 and all(r["result"]=="PASS" for r in rows)
assert len(groups)==4 and all(m["pass_budget"] for g in groups for m in g["metrics"].values()), "Paired performance budget exceeded"
print("UX_GUEST_PAIRED_PERF_PASS 24 cold visits, 4 groups", flush=True)
