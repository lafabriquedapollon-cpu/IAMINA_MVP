# D5-14 — cumulative synthetic Web FUE matrix

Scope: D5 numeric unification, D4 binding, descriptive consumers; no real admission,
real patient data, sync, clinical authority, external egress or Vercel. Previous
candidate 2657912a176c557a077f9870f1f62ab539072598: CI 48845028272 SUCCESS,
18 passed / 1 skipped; cumulative CI 48839135129 SUCCESS. Exact backend proofs
reused only for unchanged files. The debug-only port must not be made available
in release to enable testing.

Use existing D4 browser pattern (WASM in-memory, read-only JS observations,
actual pointer/touch and keyboard, external network blocked), with the real
AddLogScreen, JournalScreen, EditLogScreen, ReportsScreen, and trend/KPI widgets.
Fixture routing is not the product shell. The older country FUE concerns a
different scope; do not count it as numerical FUE.

Every applicable case on FR/AR RTL × 390x844 / 768x1024 / 1280x900; Chromium
first, WebKit qualification and same-state BEFORE/reference/AFTER comparison
remain required. Record exact HEAD, engine, viewport, direction, observations,
artifact screenshot hashes, PASS/FAIL/NOT_RUN. No FUE_PASS until all applicable
cases are observed. Initial runner exercises C01/C02/C03/C04 only.

| ID | Journey / oracle | Initial disposition |
|---|---|---|
| C01 | Empty -> real manual capture 7,83 mmol/L, toggle 141 mg/dL then 7.8 mmol/L; original 7.83, one UUID, receipt, no pending sync | runner prepared |
| C02 | Receipt -> journal real rendered 141; range 7/30/all and detail selection | runner partial (receipt/journal), ranges NOT_RUN |
| C03 | Edit original 8.2 mmol/L, replace UUID atomically, journal updates; unchanged edit/no-op, invalid input, rollback/stale | runner partial (replacement), other cases QA only |
| C04 | Cancel deletion preserves UUID, confirm removes row; no resurrection or sync | runner partial, replay QA only |
| C05 | Dashboard latest/KPI/average in both units, real graph points/median/extrema, 24h/7/14/30d, temporal gaps and selection; no personal target | NOT_RUN Web; existing widget/geometry QA |
| C06 | Reports recent/average, mixed and unknown provenance unavailable, no invented precision | NOT_RUN Web |
| C07 | Invalid/low/boundary entry and error/recovery, exact source retained | NOT_RUN Web; numerical QA |
| C08 | Real keyboard focus and touch/pointer, scroll, RTL, overflow, same-state visual comparison | partial interactions; visual/accessibility audit NOT_RUN |
| C09 | Missing evidence and owner isolation, stale snapshot, correction and deletion replay; no pending sync | synthetic VM/PG proofs reused; Web NOT_RUN |
| C10 | Legacy-only unaffected and mixed provenance no graph/aggregate | QA reused, Web NOT_RUN |
| C11 | CSV/JSON byte-level synthetic export and refusal of mixed; UI/PDF/real sharing | bytes QA reused, UI/PDF not delivered; D6 real export gate |
| C12 | Refresh/offline/re-entry | memory fixture reset only; persistent storage/admission/real sync D12 HOLD; do not infer persistence |

The initial runner is only the first real-browser slice. It starts from empty
memory on each fresh context, has no product authentication and does not
pretend to exercise persistent storage or the production dashboard route.
Real user route integration and remaining cases must be qualified before
D5 closure. No release certification or score from this matrix.

## Bootstrap incident — 11 December 2026

Runs 48851508658 and 48851586839 failed identically before d5Mount.
Debug compilation and artifact upload passed; all six browser cases had
RangeError: Incorrect locale information provided, no functional checks.
Artifact 16559232589 SHA256 fd0c89e1d134a1057ac442694cec07c31c9f88b2440a1cc459e73949b081e43c.
Change strategy: explicitly configure fr-FR/ar-MA browser locales, capture
navigator/Intl preflight and original Intl exception stack without coercing
arguments or swallowing errors; gate remaining viewports on both mobile
bootstrap checks. This is a candidate remediation, not an established root
cause or a PASS. Product source, debug gate and network policy unchanged.

## Bootstrap recovery and next observed failures — run 48854826952

