# Shared Workbook Builder — Capability Inventory (WF-0.1 … WF-5)

**Date:** 2026-10-27 (updated 2026-10-28: a second, third and fourth round of real defects in
`mis_wf4_reporting`'s own output — `docs/migration/phase-6-wf4-offline.md` §9/§9.5/§10 — found,
fixed, re-verified, the last one using a REAL Excel recalculation for the first time
(`tools/verify/wf4_excel_recalc_audit.py`, pywin32 COM automation). The publication gate also
tracks a `content_audit_passed` flag (V0019), separate from and later-arriving than `status`.
**Updated 2026-10-29: WF-5 (Plant-Level MIS Engine) added** — a NEW phase, `mis_wf5_reporting`
(parse + build routes), image cut over `mis-v5` → `mis-v6`. See §5 below.)
**Scope:** the one Docker service, `medreich-mis-workbook-builder` (image
`medreich-workbook-builder:mis-v6`), that every MIS phase built so far calls. This document
inventories what that service can do today, phase by phase, so a future session can tell at a
glance what is live-validated, what is offline-only, and what depends on what.

**Project-isolation note:** this service also hosts the UNCHANGED Inventory phases
(`phase1_ymmage2`, `phase2_inventory_holding`) via the shared, unmodified `shared_app.create_app()`
— per CLAUDE.md's mandatory isolation rule, this document does not inspect or describe their
internals; they are listed only because `GET /v1/phases` reports them on the same process. No MIS
route can reach an Inventory phase or vice versa (`mis_app.py`'s `before_request` hooks intercept
MIS paths before the shared dispatcher ever sees them).

---

## 1. Shared-service architecture

```
                         medreich-mis-workbook-builder  (one Flask process, port 8443 -> host 18444)
                         image: medreich-workbook-builder:mis-v6
  ┌──────────────────────────────────────────────────────────────────────────────────────────────────────┐
  │  shared_app.create_app()                     <- UNCHANGED, Inventory's own app factory                │
  │    phase1_ymmage2, phase2_inventory_holding   <- Inventory-owned; out of MIS's scope                   │
  │                                                                                                        │
  │  mis_app.py  (before_request hooks, answered BEFORE the shared dispatcher sees the path)               │
  │    ┌─────────────────┐ ┌─────────────────┐ ┌───────────────────┐ ┌───────────────────────────────┐   │
  │    │ _mis_routes()    │ │ _wf1_routes()    │ │ _wf4_routes()      │ │ _wf5_routes()                  │ │
  │    │ mis_wf0_raw_tb    │ │ mis_wf1_inputs    │ │ mis_wf4_reporting   │ │ mis_wf5_reporting              │ │
  │    │ (WF-0.1 / WF-0.2) │ │ (WF-1, reused by │ │ (WF-4's own output │ │ (WF-5's own output workbook;   │ │
  │    │ intake/build/     │ │  WF-2, WF-3 too) │ │  workbook phase)    │ │  parse route keeps xlsx        │ │
  │    │ validate          │ │ validate only    │ │ build only          │ │  parsing out of n8n)  parse +  │ │
  │    │                  │ │                  │ │                    │ │  build                         │ │
  │    └─────────────────┘ └─────────────────┘ └───────────────────┘ └───────────────────────────────┘   │
  └──────────────────────────────────────────────────────────────────────────────────────────────────────┘
                 ▲                         ▲                              ▲                     ▲
                 │ X-API-Key               │ X-API-Key                    │ X-API-Key            │ X-API-Key
       ┌─────────┴─────────┐     ┌─────────┴───────────────┐    ┌─────────┴─────────┐   ┌─────────┴─────────┐
       │  n8n: MIS-WF-0.1   │     │  n8n: MIS-WF-1           │    │  n8n: MIS-WF-4     │   │  n8n: MIS-WF-5     │
       │        MIS-WF-0.2  │     │        MIS-WF-2 (reuses) │    │  (its own, new,    │   │  (its own, new,    │
       │                    │     │        MIS-WF-3 (reuses) │    │   mis_wf4_reporting)│   │   mis_wf5_reporting)│
       └────────────────────┘     └──────────────────────────┘    └─────────────────────┘   └─────────────────────┘
                                                │
                                                ▼
                                   SQL Server (MedreichMIS_Dev)
                               every business number computed here;
                             the builder only RENDERS what SQL decided
```

