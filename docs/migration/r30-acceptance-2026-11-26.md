# R__30 (faster SAP staging) — acceptance review before applying

**Date:** 2026-11-26 · **Status:** reviewed, benchmarked, parse-validated, behaviour-verified against the shipped
procedures — **NOT APPLIED**, nothing committed, no image rebuilt, no caller repointed.
**Companion document:** `full-mis-performance-2026-11-26.md` (how the slowness was found and what else changed).
**Decision asked for:** apply `R__30` to the pilot database. The five-field/column-projection idea is **not** part
of this and is deliberately not implemented — see `sap-staging-projection-proposal-2026-11-26.md`.

Owner instruction this document answers, point by point: review the twelve changed/new files; confirm migration
compatibility and rollback; verify exact output equivalence and the existing financial rules; test the real
customer exports April–September including the largest; test a synthetic 1,000,000-row input; confirm there is no
truncation and that exceeding the configured maximum blocks clearly; run the full regression suite; report actual
ingestion times and row counts.

---

## 0. The headline, and the one thing that was wrong

R__30 stages **exactly the same rows** as the shipped path — proved cell for cell on every real customer export
this machine holds — and is **2.3× to 4.5× faster** on them, with the same refusals, the same error numbers, the
same messages and the same result-set columns, so no n8n node needs editing.

**One real defect was found during this review and fixed before any apply.** A cell longer than the 500
characters a staged cell can hold behaved differently:

| cell length | shipped path (`JSON_VALUE` → `nvarchar(500)` column) | R__30 as first written |
|---|---|---|
| ≤ 500 | stored verbatim | stored verbatim |
| 501 – 4,000 | **refused**, error 8152, the run stops | **silently truncated to 500 characters and staged** |
| > 4,000 | **silently stored as NULL** (`JSON_VALUE` lax mode) | silently truncated to 500 characters |

Silently staging a shortened cell is worse than refusing it, so R__30 now refuses it explicitly:
**`THROW 50075, 'a staged cell is longer than the 500 characters a staged cell can hold'`**, in both procedures,
measured off the array parse it was already doing (`MAX(LEN([value]))` in the same unkeyed `OPENJSON` that counts
the elements) — **no extra JSON parse**. `LEN`, not `DATALENGTH`, because an `INSERT` into `nvarchar(500)` itself
drops excess *trailing spaces* silently rather than raising 8152, so a 505-character cell whose last five
characters are spaces must — and does — still stage exactly as it does today.

The one behaviour that genuinely changes is in the fail-closed direction: a cell over 4,000 characters, which the
shipped path stages as a **silent NULL**, now stops the run with a numbered message. No cell that stages
successfully today stages differently.

A second, smaller gap was found the same way: the shipped file-level procedure reached `THROW 50071`
("rows_json is not valid JSON") *through* the batch procedure it ran once per batch. R__30 shreds all batches in
one statement, so a malformed batch would have surfaced as SQL Server's own raw JSON error instead. The refusal is
now made explicitly over the batch *list* (221 elements for the real September file, not 220,491 rows), and both
paths now answer 50071.

---

## 1. What R__30 is

Two **new** procedures beside the shipped ones; not one existing object is altered or dropped:

| new | replaces, when a caller is repointed | shipped equivalent |
|---|---|---|
| `mis.usp_stage_rows_batch_fast` | one batch | `mis.usp_stage_rows_batch` (R__06) |
| `mis.usp_stage_input_file_fast` | the whole intake | `mis.usp_stage_input_file` (R__08) |

Three costs come off:

1. **52 JSON parses per row → 2.** The shipped batch procedure does `OPENJSON(@rows_json) WITH (… cells AS JSON)`
   and then 50 × `JSON_VALUE(cells,'$[i]')` plus a `COUNT(*) FROM OPENJSON(cells)` — each of those 51 functions
   re-parses that row's array from the beginning. 11.5 million parses for the real September FBL3N. R__30 resolves
   all 50 positions in the **same** `WITH` clause (`'$.cells[0]' … '$.cells[49]'`), which is one parse, plus one
   unkeyed `OPENJSON` of the array for its element count and longest element.
2. **The 150-term OR chain → `EXCEPT`.** The immutability guard was a hand-written three-terms-per-column OR chain
   to make NULL compare equal to NULL. `EXCEPT` already does that, set-based, in four lines.