All 6 contexts booted with valid explicit locales and no Intl exceptions.
Capture and journal 6/6; correction and delete 3/6; complete cases 2/6.
Arabic contexts attempted the Noto Sans Arabic engine fallback URL; browser
guard aborted every attempt. Three correction readbacks disagreed with the
expected 8.2 mmol/L, without logging the actual value. Artifact 16559299786,
zip SHA256 3f3908741481e8c34a8ef9d061d4f563fd736757cb627007bf3eb97fec2445cc.
Reuse existing prepare_d1_runtime_fonts.py with pinned local source/destination
font digests and h4-font-requirements.txt; only generated fixture bootstrap
is patched. No external font fetch or network allowlist change. Observe empty
and exact 8.2 Flutter text controller before saving; log exact readback without
weakening the oracle. Correction cause is still unconfirmed until next run.

## Touch-input incident — run 48856585015

Bootstrap/capture/journal 6/6, local engine fonts 2/2, no blocked requests
or page/Intl errors. Both desktop FR/AR cases passed, including exact 8.2
mmol/L correction and deletion. Four touch contexts failed waiting for
an empty Flutter controller after Ctrl+A/Backspace, before mutation.
Artifact 16562471068. Change interaction strategy: stable route layout,
read-only EditableText focus and selection observation, real touch focus,
Playwright fill on the focused browser input (IME-style replacement),
assert empty then exact 8.2 in the actual Flutter controller, unchanged
UUID/readback/delete oracles. Preserve desktop keyboard path. This tests
emulated touch plus browser input, not a physical mobile OS keyboard.
No product code or network guard change. Next run required to verify.

## Desktop input incident — run 48859581402

Five of six complete cases passed; all four touch contexts passed with the
new focused browser-input method. FR desktop alone failed before saving:
Flutter controller and active browser input both held 7.8, selection [3,3],
after Ctrl+A/Backspace. AR desktop passed. Zero blocked network requests,
page or Intl errors in all six. Artifact 16562663793.
Reuse the same proven focused-input replacement method on every viewport;
retain actual touch/pointer interaction and exact controller/readback/UUID
and deletion assertions. Desktop keyboard shortcuts are not claimed as
qualified. Product source unchanged. Next run must verify the change.

## Initial browser slice recovered — CI 48863236390

At d223d101d188345bb5bda0215dd627d60d470ca5, real Chromium initial slice
6/6 PASS (FR/AR 390/768/1280), local fallback 2/2, zero blocked requests,
page/Intl errors; capture, journal, exact correction, cancellation/deletion.
Artifact 16564975695, ZIP SHA256 fc1d0960f357e06a779a7f0816e9dd8dd68b085786797c9979e0b91469a642c7.
Preserve this proof, do not repeat correction/delete in the consumer slice.

## C05/C06 consumer slice (candidate)

Reuse the same fixture and real AddLogScreen twice, receipt navigation and
actual pointer/touch controls. Independent exact oracle: 7.83 mmol/L equals
141.0620697 mg/dL; 100 mg/dL; mean/median 120.53103485, displayed 121 mg/dL
or 6.7 mmol/L. Observe real trend/KPI text, four range selections, exact
plot input and disabled numeric target, selection corresponding to one of
two actual rows, and report average/latest in default mg/dL. Check zero
pending sync and unchanged DB through read-only consumers. Capture hashes.
The dashboard is fixture composition, not full product shell; actual painter
geometry already qualified by RecordingCanvas QA, not inferred from inputs.
No report mmol/L, range switches in report, WebKit, mixed, access/visual
comparison, real persistence or full FUE certificate yet. No product edits.

## Chromium consumers — CI 48864842481

At 503c2628d586af098971780c00f1a9ae843b8d3c, 6/6 consumer slice PASS,
D5_14_CONSUMERS_WEB_SLICE_PASS. Artifact 16564823171, ZIP SHA256
2c08be1b4c80f5554013ecb8fe06a45c746df91401b34b9e942df0fb33fa89bf.
Preserve both green Chromium slices. No product edits or full FUE claim.

## Targeted remaining Web slices (candidate)

