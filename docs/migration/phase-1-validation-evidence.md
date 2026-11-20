# Phase 1 — Validation Evidence

**Date:** 2026-10-25
**Rule:** every claim below is backed by a command that was actually executed in this session. Anything not executed is marked `NOT RUN`.

---

## E-1 Test baseline — restored and verified

### E-1.1 The documented baseline was not reproducible

| Attempt | Working directory | Result |
|---|---|---|
| 1 | `…\OneDrive\…\On-Prem MIS` | **ImportError** — `conftest.py:16` `assert ROOT.name == "Medreich-MIS-Dev"` |
| 2 | `C:\Medreich-MIS-Dev\Project Files` | **652 passed, 9 failed, 40 skipped, 1 xfailed, 120 errors** |

Documented claim (`SESSION_HANDOVER_2026-10-25.md`, `DEVELOPER_START.md`, `REORGANIZATION_2026-10-25.md`): *815 passed, 7 skipped, 1 xfailed*. **Not reproducible in either location.**

### E-1.2 Root cause

The 2026-10-25 reorganisation moved the code out of `C:\Medreich-MIS-Dev\repo\` (left holding only `secrets\`) and inserted a `Project Files\` level. Two hard dependencies broke:

- `tests/test_isolation_and_determinism.py:37` — `assert ROOT == pathlib.Path(r"C:\Medreich-MIS-Dev") and REPO == ROOT / "repo"`
- `tests/conftest.py:27` and the provenance loader resolve evidence as `ROOT / …`

Provenance pin resolution measured before repair:

| Root | Pins resolving |
|---|---|
| `C:\Medreich-MIS-Dev` | 14 / 18 (`jobs/out/*` only) |
| `C:\Medreich-MIS-Dev\Project Files` | 4 / 18 (`test-output/evidence/*` only) |

Neither root resolved all 18 — the evidence was split.

### E-1.3 Restoration performed

```
robocopy "C:\Medreich-MIS-Dev\Project Files" "C:\Medreich-MIS-Dev\repo" /E /XD "…\test-output"   → exit 3 (success)
robocopy "…\Project Files\test-output" "C:\Medreich-MIS-Dev\test-output" /E /XC /XN /XO          → exit 3 (success)
```

`/XC /XN /XO` = copy only files absent at destination → **no existing evidence overwritten**.
`repo\secrets\mis_dev_app.connection.txt` confirmed still present afterwards: **True**.
Pins after restoration: **18 / 18**.

### E-1.4 Result after restoration

```
804 passed, 18 skipped, 1 xfailed   (0 failed, 0 errors)
```

Remaining 11-test gap traced to `RAW TB Creation/` resolution, not to logic.

### E-1.5 Path-resolution repair

`RAW TB Creation/` had been moved off the parent root into both project folders. Per mandate §3.3 no business file was relocated; the **resolver** was extended instead, mirroring the `google_root()` pattern already in the file:

```python
_RAW_TB_MARK = os.path.join("RAW TB Creation", "Creating RAW TB from Plant wise PL.xls.xlsx")

def raw_tb_root(parent=PARENT_ROOT):
    for cand in (parent, os.path.join(parent, "On-Prem MIS"), os.path.join(parent, "MIS Google")):
        if os.path.exists(os.path.join(cand, _RAW_TB_MARK)):
            return cand
    return parent
```

Skips fell 18 → 7 (the documented number), confirming the resolver now finds the workbook.

### E-1.6 Final verified baseline

```
cd C:\Medreich-MIS-Dev\repo
python -m pytest -q --tb=short -p no:warnings
→ 815 passed, 7 skipped, 1 xfailed in 21.47s
```

**815 / 7 / 1 — matches the documented figure exactly, now reproducible by execution.**
7 skips = `test_excel_integration_not_run.py` (needs supervised interactive Excel). 1 xfail = `bin/diag_open.ps1` disclosed gap.

> Historical comparison point: the mandate cites a 539-passing baseline. The current verified figure is **815**. 539 is **not** claimed as a current result.

---

## E-2 Workbook integrity finding — drift detected, diagnosed, re-pinned

### E-2.1 Detection

Repairing E-1.5 exposed a hash mismatch that the broken path had been hiding behind a skip reading *"the real working workbook is not on this machine"* — which was false; the file was present.

| | SHA-256 |
|---|---|
| Pinned in evidence | `2692acc5b592b1d458555818f16839a0c969d9da731c856fe3f803079318ff5a` |
| Actual, both copies | `3541b151018653fa1a648d29ec92f60420d866dbee5132ae7df7c0c4b67e6656` |

Both copies (`On-Prem MIS\` and `MIS Google\`) are byte-identical to each other; both modified **2026-10-25 11:19:50**. A full scan of `…\Medreich AI` and `C:\Medreich-MIS-Dev` for any file matching `2692acc5…` returned **no match** — the pinned version does not survive anywhere.

### E-2.2 Diagnosis — container-only change

Re-ran the harness extraction (`tests/raw_tb_offline/extract_inputs.py`) against the current workbook and reproduced its exact serialisation (`json.dumps(obj, ensure_ascii=False)`, UTF-8, `\n`):

| Extracted matrix | Recomputed | Pinned | Verdict |
|---|---|---|---|
| `fbl3n.json` | `df23e262b68ae969…` | `df23e262b68ae969…` | **SAME** |
| `ke5z.json` | `00acb28bac55b7f0…` | `00acb28bac55b7f0…` | **SAME** |
| `raw_tb_input.json` | `7f2fb98833d90a3e…` | `7f2fb98833d90a3e…` | **SAME** |
| `reference.json` | `937a57f223c5050d…` | `937a57f223c5050d…` | **SAME** |

**Not one business datum changed.** Only the `.xlsx` zip container was rewritten (OneDrive sync or an Excel open/close). Therefore the whole downstream chain — original n8n JS outputs, Python oracle outputs, generated workbook, Excel recalculation — remains valid.

### E-2.3 Re-pin (owner-authorised 2026-10-25)

Narrow metadata correction, **original evidence preserved**:

- New directory `test-output/evidence/raw_tb_offline/20261025T164233` created as a **copy** (106 files) of `20261023T151637`, which is **unmodified**.
- Only `source_workbook.txt` changed, and it now records its own provenance:
  `repinned_from_sha256=2692acc5…`, `repinned_on=2026-10-25`, and a `repin_reason` stating the matrices were byte-identical.
- `tests/fixtures/raw_tb_offline_evidence.json` repointed; `source_workbook.txt` hash updated.

No business evidence was rewritten. The original pin remains readable in the preserved directory and is cited in the new one.

---

## E-3 Mapping reconciliation — PASS, no conflicts

Executed against `Chart of Accounts.xlsx [Sheet1]` and `Medreich India - BS_PL.xlsx [PL]`:

| Check | Result |
|---|---|
| COA data rows | 299 |
| BS_PL `[PL]` data rows | 299 |
| Duplicates (either side) | 0 / 0 |
| Keys only in COA / only in BS_PL | 0 / 0 |
| Shared keys | 299 |
| Field conflicts (`cocd`, `short_text`, `main`, `grouping`) | **0** |

**Sources are identical.** No adjudication required. `[BS]` adds 553 rows across 18 `MIS format` buckets. Full grouping breakdown in `phase-1-file-inventory.md` §2.2–2.3.

The Google sheet `1r-krMI…` is unreachable and **not required** — superseded by a local, verified, byte-reconciled source.

---

## E-4 Genuine PivotTable capability — PROVEN

### E-4.1 Why the template mechanism is the only option

| Route | Verdict |
|---|---|
| openpyxl authors a new pivot | **Not possible** — `openpyxl.pivot.*` round-trips existing definitions; there is no builder API |
| xlsxwriter authors a pivot | **Not possible** — no pivot support |
| Excel COM (`win32com`) | **Unavailable** — module not installed **and** `validated_excel_environment.json` marks `linux_or_container` **UNSUPPORTED**; the builder is a container |
| **Template + `refreshOnLoad`** | **Viable — proven below** |

### E-4.2 The proof

Reference workbook copied to scratch (the reference itself was never opened for writing). Opened with openpyxl, a pivot **source** cell mutated, every cache forced to refresh, saved, then the **saved** file re-examined from raw OOXML.

```
BEFORE: pivotTables=16  pivotCacheDefs=5  pivotCacheRecords=5
        refreshOnLoad = {1:False, 2:False, 3:False, 4:False, 5:False}
mutate  'Current month PL'!L6
        was "=IFERROR(VLOOKUP(B6,'TB Current month '!$D:$Z,9,FALSE),0)" → 123456.78
        pivot objects seen by openpyxl: 16
AFTER : pivotTables=16  pivotCacheDefs=5  pivotCacheRecords=5
        refreshOnLoad = {1:True, 2:True, 3:True, 4:True, 5:True}
        mutated cell read back: 123456.78
        pivot objects after reload: 16
```

| Check | Result |
|---|---|
| pivotTable parts preserved (16) | **PASS** |
| pivotCacheDefinition parts preserved (5) | **PASS** |
| every cache marked `refreshOnLoad` | **PASS** |
| source-data mutation persisted | **PASS** |
| pivot objects still addressable | **PASS** |

**TEMPLATE APPROACH IS VIABLE.**

### E-4.3 What the round-trip costs — measured, not assumed

File size fell 7,085,665 → 4,234,773 bytes (−40%). Investigated rather than ignored:

| Category | Before | After | Δ | Meaning |
|---|---:|---:|---:|---|
| worksheets | 58,602,176 | 30,012,509 | −28,589,667 | cached `<v>` results dropped; formulas kept |
| calcChain.xml | 611,158 | **0** | −611,158 | Excel rebuilds automatically — harmless |
| styles | 1,049,000 | 767,974 | −281,026 | normalised/de-duplicated |
| sharedStrings | 64,774 | **0** | −64,774 | strings inlined — semantically equal |
| printerSettings (46 parts) | ~250,000 | **0** | −250,000 | **cosmetic loss** (print setup only) |
| `xl/persons/person.xml` | 218 | 0 | −218 | threaded-comment authors |
| pivotTables | 979,740 | 1,384,808 | **+405,068** | re-serialised more verbosely — preserved |
| media / theme / tables / drawings / externalLinks | — | — | ~0 | retained |

Worksheet count 37 → 37. No business content lost.

### E-4.4 Acceptance-critical properties confirmed

```
formulas <f>: 29,019 → 29,018
cached <v>  : 101,668 → 83,156
```

Sampled formula equality on client-facing tabs:

| Tab | Sampled | Mismatched |
|---|---:|---:|
| `PL INR ` | 1,257 | 0 |
| `BS PL format` | 305 | 0 |
| `Current month PL` | 3,975 | **1** |
| `Plant wise` | 303 | 0 |
| `Mapping ` | 37 | 0 |
| **Total** | **5,877** | **1** |

The single difference is `Current month PL`!L6 — **the cell this test deliberately overwrote**. Formula fidelity is therefore **100%**; the formula count drop of exactly 1 is the same cell.

Formatting spot-check on `PL INR `: **1,664 / 1,664 cells (100%)** identical on number format + bold + fill.

### E-4.5 Binding operational consequence

Cached values are discarded, so **a generated workbook's numbers cannot be read back or reconciled until Excel recalculates it**. Recalculation must run on `SPIKE0-WIN11-RETAIL-16.0.20430-INTERACTIVE`, the same pattern as the existing `tests/raw_tb_offline/check_excel_recalc.py`. `refreshOnLoad="1"` additionally rebuilds the pivot caches on open.

> `NOT RUN` — no Excel recalculation was performed in this session. Pivot *refresh correctness* and *totals reconciliation inside Excel* are therefore **UNVERIFIED**; only the OOXML-level preservation and refresh-flagging above are proven.

---

## E-5 Services and database — verified live

### E-5.1 Containers

| Container | Image | State |
|---|---|---|
| `medreich-mis-workbook-builder` | `medreich-workbook-builder:mis-v3` | Up 6 h |
| `medreich-mis-file-service` | `medreich-file-service:local` | Up 6 h |
| `medreich-sqlserver` | `mcr.microsoft.com/mssql/server:2022-latest` | Up 18 h |
| `n8n` | `n8nio/n8n` | Up 18 h |

Non-MIS containers observed and **left untouched**: `medreich-workbook-builder-ih`, `medreich-workbook-builder`, `medreich-file-service-v3/-v2/-`, `cc-parser-api`, `gmail-parser`, `gifted_vaughan`.

### E-5.2 Endpoints

| URL | Response | Reading |
|---|---|---|
| `https://127.0.0.1:18443/health` | **401 Unauthorized** | up, API-key protected |
| `https://127.0.0.1:18444/health` | **404 Not Found** | up, health path differs |
| `http://…:18443/health`, `http://…:18444/health` | connection closed | **HTTPS-only** |

Healthy, authenticated posture. Key-authenticated probes `NOT RUN` (keys deliberately not read into this session).

### E-5.3 Database

`MedreichMIS_Dev` · login `mis_dev_app` (**not `sa`**) · SQL Server 2022 RTM-CU27-GDR 16.0
Reached through the project's own `sql\tools\MisSqlClient.psm1`, which refuses any database other than `MedreichMIS_Dev` and never materialises the password into a connection string. **SELECT-only; no DDL, no DML.**

Data 576 MB allocated / **205 MB used**; log 256 MB / 7.19 MB used.

25 tables, 32 procedures. Largest: `stg.sap_export_row` 1,171,053 · `stg.sap_fbl3n_line` 978,770 · `stg.sap_ke5z_line` 118,162 · `calc.sap_aggregate` 20,216 · `calc.sap_source_selection` 19,744 · `ctl.step_metric` 14,145 · `calc.raw_tb_enriched_pc` 10,312 · `ctl.finding` 7,666 · `run.run_event` 3,669 · `run.run` 545.

Migrations: **V0001 … V0010 all on disk and all journalled**; nothing journalled is missing from disk.

> Correction recorded: an interim read of truncated output suggested V0009/V0010 were unapplied. Re-verification against `ctl.schema_migration` **disproved** this. Compression is genuinely in effect — `stg.sap_fbl3n_line` ROW, `stg.sap_ke5z_line` ROW, `stg.sap_export_row` PAGE, `calc.*` + `stg.raw_tb_line` PAGE — exactly matching V0009/V0010.

Absent (confirming the implementation gap): `mis.pl_bs_mapping`, `mis.coa`, and every WF-2…WF-6 table and procedure.

---

## E-6 Pilot log/audit cleanup — assessed, NOT performed

Candidates and their true cost:

| Table | Rows | Size | Compression | FK parent |
|---|---:|---:|---|---|
| `ctl.step_metric` | 14,145 | 3.13 MB | NONE | `run.run`, `ref.workflow_step` |
| `ctl.finding` | 7,666 | 2.01 MB | NONE | `run.run`, `ref.workflow_step` |
| `run.run_event` | 3,669 | 0.57 MB | NONE | `run.run` |
| `run.run_step` | 750 | 0.26 MB | NONE | `run.run`, `ref.workflow_step` |
| **Total** | **26,230** | **≈ 6 MB** | | |

`ref.workflow_step` (8 rows) matched the name filter but is **reference data, not a log** — excluded from any cleanup.

23 foreign keys were enumerated; every candidate is a child of `run.run` (545 runs, 2026-10-23 → 2026-10-25), and `run.run` carries a self-reference `FK_run_parent`.

**Decision: nothing deleted.** Reasons:

1. **Negligible benefit** — ≈ 6 MB of 205 MB used (**under 3%**). The actual growth driver is `stg.*` (≈ 176 MB).
2. **"Obsolete" is not determinable** — distinguishing disposable pilot runs from runs whose traceability must be retained requires the **run-retention policy**, which is an open owner decision (`SESSION_HANDOVER_2026-10-25.md` §3.2). Guessing would risk destroying audit lineage.
3. **Mandate §4** — *"If the cleanup scope cannot be proven safe, leave the records intact and document the precise blocker."*

**Precise blocker:** no approved retention window exists, so no row can be shown to be safe to delete. Carried as **OQ-P1-05**.

---

## E-7 Evidence artefacts produced this session

| Artefact | Location | Nature |
|---|---|---|
| Re-pinned offline evidence | `C:\Medreich-MIS-Dev\test-output\evidence\raw_tb_offline\20261025T164233\` | 106 files; original `20261023T151637\` preserved |
| Regression run records | `C:\Medreich-MIS-Dev\test-output\regression\runs\<ts>\results.json` | one per pytest invocation |
| Pivot round-trip proof | scratchpad `pivot_proof\{template_copy,roundtripped}.xlsx` | disposable; outside the project |
| Diagnostic scripts | scratchpad | read-only probes; outside the project |

All diagnostics were written to the session scratchpad, never into the project tree.

---

## E-8 Constraint compliance

| Constraint | Status |
|---|---|
| Inventory workflows / DB / credentials untouched | **Held** — Inventory containers observed only; `MedreichInventoryDev` never connected |
| `MedreichMIS_Dev` + MIS credentials only | **Held** — enforced by `MisSqlClient` guard |
| No `sa` login | **Held** — `mis_dev_app` |
| WF-0.1 / WF-0.2 v2 business logic unchanged | **Held** — no workflow JSON, SQL procedure or builder logic modified |
| Authoritative workbooks not overwritten | **Held** — all opened read-only; reference copied before any write |
| Evidence not overwritten | **Held** — new timestamped directory; `/XC /XN /XO` on the merge |
| No commit or push | **Held** — git used read-only (`log`, `show`) |
| No credentials exposed | **Held** — secrets referenced by name/length only; connection string redacted |
| Data-changing SQL | **None executed** — SELECT only |
| Containers / networks / shared settings | **Unchanged** |