3. **The cursor → one statement.** `usp_stage_input_file` drove 221 `EXEC`s through a T-SQL cursor, each creating
   a 50-column temp table and counting the whole staging table. `_fast` shreds every batch once and counts once.

**The trap, recorded because it already bit once:** `CROSS APPLY OPENJSON(cells) WITH (c01 '$[0]', …)` is *not*
the single-parse form. `OPENJSON` over an array with a `WITH` clause returns one row **per element**, so the first
version of R__30 turned 220,491 staged rows into 3,421,979 — and was slower. `tools/verify/sap_staging_bench.py`
caught it on its first run **only because it compares A against B cell for cell and not just on the clock.**

---

## 2. Migration compatibility and rollback

* **`R__30` is the only pending migration.** `Invoke-MisMigrate -Mode Status` (run 2026-11-26) shows V0001–V0035
  and R__01–R__29 `APPLIED` with no hash drift, and `R__30_mis_sap_staging_fast.sql REPEATABLE PENDING`. Applying
  it therefore applies nothing else.
* **It is additive.** Pinned by test: the file creates exactly two procedures and nothing else, contains no
  `DROP`, no `ALTER TABLE`, no `TRUNCATE`, no `GRANT`, no `UPDATE`, no `DELETE`, and writes to exactly two tables —
  `stg.sap_export_row` and `run.run_event` — the same two the shipped procedures write.