Run the initial and consumer journeys on real Playwright WebKit (6 cases
per slice; new engine, not a repeat of Chromium proof). Consumer report
uses explicit synthetic mmol/L profile in the DB, expected average 6.7 and
latest 5.6; actual 7/21/90 period controls and selected state. This is a
fixture profile, not a user settings journey. Chromium mixed slice starts
from one fixed synthetic historical row (103.25 mg/dL, already synced),
checks legacy graph/KPI, adds a real versioned 7.83 mmol/L reading via
AddLogScreen, verifies graph absent and KPI/report average unavailable,
latest exact display preserved, original row unchanged, pending sync zero.
Read-only observations and network guard unchanged. No patient data,
external font requests, product route/admission, or persistent DB.
All three slices report independently even if a prior slice fails.
WebKit is engine evidence, not physical iOS Safari certification.

## Fixture compile correction — CI 48867538846

The scope check passed; Dart analysis stopped before Web build/browser execution
because generated PatientProfilesCompanion.insert requires Value<int> for
userId. Confirmed the generated signature; wrap synthetic ID 900001 in
const Value(900001). No product, test assertions or guard changes. Prior
Chromium 6/6 + 6/6 evidence remains valid. New CI must verify all three slices.

## Partial WebKit result — CI 48869897785

At 04e2cfef8c98302f7264d6cc159fbb45f5ae0a6f, WebKit consumers 6/6 and
Chromium mixed 6/6 PASS, preserve both. WebKit initial 2/6 PASS (both
390px mobile cases), all six boot/capture/journal PASS. FR desktop readback
7.83 after requested 8.2; the old asynchronous wait and subsequent
separate read do not identify which UUID was observed. This is unresolved
until exact committed snapshot and identity are verified. Three other
cases failed during navigation to deletion/dialog, including disappearing
control between wait and read. No external requests or page/Intl errors.
Artifact 16568121115, ZIP SHA256 ffad8a3009a8ebefc45856c6fb0efd6feb0eb5bc689534ff6c8b1c7db112b090.

Targeted candidate: observe current settled route/row and dialog before
interactions; take rectangle from the successful predicate; read one
transactional snapshot after real editor exits (no retry of writes, no
poll for desired value); explicitly assert new UUID and exact 8.2, unchanged
full snapshot on cancellation, empty snapshot after confirmed deletion.
Record last route and DB state on failure. Re-run only WebKit initial;
no changes to product, network guard or business assertions. Prior red
readback remains a possible defect until proved otherwise.

## WebKit initial recovered — CI 48878589478

At 1fa3e81dd80e78ab0a4a1feeb70e5914158cd790, 6/6 PASS with committed
atomic readback, new UUID, cancellation and deletion. Artifact 16570932000,
ZIP SHA256 64e12ddcc23e5e2b4bf3dbdfdf730ecd4af6b8a6adb2f8baec397865046c1afb.
Five functional slices now total 30/30 PASS across product-unchanged heads.
The four downloaded ZIP digests match CI. All 192 passing-slice frame
hashes and dimensions match the reports. Twelve WebKit 01-before frames
are entirely white (6 initial, 6 consumers); 180 are nonuniform. Visual
spot-check shows some WebKit journal/report captures during transitions.
These are evidence defects; do not treat as clean visual certification.
The original baseline/target comparison, full accessibility and product
shell remain unproved. No retained score or FUE_PASS.

## Targeted gaps (candidate)

Preserve the 30 passing journeys. Test only new coverage on Chromium and
WebKit, FR/AR three viewports: fixed synthetic versioned rows at 12/40 days;
29/601 mg/dL disabled, 30/54 trigger exact L2/L1 confirmation and cancel
without persistence; 600 enabled, recovery to 100 real save; journal 7/30/all
filters with distinct exact IDs and return, unchanged edit retains UUID and
full DB state. Capture settled empty entry, low dialogs and range states;
reject blank or wrong-size PNG. No patient data, no product edits. This is
not a mockup/target comparison or complete accessibility audit. Additional
applicable cases and visual review remain gating; no certification claim.

## Boundary/journal coverage — CI 48880631243