**The one architectural rule this diagram exists to show:** every phase from WF-0 through WF-4
follows the same division of labour — SQL Server computes and reconciles, n8n orchestrates and
reshapes (never business logic in a Code node), and the builder only renders what it is given,
either as a validation report or as a workbook. No phase's builder code makes a business decision.

---

## 2. Phase-by-phase inventory

### 2.1 `mis_wf0_raw_tb` (WF-0.1 Input Intake / WF-0.2 RAW TB Build)

| Field | Value |
|---|---|
| Module | `services/mis_workbook_builder/mis_wf0_raw_tb.py` |
| Routes | `GET /v1/phases/mis_wf0_raw_tb` (contract) · `POST /v1/phases/mis_wf0_raw_tb/intake/<kind>` (`kind` = `fbl3n`\|`ke5z`\|`raw-tb`; body = one input `.xlsx`'s bytes; query `file_name`, `batch_size`) · `POST /v1/phases/mis_wf0_raw_tb/build` (body = `mis.usp_wf02_output_payload`'s JSON, unchanged, optional header `X-Expected` for self+SQL expectation validation in one call) · `POST /v1/phases/mis_wf0_raw_tb/validate` (body = built `.xlsx` bytes, header `X-Expected` required) |
| Purpose | SAP export intake (FBL3N/KE5Z/RAW TB) → staging rows for `mis.usp_stage_rows_batch`; and the WF-0.2 output workbook (`WF0 Aggregated Source`, `WF0 Working` with live `B`/`K`/`M`/`N:AB`/`AC` formulas using `config/project-config.json`'s `regenerate_formulas` templates verbatim, `WF0 Validation`, `WF0 Run`) |
| Input schema | intake: raw `.xlsx` bytes of exactly one worksheet, one of three recognized header shapes. build: `{run, unit_order, aggregated_source[], raw_tb[], findings[]}` |
| Output schema | intake: JSON staging-row array. build: `.xlsx` bytes + `X-Workbook-Sha256`/`X-Output-File-Name` headers |
| SQL-vs-API split | 100% of aggregation/reconciliation/gating is `mis.usp_wf02_*`; the builder only renders and re-verifies (never recomputes) |
| Auth | `X-API-Key` against `API_KEY_FILE`, same convention as every other route |
| Image | `medreich-workbook-builder:mis-v5` (unchanged through every MIS cutover since WF-0 shipped — WF-0's own code has never needed a rebuild) |
| Status | **Live-validated.** WF-0.1/WF-0.2 V2 business logic and outputs are explicitly protected — CLAUDE.md §9: "Do not modify WF-0.1 / WF-0.2 V2 business logic or their validated outputs." |
| Dependencies | none upstream; every later phase (WF-1…WF-4) depends on WF-0's RAW TB shape convention (header row 5, data row 6, unit columns from N) |
| Limitations/risks | formula templates (`B`/`K`/`M`/`N:AB`/`AC`) are pinned to `config/project-config.json`; a client-side layout change to the real input would require re-verifying these templates, not just re-running |

### 2.2 `mis_wf1_inputs` (WF-1 Inputs; reused stateless by WF-2 and WF-3)

| Field | Value |
|---|---|
| Module | `services/mis_workbook_builder/mis_wf1_inputs.py` |
| Routes | `GET /v1/phases/mis_wf1_inputs` (contract) · `POST /v1/phases/mis_wf1_inputs/validate` (body = `.xlsx` bytes; query `strict` default `1`, `raw_tb_sheet`, `budget_sheet`, `run_id`, `file_name`) |
| Purpose | Structural validation + extraction of RAW TB + Budget cells from the real input workbook — the 15-check structural gate every one of WF-1/2/3/4 depends on |
| Input schema | raw `.xlsx` bytes of the full customer workbook (both `RAW TB` and `Budget 26-27` tabs) |
| Output schema | `{validation_ok, checks[], raw_rows[], budget_rows[], ...}` |
| SQL-vs-API split | this phase is the ONE place genuine structural parsing happens in Python (header/shape checks) — deliberately, since this is BEFORE any SQL staging can occur; all DOWNSTREAM business classification/reconciliation is SQL |
| Auth | `X-API-Key` |
| Image | `medreich-workbook-builder:mis-v5` (cut over from `mis-v4` → `mis-v5` as part of adding `mis_wf4_workbook.py`; `mis_wf1_inputs.py` itself was unchanged by that cutover) |
| Status | **Live-validated** three times independently: WF-1's own live run (`MED-MIS-20261026-144941-a076e4`), WF-2's live run (reusing this same `/validate` call), WF-3's live run (same) |
| Dependencies | none upstream (reads the real input directly) |
| Limitations/risks | stateless — writes nothing to SQL itself; every caller (WF-1/2/3/4) is responsible for staging the returned rows into its OWN `stg.wf{N}_cell` table |

### 2.3 `mis_wf4_reporting` (WF-4's own, NEW output workbook phase)

| Field | Value |
|---|---|
| Module | `services/mis_workbook_builder/mis_wf4_workbook.py` |
| Routes | `GET /v1/phases/mis_wf4_reporting` (contract) · `POST /v1/phases/mis_wf4_reporting/build` (body = the JSON assembled by `mis.usp_wf4_prepare_workbook_payload`, reshaped by the n8n node's `reshape_iife`; response = `.xlsx` bytes + `X-Workbook-Sha256`/`X-Workbook-Bytes`/`X-Output-File-Name` headers) |
| Purpose | Generates the WF-4 output workbook — `RAW TB`/`Budget 26-27` (embedded source tabs, values only), `Current Month PL` (every TBL/SGNA/Manufacturing/R&D/unit/TOTAL/diff cell a live `SUMIFS` formula keyed on GL), `PL INR` (58-line hierarchy: DETAIL `SUMIFS` formulas, SUBTOTAL/KPI cell-reference formulas, 9 disclosed yellow-highlighted POC constants, budget cell-references per the crosswalk), `Mapping Pivot` (a genuine, refreshable native Excel PivotTable, authored directly as OOXML) |
| Input schema | `{raw_rows[], budget_rows[], facts[], unit_order[], pl_inr_line_defs[], pl_inr_results[], crosswalk_by_key{}, poc_hardcodes{}}` — see `_REQUIRED_KEYS` in `mis_wf4_workbook.py` |
| Output schema | `.xlsx` bytes, 5 sheets, verified by `openpyxl` round-trip (zip integrity, formula text + cached value fidelity, pivot `recordCount` matching the fact count) |
| SQL-vs-API split | SQL (`usp_wf4_build_pl_inr`, `usp_wf4_check_pivot`, `usp_wf4_reconcile`) computes every number; this phase ONLY renders them as formulas/pivots — "never re-derives a number" (its own `describe()` text) |
| Auth | `X-API-Key` |
| Image | `medreich-workbook-builder:mis-v5` — cut over from `mis-v4` (built from the unchanged `Dockerfile.mis` base, now also copying `mis_wf4_workbook.py`), then rebuilt in place FIVE times more during this phase: to fix the CoCd/pivot-cache defect (§3), to remove temporary debug logging, to fix the RAW TB BS-line omission and the missing lakh conversion (§3.1), and to fix the missing sheet qualifier on every SUMIFS (§3.2). Every rebuild kept the same tag; the original `mis-v4` rollback container remains the preserved fallback artifact. |
| Status | **Live-validated**, with FOUR real defects found across three verification rounds, all fixed and re-verified (see §3, §3.1, §3.2). Current live run: `MED-MIS-20261028-130829-886bd7`, `MIS_WF4_REPORT_3ace20320bf2.xlsx` — `MIS_WF4_REPORT_8f56f40ac2aa.xlsx` and `MIS_WF4_REPORT_727c8c343e87.xlsx`, both named in this doc's prior revisions, are now KNOWN defective (§3.1, §3.2) and superseded. |
| Dependencies | reuses `mis_wf1_inputs`'s `/validate` for intake; otherwise independent — its own `calc.wf4_*` tables, no FK to WF-1/2/3 |
| Limitations/risks | the FIRST builder phase in this project to write a genuinely new file FORMAT rather than validate an existing one or assemble values-only tabs — and the first to be caught publishing an internally malformed or incomplete/wrongly-scaled artifact TWICE despite passing every hash/SQL/API check each time (§3, §3.1). Any future phase adding new workbook-authoring code (WF-5/WF-6) should budget for its OWN dedicated `openpyxl`/content-level test module from day one that INDEPENDENTLY RECOMPUTES expected values from the raw input, not retrofitted after a live defect. |

---

## 3. The one real defect found in this inventory's scope, and what it changes going forward

`mis_wf4_workbook.py`'s `inject_mapping_pivot` treated the `CoCd` pivot-cache field as numeric
(only `Short Text`/`Main grouping`/`Grouping` were anticipated as string fields), and formatted its
computed min/max with Python's `!r` (repr), producing literal embedded quote characters
(`minValue="'1000'"`) — invalid XML that `openpyxl`'s strict reader rejected, though xlsxwriter's
write path and Excel's own lenient reader both tolerated it. This reached a published,
hash-verified, SQL-confirmed "successful" live deliverable before a final, independent
`openpyxl`-based content inspection caught it. Full account, fix, and re-verification:
`docs/migration/phase-6-wf4-offline.md` §5.

**The standing lesson for this inventory:** "live-validated" in the table above means the SQL state,
the File Service publication, and the file's own hash all independently agree — but for any phase
that authors a NEW binary format (not merely validates one), that is necessary, not sufficient.
`tests/test_mis_wf4_workbook.py` (added only after this defect was found) is now the template any
future workbook-authoring phase should start with, not retrofit.

### 3.1 A SECOND round of real defects (2026-10-28), reported by the owner against the published file

The owner opened the exact file §2.3 above had declared the final, clean deliverable
(`MIS_WF4_REPORT_8f56f40ac2aa.xlsx`) and reported the embedded `RAW TB` sheet looked empty and
`Current Month PL` looked all-zero. Both were real:

1. **`usp_wf4_prepare_workbook_payload`'s `raw_rows` query filtered to `gl_class = 'PL'`** —
   correct for `facts` (Current Month PL is genuinely PL-only, matching Google's own
   `build_reporting_facts`), but wrong for the embedded RAW TB tab, whose job is to be a faithful
   COPY of the real 386-line (BS+PL) source. The 213 BS lines were silently dropped, and the 173
   PL lines that remained sat at their ORIGINAL source row numbers (219–391) — 213 genuinely blank
   rows below the header, exactly matching the "headers but no data" report.
2. **Every Current Month PL amount formula was missing a division by the LAKH_DIVISOR (100000).**
   Google's own `wf4_logic.py` states its global convention in its first lines — "Amounts are INR
   lakhs" — which applies to Current Month PL too, but the formulas summed RAW TB's un-lakhed
   rupee columns directly. The CACHED value was correctly lakh-scaled (computed by SQL); the LIVE
   FORMULA, had Excel recalculated it, would have been 100,000× too large — a magnitude mismatch
   that reads, at a glance against surrounding figures, as "zero" or broken.

Both are fixed (`sql/repeatable/R__15_mis_wf4_procs.sql`'s `raw_rows` query now includes all 386
lines unfiltered; `mis_wf4_workbook.py`'s `_write_current_month_pl` now divides every amount
formula by the new `LAKH_DIVISOR` constant) and independently re-verified on the actual republished
file (`MIS_WF4_REPORT_727c8c343e87.xlsx`, run `MED-MIS-20261027-190526-adbc65`) — not merely on an
isolated test build. Full account: `docs/migration/phase-6-wf4-offline.md` §9.

**A compounding lesson, not just a repeat of the first one:** the §3 defect was caught by checking
that a formula EXISTS and has the right SHAPE. These two were NOT caught by that same class of
check — a formula can exist, look structurally right, and still be wrong by six orders of
magnitude, or simply point at the wrong (missing) data. The fix that actually closes this gap is
independent recomputation: deriving the expected value from the raw input in plain Python and
comparing it to the workbook's own cached value, never trusting the workbook to grade itself. The
three new tests added to `tests/test_mis_wf4_workbook.py` do exactly this (one of them checks
2,595 individual values this way). A first attempted fix for defect 1 (re-sequencing `row_no` from
1 instead of using the source's own, already-contiguous 6…391 numbering) was itself wrong — it
collided with the header row — and was caught by the SAME discipline (a full-sheet scan) before it
ever reached a live run.

### 3.2 A THIRD defect (2026-10-28), found only by opening the §3.1-fixed file in real Excel: every SUMIFS missing its sheet qualifier

The owner opened `MIS_WF4_REPORT_727c8c343e87.xlsx` — the file §3.1 had just declared correct — in
real Microsoft Excel and reported every amount column in `Current Month PL`, `PL INR`, and
`Mapping Pivot` showing zero. Root cause: `_range()` built RAW TB range references
(`$D$6:$D$1048576`) with NO sheet-name prefix, so every `SUMIFS` searched the CURRENT sheet
(`Current Month PL` itself, where column D is text, never a GL number) instead of `RAW TB`,
evaluating to 0 the instant Excel recalculated. **This is the single most important class of gap in
this entire inventory to understand:** every verification performed in §3 and §3.1 — `openpyxl`
cached-value reads, independent recomputation from raw input, exact-text substring checks — reads
or computes against the CACHED value `xlsxwriter` is told to embed, which is set directly from SQL
truth and is correct REGARDLESS of whether the formula text could ever reproduce it. None of that
tooling, nor anything else in this project's offline suite, ACTUALLY EVALUATES a formula — Excel
COM is unsupported here (CLAUDE.md), and no Python formula-evaluation library or LibreOffice is
installed. The owner's own Excel was the only thing in this entire chain capable of catching it.

**Fix:** `_range()` now returns a sheet-qualified range (`'RAW TB'!$D$6:$D$1048576`); a dead,
unused sibling helper (`_sumifs()`) that already had the correct logic was deleted rather than left
beside the bug as a landmine. **New test**
(`test_current_month_pl_formulas_are_sheet_qualified`) independently reconstructs the EXACT
expected formula string from first principles and asserts exact equality — the first test in this
module to check what the formula's range references actually point at, not merely whether a cached
number agrees with one. Re-verified on the republished file: **3,067 `SUMIFS` formulas audited,
0 missing the sheet qualifier.** Full account: `docs/migration/phase-6-wf4-offline.md` §9.5.

---

## 4. Image version history

| Tag | Introduced | Reason |
|---|---|---|
| `shared-v1` | pre-MIS | Inventory's own base image; never modified by any MIS work |
| `mis-v3` | WF-0 | adds `mis_wf0_raw_tb.py` + `mis_app.py` on top of `shared-v1` |
| `mis-v4` | WF-1 (2026-10-26) | adds `mis_wf1_inputs.py` (INT-03 resolution) |
| `mis-v5` | WF-4 (2026-10-27/28) | adds `mis_wf4_workbook.py`; rebuilt in place FIVE times within that phase (CoCd/pivot fix, debug-log cleanup, the RAW TB/lakh-division fix, and the sheet-qualifier fix) |
| **`mis-v6`** | WF-5 (2026-10-29, this phase) | adds `mis_wf5_workbook.py` (both its `/parse` and `/build` routes); rebuilt in place ONCE within this phase (added the `/parse` capability after the first build-only cut) — every rebuild keeps the `mis-v6` tag, since each is a forward-fix to the same cutover, not a new version boundary |

Preserved rollback containers (stopped, renamed, never deleted): `medreich-mis-workbook-builder-v3-rollback` (image `mis-v3`), `medreich-mis-workbook-builder-v4-rollback` (image `mis-v4`), `medreich-mis-workbook-builder-v5-rollback` (image `mis-v5`, preserved this phase before the `mis-v6` cutover). No `mis-v6`-specific rollback snapshot exists for the in-place rebuild within this phase — the `mis-v5` rollback remains one step back if `mis-v6` as a whole needed reverting.

---

## 5. WF-5 (Plant-Level MIS Engine) — capability added 2026-10-29

**Phase:** `mis_wf5_reporting`. **Routes:**
- `POST /v1/phases/mis_wf5_reporting/parse` — body = the upstream WF-4 output workbook's raw
  `.xlsx` bytes → JSON `{sha256, cells:[{r,c,v}]}` of its `Current Month PL` tab (READ ONLY). A
  NEW shared capability, added specifically for WF-5: keeps xlsx parsing inside the builder
  service rather than an n8n Code node, the same architecture doctrine every earlier phase
  already follows (n8n orchestrates, the builder handles file I/O, SQL computes).
- `POST /v1/phases/mis_wf5_reporting/build` — body = a JSON payload (`cmpl_rows`, `unit_order`,
  `plant_cols`, `cfg`, `os_rows`, `pl_rows`, `review_header`, `review_rows`,
  `config_disclosure`) → `.xlsx` bytes (+ `X-Workbook-Sha256` / `-Bytes` / `-Output-File-Name`).
  Six tabs: an embedded, read-only values copy of the upstream `Current Month PL`; the two
  client-facing reports `Plant-wise Operating Statement` and `Plant-wise P&L` (every amount cell a
  live `SUMIFS` / cell-reference / `IF`-percentage formula); the genuine native 3-level pivot
  `Plant wise income and exp pivot` (Main grouping > Grouping > GL rows, one "Sum of
  `<profit-centre>`" value field per unit — generalizes `mis_wf4_workbook.inject_mapping_pivot`'s
  proven 2-level technique to a 3rd row-grouping level); and the control tabs `WF-5 Config` /
  `WF-5 Review` (plain disclosure values).

**Test evidence:** `tests/test_mis_wf5_reporting.py` (57, the offline oracle — a direct port of
the executed Google WF-5's own `phase1/wf5_logic.py`), `tests/test_mis_wf5_workbook.py` (18,
content-level: sheet-qualified ranges, the `na_if_any_member_na` subtotal defect found and fixed
during this phase's own formula audit, independent recompute against the real WF-4 output),
`tests/test_mis_wf5_workflow_static.py` (35, the n8n JSON gate). All pass offline; SQL smoke-
tested end to end (`tests/real_dev/Invoke-Wf5SqlSmoke.ps1`); a REAL Excel COM recalculation
(`tools/verify/wf5_excel_recalc_audit.py`) found and this phase fixed ONE real defect (the
`material_consumption` subtotal, whose members are both N/A text cells, was written as a live
`SUM` formula over them — `#VALUE!` on real recalculation — before being fixed to render `N/A`
itself) and then confirmed **0 mismatches across 374 formula cells** on both the standalone build
and the final live-run artifact, with the pivot's materialized grand-total row matching the
independent oracle's per-profit-centre totals exactly. Full account:
`docs/migration/phase-7-wf5-offline.md`.

**A real infrastructure constraint found live, not assumed:** the File Service's `Output` zone was
publish-only — `GET /files/output/<name>` (content, not `/metadata`, which works) returned 404
`NO_SUCH_ROUTE` by design. WF-5 could not read the upstream WF-4 deliverable back from `Output`; it
read it from `Input` instead, after a disclosed, documented filesystem-level hand-off copying the
validated WF-4 output into the Input zone under a distinct name
(`MIS_WF4OUTPUT_<period>.xlsx`) — see `phase-7-wf5-offline.md` §2 for the full evidence trail.

**RESOLVED 2026-10-29 (same day, later session):** the File Service now exposes
`GET /files/output/:name` content read-back — see `docs/migration/file-service-output-read.md` for
the route contract, auth/path-containment controls, and live verification evidence. The capability
inventory below should be read with this in mind: **every phase building a workbook that is
consumed by a LATER phase can now have that later phase read it straight from `Output`** via the
File Service itself, rather than via a filesystem-level hand-off into `Input`. WF-5's own run
(§ above) predates this fix and used the hand-off; it is left in place as valid historical evidence
of how that run actually happened, not retroactively rewritten.

**WF-6 (Master Orchestrator) does not yet add a new builder capability.** It orchestrates
WF-1..WF-5 via real Execute-Workflow calls and SQL adjudication only (`docs/migration/
phase-8-wf6-offline.md`); it makes no Workbook Builder or File Service call of its own in this
phase, since the final merged customer workbook (which WOULD call the builder, and WOULD use the
`GET /files/output/:name` route above to read WF-4's/WF-5's own published outputs instead of a
filesystem hand-off) is not yet built — see that doc's §6-8/§12.