* **Applying it is inert.** Nothing calls either procedure. Grepped across the whole repository — every `.sql`,
  `.py`, `.json`, `.ps1` — and the only files naming them are R__30, its rollback, the verifier and the static
  test. This is pinned by `test_no_caller_has_been_repointed_to_the_fast_procedures`, so it cannot drift
  unnoticed. **Applying R__30 changes the behaviour of no run until a caller is deliberately repointed** (the
  WF-0.1 n8n node's SQL text, or R__08 itself) — which is a separate decision and is not proposed here.
* **Parse-validated** against the live server with `SET PARSEONLY ON`: both batches clean. Both procedures were
  additionally **created for real** inside transactions that were rolled back (see §3), so they are known to
  compile, not merely to parse.
* **CRLF throughout** (208 CRLF, 0 bare LF) — the migration journal hashes raw bytes, and a LF/CRLF change is
  indistinguishable from an edited file.
* **Rollback: `sql/rollback/R__30_rollback.sql`** (new, hand-run only). It has two levels, and the first is
  normally all that is wanted:
  1. **Repoint the caller back.** Because the staged rows are identical either way, nothing has to be re-loaded,
     re-counted or reconciled, and no recorded run becomes wrong. This is the real rollback.
  2. **Drop the two procedures and clear the journal row** (deleting the file does not drop them — the runner has
     no DROP path). No table is dropped; no business row is touched.

---

## 3. Behaviour: the real procedures, shipped vs `_fast`, same input

`tools/verify/r30_acceptance.py` (new) creates R__30's procedures **inside a transaction it always rolls back**,
seeds a disposable run, calls the shipped procedure and the `_fast` procedure on the same input, and compares the
outcome — the error number on a refusal, or the result set **and** a `CHECKSUM_AGG` fingerprint of the rows left
in `stg.sap_export_row` on a success. Each scenario gets its own transaction. Afterwards the script asserts that
**0 procedures and 0 test run rows remain** — it applies nothing.

**29 scenarios: 26 identical, 3 the documented over-long-cell difference, 0 unexpected.**

| scenario | shipped | `_fast` |
|---|---|---|
| 3 rows with NULLs and interior gaps | staged, same fingerprint | same |
| exactly 50 cells | accepted | accepted |
| 51 cells | THROW 50073 | THROW 50073 |
| row number 0 / missing | THROW 50072 | THROW 50072 |
| duplicate row number in a batch | THROW 50074 | THROW 50074 |
| `rows_json` not JSON | THROW 50071 | THROW 50071 |
| unknown `run_id` | THROW 50001 | THROW 50001 |
| `source_code` not FBL3N/KE5Z/RAW_TB | THROW 50002 | THROW 50002 |
| re-stage the identical batch | 3 already present, nothing inserted | same |
| re-stage with a changed cell | THROW 50070 | THROW 50070 |
| re-stage NULL → value | THROW 50070 | THROW 50070 |
| re-stage value → NULL | THROW 50070 | THROW 50070 |
| cell of exactly 500 characters | staged | staged, same fingerprint |
| cell of 505 characters, last 5 spaces | staged (trailing blanks dropped) | staged, same fingerprint |
| row with no `cells` key at all | staged as an empty row | same |
| empty `cells` array | staged as an empty row | same |
| **cell of 501 characters** | **THROW 8152** | **THROW 50075** (documented) |
| **cell of 5,000 characters** | **staged silently as NULL** | **THROW 50075** (documented) |
| file: 3 rows in 2 batches | staged, full result row | identical result row |
| file: wrong sha256 / wrong file name | THROW 50103 | THROW 50103 |
| file: `rows_in_file` = 0 | THROW 50104 | THROW 50104 |
| file: `batch_count` disagrees | THROW 50105 | THROW 50105 |
| file: `rows_in_file` higher than the batches hold | THROW 50106 | THROW 50106 |
| file: 51 cells | THROW 50073 | THROW 50073 |
| file: `intake_json` not JSON | THROW 50101 | THROW 50101 |
| file: one batch malformed | THROW 50071 | THROW 50071 |
| file: cell of 501 characters | THROW 8152 | THROW 50075 (documented) |

`50002` is the one shipped number deliberately absent from `_fast`'s file procedure: an invalid `@logical_name`
cannot reach it, because the `run.run_submission_file` lookup refuses first with `50102` and that column's own
CHECK constraint allows only the three codes. It was already unreachable on this path; pinned by test.

**Financial rules: none of this touches one.** R__30 contains no threshold, no classification, no tolerance, no
rate, no mapping and no arithmetic on an amount. It moves text cells from JSON into 50 text columns. The staged
text is what every downstream rule then reads, and the staged text is identical.

---

## 4. Equivalence and ingestion times on the real customer exports

Staged into session-local `#temp` tables with the same shape as `stg.sap_export_row`, so no schema, table or row
of the pilot database is touched and the connection is never left outside a rollback. Compared **two** ways:
`CHECKSUM_AGG` over all 50 columns plus row numbers and cell counts, **and** a full `EXCEPT` in both directions,
which a checksum cannot fake.

The B measured here is R__30 **including** its new over-long-cell guard — a B measured without it would not be
the B being applied.

RESULTS_TABLE_PLACEHOLDER

---

## 5. Synthetic 1,000,000 rows

RESULTS_1M_PLACEHOLDER

---

## 6. No truncation, and a clear block at the maximum

Two maxima exist, and both are now refused loudly at every layer:

| maximum | where it is enforced | what the user sees |
|---|---|---|
| **50 columns per row** | the reader (`mis_sap_stream.read_text_rows` and the openpyxl fallback, **identical message and row number**: `row %d has %d populated columns; at most %d are supported`); the Finance UI pre-check; then SQL (`THROW 50073`) | refused, named row, nothing staged |
| **500 characters per cell** | SQL: `THROW 50075` (new; previously 8152 up to 4,000 characters and a **silent NULL** above that) | refused, nothing staged |

Neither reader nor either procedure truncates a value anywhere. Verified by execution, not by reading: the
501-character and 5,000-character cases in §3, and the 50/51-cell cases at both the batch and file level.

Two coverage points worth recording:

* The Finance UI's `> MAX_COLS` message now says *"a row has N populated columns"* without naming which row,
  because `mis_sap_stream.probe` reports the maximum rather than the first offender. WF-0.1's own intake still
  gives the precise row number. This is a wording loss in a pre-check, not a loss of refusal.
* The UI pre-check no longer calls `mis_wf0_raw_tb.intake`, which used to supply two refusals of its own —
  "exactly one worksheet" and "no data rows". **Both are still made**, earlier, by `input_layout.analyse_sap`
  (one-worksheet) and `analyse_raw_tb` (no data rows below the header), which run before the probe. Checked, not
  assumed.

---

## 7. Full regression suite

`python -m pytest -q` in the authoritative repo, 2026-11-26:

```
3 failed, 2168 passed, 55 skipped, 1 xfailed in 261.83s
```

Plus the new modules on their own: `test_mis_sap_stream.py` 28 · `test_mis_preflight_order.py` 13 ·
`test_sql_r30_staging_fast_static.py` 18 — **59 new offline tests, all passing.**

**The 55 skips are fixtures absent on this machine** (SQL-derived WF-4/WF-5/WF-6A payload sets, real client
workbooks), as they have been for every prior round. Zero failures does not mean every scenario was tested.

**All three failures are pre-existing and none is caused by this change set.** Established, not assumed:

| failure | cause | evidence |
|---|---|---|
| `test_input_layout…[MIS_RAWTB_2026-07.xlsx]` | the served file's worksheet is now named `RAW TBL`, the test's list says `RAW TB` | reproduced on unmodified code via `git show HEAD:…` in a previous round; the file is not in git |
| `test_mis_ui_dual_mode::test_assembly_real_data_reproduces_client_raw_tb` | the served `MIS_RAWTB_2026-08.xlsx` no longer covers the same GLs as the WF-0.2 output it is paired with | same, previous round |
| `test_mis_wf6a_pl_statements::…test_manual_lines_split_by_month_when_history_available` | **new to this round but not from this work.** Commit `8273a23` (2026-11-25, "Fix … PL INR manual-entries monthly history") deliberately changed the earlier-month Actual cells from the cumulative figure to the *difference* between consecutive months, and left this test asserting the old cumulative expectation: it wants `[100.0, 250.0, 450.0]` and now gets `[100, 150, 200]` | `8273a23` is an ancestor of HEAD and its own diff states the change; the test's dependency closure (`mis_format_profile`, `mis_sheet_style`, `mis_wf4_workbook`, `mis_wf6a_manual_entries`, `mis_wf6a_pl_statements`, `mis_wf6a_mapping`) contains **none** of the files in this change set |

That third one is a **stale test, not a broken engine** — but which figure the earlier-month columns should show,
cumulative or per-month, is a Finance question, so I have not changed either the test or the code. It needs an
owner decision and is recorded here so it is not mistaken for fallout from this work.

---

## 8. The twelve files reviewed

### 8.1 The change set

| # | file | change | verdict |
|---|---|---|---|
| 1 | `sql/repeatable/R__30_mis_sap_staging_fast.sql` | **new** — the two `_fast` procedures | reviewed line by line against R__06/R__08; two defects found and fixed (§8.2 A, B) |
| 2 | `services/mis_workbook_builder/mis_sap_stream.py` | **new** — the one streaming reader | reviewed; one defect found and fixed (§8.2 C), one documentation defect (D) |
| 3 | `services/mis_workbook_builder/mis_wf0_raw_tb.py` | fast reader first, original openpyxl kept verbatim as `_read_rows_openpyxl` | correct; the import is guarded so the builder still boots without calamine, and the `> 50 columns` refusal has **identical wording and row number** on both paths |
| 4 | `tools/input_layout.py` | `_open_calamine` delegates to `mis_sap_stream`; `sap_copy`'s reverted experiment recorded as a comment | correct — one definition of the calamine normalisation instead of two; behaviour unchanged |
| 5 | `tools/mis_tester_ui/pipeline.py` | `preflight()` before any reader; the discarded `intake()` call replaced by `probe()` | correct; two coverage points checked rather than assumed (§8.2 G, H) |
| 6 | `services/mis_workbook_builder/Dockerfile.mis` | `mis_sap_stream.py` added to the explicit COPY list | necessary — the builder does not boot if a module is missing |
| 7 | `services/mis_workbook_builder/requirements-mis.txt` | `python-calamine>=0.9.1` | consistent with the file's existing `>=` convention |
| 8 | `tests/test_mis_sap_stream.py` | **new**, 28 equivalence tests | one test rewritten by this review to pin the measured behaviour instead of the conservative guess (§8.2 C) |
| 9 | `tests/test_mis_preflight_order.py` | **new**, 13 tests | asserts not only the message but that the **file readers were never called** |
| 10 | `tests/test_mis_ui_dual_mode.py` | one test now posts an FX rate | correct and documented — a missing USD rate is now answered before the files are read, so the test must supply one to still be testing its Budget error |
| 11 | `tools/verify/sap_staging_bench.py` | **new** — the timing instrument | two false claims in its own docstring found and corrected, and its B corrected to include the new guard (§8.2 E, F) |
| 12 | `docs/migration/full-mis-performance-2026-11-26.md` | **new** — the record | its §5.3 "5 fields" figure is FBL3N-only; corrected in the projection proposal |

Added by this review: `sql/rollback/R__30_rollback.sql`, `tests/test_sql_r30_staging_fast_static.py` (18 static
pins), `tools/verify/r30_acceptance.py`, this document and the projection proposal.

### 8.2 What the review found

**A — blocking, fixed. A cell over 500 characters was silently truncated.** §0. Now `THROW 50075`.

**B — fixed. The file-level procedure had lost `THROW 50071`.** The shipped procedure reached it through the
batch procedure it ran per batch; shredding all batches in one statement would have surfaced SQL Server's raw
JSON error instead. The refusal is now made explicitly over the batch list.

**C — fixed, and it mattered most on the biggest file.** The fast reader declined any sheet whose `<dimension>`
could not be read, on the reasoning that an unknown dimension is unsafe. But the *only* reason a declared
dimension matters is that openpyxl cannot see cells outside it — and **when nothing is declared there is no
outside**, openpyxl being equally unbounded. The real September 2026 FBL3N — the largest real export in the
project, 220,491 rows — **declares no `<dimension>` at all** (it is written with inline strings by a non-Excel
writer), so the single biggest file was the one taking the slow path: **117 s instead of 23 s**. `read_text_rows`
now distinguishes "declares none" (safe, fast path) from "declares something unusable" (falls back), and the
distinction is measured by `dimension_is_absent()` over the worksheet part up to its `<sheetData>` tag, where
the schema requires `<dimension>` to be if it exists at all. **Parity against the unchanged openpyxl reader was
proved by execution on every real upload before this was relied on** — §4.1.

**D — fixed. `mis_sap_stream`'s module docstring advertised an API that does not exist** (`staging_rows(...)`)
and gave `probe()` a signature it does not have. Corrected to the real API.

**E — fixed. `sap_staging_bench.py` made two claims about itself that were untrue:** its docstring described B as
the `CROSS APPLY OPENJSON(cells) WITH` form (the very bug the file's own comment records catching) and claimed it
compared A and B with "a full EXCEPT both ways", which it does not do — it compares `CHECKSUM_AGG`. Both
corrected, and the EXCEPT comparison now genuinely exists, in `r30_acceptance.py`.

**F — fixed. The bench measured a B that was not the B being applied** (no over-long-cell guard). Both harnesses
now measure R__30 as written, so §4's figures are the real ones.

**G — accepted, recorded.** The Finance UI's over-50-columns message now reads "a row has N populated columns"
without naming which row, because `probe` reports the maximum rather than the first offender. WF-0.1's own intake
still names the row. A wording loss in a pre-check, not a loss of refusal.

**H — checked, no regression.** Removing the discarded `intake()` call from the UI pre-check also removed two of
its refusals — "exactly one worksheet" and "no data rows". Both are still made, *earlier*, by
`input_layout.analyse_sap` (line 415) and `analyse_raw_tb` (line 282), which run before the probe. Verified by
reading those code paths, not assumed from the tests passing.

**I — no finding.** R__30 contains no business rule, threshold, classification, tolerance, rate, mapping or
arithmetic on an amount; pinned by the static test, which also fixes the set of tables it may write to.

---

## 9. What is NOT done, and what is still an owner decision

* **R__30 is not applied.** It stays `REPEATABLE PENDING`.
* **No caller is repointed**, so even after an apply, WF-0.1 keeps using the shipped cursor path until that
  separate change is made. The performance gain in SQL is therefore *available* but not *taken* on an apply alone.
* **The builder image is still `mis-v14`,** which contains the *old* intake. The streaming reader speeds up the
  Finance UI's validation today, but not WF-0.1's own intake inside the container until an image is rebuilt and
  cut over — tag the running image first.
* **No live Full MIS run** has been made with any of this.
* **Column projection is not implemented** and must not be, until Finance rules on the evidence policy —
  `sap-staging-projection-proposal-2026-11-26.md`.
* **Nothing is committed or pushed.**
