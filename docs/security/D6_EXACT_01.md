# D6-EXACT-01 — exact fictional report

Base 76cb85cda73125184bb574f364ba9fa9fc03c5ef; D5 DEV QA PASS (66 cumulative cases). Goal: real PDF from
D5 persisted explicit evidence, not a patient export. Reuse D4/D6 typed
report, CSV/JSON formatter, HTML and Chromium print path. Prior integer
model cannot carry fractional canonical values. Add a distinct validated
v1 observation factory; leave historical integer fixture construction and
formatting unchanged. Reject mixed/unknown provenance, wrong identity,
invalid token, unsupported policy; no invented legacy evidence. The
CI-only test obtains observations from actual synthetic Drift readback
via D5DevCapture and D5ReadingSet, no product-route linkage. Original
token, explicit unit, canonical decimal, UTC and provenance/policy on
each reading. No UUID in document. Max 12 rows retained.

Evidence: 3/12 readings, FR/AR/EN HTML and actual PDF, CSV/JSON parity
against independent Fraction oracle; 7.83 mmol/L = 141.0620697 mg/dL,
100, 90.98, boundaries and other decimal examples. Verify row text,
LTR numeric fields, RTL, local fonts, no external HTTP, PDF extraction,
page count and nonblank rendered pages; inspect actual PNGs before verdict.
Targeted legacy report and D6 fixture regressions only. Existing XLSX
fixture remains integer-only, not claimed exact. No patient admission,
download UI, real sharing, CAL12 approval, product wiring, migration,
merge or Vercel. Exact HEAD CI and visual review pending.