At b19d81881f2403f5a7575541c5cbd7b3d8928449, Chromium gaps 6/6 and
WebKit gaps 6/6 PASS. 42/42 functional journeys cumulatively on unchanged
product files. Artifact 16571712849, ZIP SHA256
920908e286902b47607a47ca20a13189953c6ad676682b27f90084149cdccdf5.
Downloaded inspection: 84 frame records but 72 unique files; the range-7
state was captured twice to the same name per case. Five older WebKit
records disagree with final file hash; all 72 final unique files match the
last recorded digest, dimensions and nonuniformity. Do not count overwritten
records as distinct valid visual proof. Zero blocked/page/Intl errors.
Mobile visual spot-check: stable low dialogs and journal range states;
WebKit empty capture logo initially blank (other UI visible), not full
visual acceptance. No product changes. Preserve functional proof.

## Keyboard and visual evidence (candidate)

Unique ordinal screenshot filenames and final digest/uniqueness verification
prevent overwrite. Exercise actual Tab focus traversal, keyboard text entry
and Enter save, then real receipt/journal/edit navigation and edit field
keyboard focus, on both engines FR/AR three viewports. Capture nonblank
settled screens and observe DOM semantics; no programmatic focus or mutation.
This is targeted keyboard evidence, not a full screen-reader/contrast audit,
not a same-state historical BEFORE/reference/AFTER comparison. Do not claim
FUE_PASS or score until missing gates are addressed. Existing functional
proofs retained; no product edits.

## Keyboard proof — CI 48882219067

At a3579f0139fa6246bfa9174ecfcf27beffe610ab, Chromium and WebKit keyboard
6/6 each: actual Tab, text entry, Enter save, edit focus; no blocked/page/Intl
errors. 54/54 accumulated scenarios. Artifact 16572429263, ZIP SHA256
5a5321e1e3d92087b85e46b59757eafb32927fddf056e6732915e2c539abb05f.
Downloaded all 72 frame records; digest, size and nonuniformity match.
This does not prove full assistive-technology access: the final editor
DOM sample has only three button roles, no explicit aria-label attributes.
Visual comparison of the two engines in identical states shows an
intermittently absent WebKit logo in empty entry and some late paint of
editor content. Do not equate PNG nonuniformity with full render fidelity.

## Perfection pass: targeted DEV editor remediation (candidate)

BEFORE: artifact 16572429263, 05-correction-focus, FR/AR at 390/768/1280
both engines. Actual issue: unbounded field at tablet/desktop, action
caption uses past-tense success copy before save, no glucose field label,
cramped actions. Reference: docs/ux/UX_VISUAL_CONSTITUTION.md section 3
(bounded readable desktop, explicit primary action and hierarchy), existing
localized edit subtitle and save action. Target: scrollable bounded 480px
column, labeled glucose input with explicit unchanged source unit, 48px
minimum save/delete controls, localized action copy, correct no-op message.
Change only _versionedEditor; no mutation, unit, consent, sync, routing,
clinical authority or product admission change. Reuse the successful
keyboard route to prepare a synthetic row and capture same-state AFTER,
check geometry/copy, exact new UUID 105 mg/dL, cancel unchanged snapshot,
confirm deletion; rerun affected editor only, both engines 6/6 each.
Do not claim score or complete historical target comparison yet.

## Consolidated remaining gate

C01–C08/C10 have scoped functional evidence; C03/C04/C09 stale/replay/rollback
and isolation have targeted prior VM/PG proofs, C11 synthetic export bytes
only. C12 full persistent product entry/return and admission are not proved.
Original D5 real source/storage/API/UI/export end-to-end on one admitted
product path remains incomplete; D6 export UI and D12 admission/sync remain
separate decisions, not waived by green synthetic fixtures. No Vercel/merge.
Full FUE and certification remain NO_GO pending the applicable exact gates;
no claim of a patient-facing deployment or clinical validation.

## Editor control geometry — CI 48884456647

At 75e3e81d, both engines built and reached the editor in all 12 contexts;
keyboard capture/save and edit focus passed, width and label assertions passed.
Both action controls measured 40px instead of the required 48px. The
minimumSize style alone inherited compact visual density, which can reduce
layout height. Explicitly use standard visual density and padded tap targets
for these two DEV editor controls only. Keep minimumSize 48px, allowing
larger text to expand naturally. Do not lower the geometry assertion.
No numeric, storage, routing, or other theme change. Correction/deletion
assertions after the height check were NOT_RUN; next CI must exercise them.
Artifact 16574062694, SHA256 692f65f740169b4081073fff74be060ebae10c13b136ed506b415851689d44f7.
