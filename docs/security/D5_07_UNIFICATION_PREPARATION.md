# D5-07 — Approved numerical reference, isolated preparation

Owner decision, 11 December 2026: adopt 18.01559 mg/dL per mmol/L as
the numerical reference for future unification. This is an engineering
preparation decision, not clinical release approval. Source: existing
D5-01 independent fixture (NIST glucose molar mass 180.1559 g/mol).
Baseline: f1360d56ecd348de1f96e5f5a69f45731c530c30.

## Contract

- Reuse the staged Flutter evidence, display and storage envelope contracts.
  Backend candidate uses the same factor and the same exact rational
  half-up display policy. No active import or route is added.
- New explicit manual measurements: preserve original positive finite
  value, source unit (mg/dL or mmol/L), source provenance, record identity
  and conversion version. Derive canonical mg/dL once; round only for
  presentation. The display preference is not source-unit evidence.
- Existing stored values, IDs, timestamps and source tags are immutable
  during preparation. No backfill, inferred unit, rescale, reclassification
  or migration of historical rows. Missing evidence remains unknown; a
  documented canonical mg/dL value is not proof of original source unit.
  Do not use the candidate store as patient admission.
- Existing threshold constants, eligibility logic, safety authority,
  input bounds, SQL-first KPIs, sync idempotency and access guards remain
  unchanged. No new treatment rule or AI authority.
- A constant threshold does **not** imply identical classification:
  conversion can move a newly entered quantity across a boundary. Existing
  30/600 storage bounds and 54/70 entry-safety boundaries require explicit
  before/after qualification, including rounding before validation.
- Legacy Django g/L and aliases are not removed; outside this initial
  manual source contract. Qualify import formats independently; no
  implicit reinterpretation, no OCR/CGM activation.

## Inventory and integration sequence

| Surface | Existing behavior | Required next change |
|---|---|---|
| Flutter add/edit, dial | 18.0, temporary canonical cache | bind explicit source once; preserve source through D4 snapshot/UUID, unchanged edit; do not infer from rounded display |
| Flutter dashboard, trend, journal, reports, formatter | 18.0/18.018 | one presentation contract; governed canonical rows only; preserve unknown/empty states |
| Django log contract | 18.016, round to 1 decimal after bounds check | versioned write contract preserving source and unrounded canonical; validate against unchanged bounds, prove sync/readback parity |
| Django unit_guard | 18.018 and early rounding | review all callers and safety boundary effects before switching |
| CSV LibreLink, spreadsheet, Pulper, Flutter OCR shield | 18.0/18.018 | explicit format-specific source evidence; no automatic mass replace; defer unrelated import/AI activation |
| Drift / PostgreSQL / export | existing canonical field, candidate metadata store isolated | additive versioned evidence with owner and UUID transaction, migration and rollback proof; no historic rewrite |

## Evidence and limits

The backend counterpart is a pure candidate, independent of Django imports
and storage. Reuse the 14 independent numeric and 19 independent display
fixtures. Adversarial tests cover malformed inputs, unsupported units,
immutability, known rounding divergence and boundary-crossing examples.
No additional clinical classification is implemented. The test workflow
attests exactly the preparation-only delta from the accepted baseline.
The candidate numerical token parser is not the Dart storage envelope codec;
cross-language wire serialization and exact original-unit persistence still
need the integrated proof. No claims of live API/UI parity, clinical
certification, or migration safety are made.

Next: select the minimal versioned new-write contract across D4/Drift/Django,
including a documented historic read path and rollback, qualify on synthetic
data with the approved human review for clinical-boundary behavior. Preserve
the current cumulative preview until the candidate is integrated and proven.
