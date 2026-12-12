# D10 B1-B.2 — visual and behavior contract
Base R4: 10e40bf82bd82d40af4ba16283083ad411ae7fcf. Status: BEFORE collection; not a visual certification.
Scope: actual MealCapturePanel inside synthetic local-vault harness. Product AddLog/edit navigation and auth are separate B2 FUE. No production account, network call or Save. R4 production component remains untouched during capture.

## BEFORE / AFTER matrix (same harness, dimensions and data)
Chromium and WebKit; FR/EN/AR; 390×844, 768×1024, 1280×900 at light/100%; mobile dark/100%, mobile light/200%, mobile empty history/100%, for all 3 languages. Two baseline states: admitted OFF, locked. 18 cases / 36 screenshots per engine. Capture original component before modification. Any missing case remains NOT_RUN; compare actual screenshots and geometry, not synthetic scores. Reuse same data/theme/container/viewport. Future ON and revoked states require additional AFTER evidence.

## Target behavior (proposed, not a frozen rendered target)
- One compact local-personalization control adjacent to quick access; use existing theme and typography. Mobile width first; no horizontal overflow or fixed-height text; RTL and 200% scaling. Aim for 48px interaction targets.
- OFF initially and after re-admission; no derived frequencies or display before explicit action. Explain declared meal history is used locally to show frequently recorded foods for this unlocked session. No remote analysis or automatic selection; not AI consent. Favorites and direct recent records remain distinct.
- FR/EN/AR labels and state, explicit activation and stop, accessible pending/error/retry. Do not imply a successful durable revoke if persistence fails.
- Hide derived rows on revoke, lock, owner switch, hidden/background/inactive, pending verification, or failure. Before reusing a derived row, revalidate the durable generation and session, then commit user selection only on a still-valid view. Avoid side effects inside derivation. Review ordering of enable/revoke, dropped signals, and UI publication before coding; do not claim instantaneous cross-tab delivery under double failure.
- Habitual foods are descriptive from declared structured history only; exclude favorites and recent displayed rows. No clinical inference, recommendation, diagnosis, predicted values, or portion suggestions.
- Existing photo/external-AI permission is independent. Manual meal capture stays usable when personalization unavailable.
- BEFORE screenshots are component-level evidence, not real route FUE. Freeze a target after inspecting BEFORE; compare identical states and dimensions, with extra ON/revoked/permission/lifecycle cases. Scores require execution + adversarial review and binary gates per QUALITY_SCORING_POLICY.md.
