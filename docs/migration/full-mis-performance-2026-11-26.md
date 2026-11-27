# Full MIS Processing — where the time goes, and what was done about it

**2026-11-26.** Two things were asked for: make Full MIS Processing far faster (the stated target is under
10 seconds, even for a 1,000,000-row export), and stop the UI from spending ten minutes checking files before
it reports something it already knew — that the month's USD rate is fixed and the run has to start again.

Every number below is measured on this machine against the real client exports. Where something was tried and
did **not** pay, that is recorded too (§3g, §6), because the point of this file is to stop the next round
guessing.

---

## 1. The run this started from

Full MIS submission `c106382e`, period 2026-09, 2026-11-25, from its own record
(`tools/mis_tester_ui/results/c106382e.../job.json`):

| | |
|---|---|
| submitted | 12:25:57 UTC |
| validation failed | 12:38:46 UTC |
| **time spent** | **12 minutes 49 seconds** |
| files | FBL3N 13.4 MB / 220,495 rows, KE5Z 1.2 MB / 25,964 rows, SAP TB, Budget, Manual Entries |
| validation errors | exactly one: *"The USD rate for 2026-09 is already locked at 89 (since 2026-11-21) and cannot be changed. Leave the USD rate blank to use it."* |

That answer depended on two values known the instant the form was submitted — the reporting period and the
rate typed into the form. It did not depend on a single byte of any uploaded file.

Stage timings of the Full MIS runs of 2026-11-25, from their own job records:

| period | validation | phase 0 (WF-0.1/0.2) | prepare | calculation (WF-1…5) | publication | total |
|---|---|---|---|---|---|---|
| 2026-05 | 144 s | 141 s | 4 s | 37 s | 6 s | ~5.5 min |
| 2026-06 | 181 s | 188 s | 3 s | 33 s | 4 s | ~6.8 min |
| 2026-07 | 261 s | 33 s | 7 s | 110 s | 35 s | ~7.5 min |
| 2026-08 | 500 s | 349 s | 5 s | 36 s | 8 s | ~15 min |
| 2026-09 | **769 s** | — | — | — | — | refused |

Validation and phase 0 are the whole problem. Everything after them — the actual MIS calculation, WF-1
through WF-6, and the final workbook — already runs in well under two minutes.

---

## 2. Why it was slow: the same bytes walked four times

Measured on the real September FBL3N, one process, each step in turn:

| step | what it does | time |
|---|---|---|
| `input_layout.analyse_sap` | calamine reads the file into a 220,495 × 80 matrix (17.6 M Python objects) and validates every amount | 11.35 s |
| `input_layout.sap_copy` | that matrix → a 2,760,501-entry `{(row, col): value}` dict → sheet XML → the written file read back into a second full matrix → 2.76 M cell comparisons | 30.56 s |
| `mis_wf0_raw_tb.intake` | **openpyxl re-reads the same bytes**, converts 2.76 M cells to text, and serialises **36.0 MB of JSON** batch strings | 84.27 s |
| | **total, FBL3N alone** | **126.18 s** |

WF-0.1 then runs that same `intake` again, for real, inside the builder. And this is the part the UI threw
away: **validation only ever wanted three facts out of that 84-second step** — the worksheet name, the row
count, and "is this really an FBL3N". The 36 MB of JSON was built and discarded.

126 s of CPU does not explain 769 s of wall clock; the rest is memory. Measured with `tracemalloc` on the
analyse + copy of that one file: **peak Python heap 2,038 MB**, on a laptop that is also running SQL Server
(~2 GB), n8n, the builder and the file service.

### The database side

`mis.usp_stage_rows_batch` (R__06) shreds each 1,000-row batch with

```sql
SELECT j.[row], (SELECT COUNT(*) FROM OPENJSON(j.cells)),
       c01 = JSON_VALUE(j.cells, '$[0]'), ... c50 = JSON_VALUE(j.cells, '$[49]')
FROM OPENJSON(@rows_json) WITH ([row] int '$.row', cells nvarchar(max) '$.cells' AS JSON) j;
```

Each of those 51 functions parses that row's `cells` array again from the start: **52 JSON parses per row,
11.5 million for the September file**. Microsoft's own guidance names this pattern — SQL Server parses the
same JSON text twice when `OPENJSON` is combined with `JSON_VALUE`, and the `WITH` clause gets every value
out of one parse.

Three further costs sit beside it:

* `mis.usp_stage_input_file` (R__08) drives the 221 batches through a **T-SQL cursor**, one `EXEC` each, and
  every call creates a 50-column temp table and counts the whole staging table.
* the immutability guard is a hand-written **50-column OR chain** (150 terms) to make `NULL` compare equal to
  `NULL`. `EXCEPT` already does that, set-based, in four lines.
* n8n passes the whole intake result into the SQL node as **one interpolated T-SQL string literal** — 36 MB
  of JSON, regex-escaped inside an n8n expression, sent as `NVARCHAR` (72 MB on the wire as UTF-16).

---

## 3. What was changed

All of it is additive or mechanism-only. No business rule, threshold, classification, recorded value or
workbook cell changes, and the staged rows are proved identical, row by row, on every real file (§4).

**a. A period-scoped pre-flight, before any file is parsed** — `pipeline.preflight()`, called at the top of
both `validate_direct` and `validate_fullsap`, ahead of every reader. It runs the three checks that are
decided by the submission alone, all of them existing code: the USD-rate rule (`_usd_rate_plan`, unchanged,
just called earlier), the one-active-run rule (`period_block` → `mis.fn_period_run_block`, R__19) and the
one-current-report rule (`period_current_report`). Two of those three were previously only asked when the run
*started* — which on a Full MIS submission is after the files have been checked. A pre-flight error refuses
the submission immediately, says in as many words that the files were not checked, and leaves
`validation.checks` empty. **The 2026-09 case is now answered in about a second instead of 12 m 49 s.**

One deliberate consequence: a **missing** USD rate (mandatory since the client's 2026-11-23 decision for a
month with no locked rate) is now also reported before the files are read, where before it was reported after
them and only if nothing else had already failed. `tests/test_mis_ui_dual_mode`'s
`test_validate_then_review_shows_errors_and_no_run_button` now supplies a rate so it still tests the Budget
error it was written for.

"SQL could not be asked" is explicitly **not** treated as an answer: `period_block` returns the
`SQL_UNREACHABLE_BLOCK` constant in that case, pre-flight turns it into a warning, the file checks go ahead,
and `_run` asks again and fails closed before anything is created. An unreachable database can neither let a
blocked period through nor refuse a submission on its own.

**b. One shared streaming reader** — new `services/mis_workbook_builder/mis_sap_stream.py`. One pass, one row
in memory at a time, no intermediate representation. The calamine value normalisation that
`tools/input_layout._open_calamine` had carried since 2026-11-25 moved here, so WF-0's intake and the UI's
layout check now share **one** definition of how a calamine cell becomes the value openpyxl would have given.

**c. `mis_wf0_raw_tb.intake` reads through it**, with the original openpyxl reader kept in place, untouched,
as `_read_rows_openpyxl` and used whenever the fast path declines a file (§4). The intake's result is
unchanged, and its import of the new module is **guarded**: `Dockerfile.mis` lists its modules and
dependencies explicitly and a builder that cannot import a module does not boot at all, so without
`python-calamine` present `intake()` still works, at openpyxl speed. Pinned by
`test_intake_still_works_if_the_image_has_no_calamine`. `mis_sap_stream.py` and `python-calamine>=0.9.1` were
added to `Dockerfile.mis` and `requirements-mis.txt`.

**d. The UI's SAP pre-check no longer calls `intake` at all.** `mis_sap_stream.probe()` derives the three
facts from the matrix `analyse_sap` has already read, applying WF-0's own rules (`mis_wf0_raw_tb.KIND`, same
key header, same `scan_rows`, same trailing-cell trimming), with `skip_rows` set to `drop_leading_rows` so it
measures the copy WF-0 will actually receive rather than the upload. **84.27 s → 2.91 s**, and the 36 MB of
JSON is not built. The authoritative intake still runs, unchanged, inside WF-0.1 where its payload is used.

**e. The openpyxl fallback is bounded by real content.** `mis_sap_stream.content_bound()` gives the last row
that can hold anything openpyxl would call non-blank (last value row, or last error cell). The
owner-supplied trial balance declares `A1:AF1048334` and has 520 real rows; openpyxl was walking the declared
million. Capping `max_row` there can only drop rows openpyxl would have returned blank and the intake would
have trimmed, so the result is identical — and the file reads in a fraction of the time.

**f. `sql/repeatable/R__30_mis_sap_staging_fast.sql` — written, benchmarked, parse-validated, NOT APPLIED.**
`mis.usp_stage_rows_batch_fast` and `mis.usp_stage_input_file_fast`: single-parse `OPENJSON … WITH`, `EXCEPT`
instead of the OR chain, no cursor. Same parameters, same THROW numbers and messages, same result columns in
the same order, so the n8n nodes would need no edit. Both procedures parse cleanly on this SQL Server 2022
(`SET PARSEONLY ON`), and the shredding they use is compared against the shipped one cell for cell (§6).
`Invoke-MisMigrate.ps1 -Mode Status` shows it as `REPEATABLE PENDING`, which is the intended visible state —
applying it, and pointing `usp_stage_input_file` at it, is an owner decision, because it is on WF-0.1's live
path.

**g. Tried and REVERTED, recorded so it is not re-attempted blind:** doing `sap_copy`'s self-check row by row
off a streaming re-read instead of building a second full matrix. It produced byte-identical output and
identical metadata, but **the same 2,038 MB peak heap and the same time** (31.7 s original vs 32.5 s
streaming, measured back to back in one process). The peak is not the read-back — it is the 2.76 M-entry cell
dict plus the row strings and the joined sheet XML inside `asm._xlsx_bytes`. The change bought nothing, so it
was removed rather than left as churn in a validated integrity check; a comment in `sap_copy` carries the
measurement.

---

## 4. Two real differences the parity harness found — neither was assumed

The reader was replaced for speed, so every claim about it is an equivalence claim against the original
openpyxl reader on the real files. That harness found two genuine divergences a timing comparison would have
missed completely.

**python-calamine returns `''` for an error cell and cannot expose the text.** The owner-supplied RAW TB
carries a stray `#REF!` in `AE520`, about 150 rows below its last G/L row — content this project's notes
already describe. openpyxl returns the string `#REF!`, which makes row 520 the last non-blank row, so WF-0
stages **520** rows. calamine alone saw the row as blank, trimmed everything after row 367 and would have
staged **367** — a silent change to `rows_in_file`, to the staged rows, and to 153 `WF0_BLANK_ROW_EXCLUDED`
findings. Fixed rather than tolerated: `mis_sap_stream.error_cells()` reads the error text straight out of
the sheet XML and puts it back. It costs a C-level byte search for `t="e"` that finds nothing on every real
FBL3N/KE5Z export.

**openpyxl cannot see cells outside the declared `<dimension>`; calamine can.** The same trial balance
declares 32 columns while six rows carry Finance's own side notes out at columns AP…AU ("Reclass of EPCG
depreciation - March 25", "Reclass of Asset sale profit to non operating income - March -25", and four
numbers). openpyxl drops them, calamine reads them. Staging them would change what WF-0 records, which is not
a performance decision, so `read_text_rows` refuses the fast path for such a sheet
(`OutsideDeclaredDimension`) and the file goes through openpyxl — now bounded, so it is still far faster than
before.

Every real FBL3N and KE5Z in the repository was checked for this: **declared width equals real width on all
of them**, so they all take the fast path. Only the trial balance (and one RAW TB with no `<dimension>` tag
at all) falls back.

### Parity result

The harness compares `_read_rows_openpyxl` against the new `_read_rows` on every distinct real SAP input in
the repository — 32 files, April to September, 398 to 220,491 rows — asserting the sheet title, the row count
and **every cell of every row**:

```
32 distinct real input files
0 differences
```

Clean, uncontended timings of one submission's three SAP files, both readers in one process:

| file | rows | openpyxl | streaming | |
|---|---|---|---|---|
| September FBL3N | 220,491 | 142.51 s | **11.98 s** | 11.9× |
| September KE5Z | 25,957 | 8.03 s | **0.86 s** | 9.3× |
| September SAP TB | 398 | 0.15 s | 0.13 s | 1.2× |
| **all three** | | **150.70 s** | **12.97 s** | **11.6×** |

The one file that takes the **bounded openpyxl fallback** — the 520-row trial balance with the `#REF!` and the
wide notes, whose `<dimension>` claims 32 columns × **1,048,334 rows** — measured on its own:

```
declared dimension: 32 columns x 1048334 rows;  content_bound = 520
openpyxl, unbounded (as shipped) :   20.02 s   520 rows
bounded fallback (what runs now) :    2.20 s   520 rows   identical, 9x
last row still carries the #REF!
```

Offline tests: `tests/test_mis_sap_stream.py` (26) pins the equivalence on in-memory workbooks, including both
divergences above and the no-calamine fallback; `tests/test_mis_preflight_order.py` (11) pins the ordering —
and each of those asserts not only that the right message comes back but that **the file readers were never
called**, because a test that only checked the message would still pass if the thirteen minutes came back.

---

## 5. What it adds up to

**UI validation of the September FBL3N: 126.2 s → ~47 s** (`analyse_sap` 11.97 s + `sap_copy` ~32 s + `probe`
2.91 s). The KE5Z drops from ~8 s to ~0.9 s. **A pre-flight refusal: 769 s → about 1 s.**

**Staging the same 220,491 rows in SQL: 93.80 s → 26.41 s**, with the staged rows proved identical (§6).

### Under 10 seconds at 1,000,000 rows

Not reachable without a decision about what `stg.sap_export_row` is for. The measured reason, not a guess:

The staging contract is "the SAP export exactly as read, every cell as text, up to 50 columns". That requires
a Python string per cell on the way in and a JSON copy of each on the way out, and a 50-column row to bind or
shred on the server.

Measured, not estimated: the streaming reader does the September file's 220,491 rows × 16 columns in 11.98 s —
**18,400 rows/s, 294,000 cells/s**. A 1,000,000-row × 16-column export is therefore **about 54 seconds of
reading alone**, before SQL Server is called at all, and §6 shows the server then needs **520.98 s** for
1,000,000 rows through the shipped staging path. No reader choice touches either figure: the cost is the
per-cell materialisation the contract demands, on both sides.

What *would* get there, in the order I would do it:

1. **Stop building JSON and stop sending it through an n8n expression.** Hand the rows over as typed TDS
   parameter arrays or a table-valued parameter. This removes the 36 MB literal, the 11.5 M server-side JSON
   parses and the cursor in one move, and changes nothing about what is stored. §6 measures the simplest form
   of it.
2. **Apply R__30** for as long as the JSON path stays: 3.6× on the staging step, identical rows, no n8n edit.
3. **Project the columns.** WF-0 types five fields per row — GL, profit centre, amount, posting date, company
   code. The other 45 columns are kept as evidence, and the evidence that actually matters is already kept
   better: the original file itself, hashed and immutable in the Input zone. Staging five typed fields plus
   the file's hash instead of 50 text columns is the single biggest remaining win — and it is a **policy
   decision about evidence, not an optimisation**. It is for the owner and Finance to take, not for this work
   to assume.

   > **CORRECTION, 2026-11-26 (same day, the R__30 acceptance review).** "Five fields" is **FBL3N's** figure,
   > read off `usp_wf01_load_source` alone. Across all three sources the union is **ten** distinct field codes,
   > and the SAP trial balance needs eight of them by itself (`gl`, `nature`, `company_code`, `g`, `h`, `i`,
   > `j`, `status`, via `usp_wf02_*`). Two further things the engine genuinely reads out of the staged rows were
   > also missing from this paragraph: **the header row in full** (the alias mapping is by name, not position,
   > which is what makes the pipeline tolerant of SAP re-ordering its columns) and **one flag per row saying
   > whether the row had any content at all** (`stg.v_sap_export_row_text`, `LEN(row_text) = 0`, which is what
   > raises the `WF0_BLANK_ROW_EXCLUDED` findings). The proposal is sized on those real figures, not on this
   > paragraph's: `sap-staging-projection-proposal-2026-11-26.md`.
4. **Drop `sap_copy` entirely.** It exists only because WF-0's intake refuses a header below row 1, and all
   it does is remove leading title rows. If the intake took a "skip N leading rows" instruction the staged
   rows would be identical (same cells, same numbering) and ~32 s per FBL3N would disappear, along with the
   2,038 MB peak heap. What changes is the recorded input identity — WF-0 would register the client's own
   file instead of a derived copy, which is arguably better evidence, but it is a change to WF-0.1's recorded
   inputs and to its n8n wiring, so it needs authorisation.
5. **Run the three SAP files concurrently.** They are independent; today they are sequential. Worth little on
   its own now that the FBL3N dominates, but it is free alongside (3).

Items 1, 2 and 5 change no recorded value. Items 3 and 4 do, and both are written up here rather than done.

---

## 6. The staging benchmark

```powershell
cd C:\Medreich-Replica\Medreich-MIS-Dev\repo
pytest tests\test_mis_sap_stream.py tests\test_mis_preflight_order.py -q
python -I tools\verify\sap_staging_bench.py <path-to-an-fbl3n.wf0.xlsx> --rows 1000000
```

`sap_staging_bench.py` stages the same rows three ways into session-local `#temp` tables with the shape of
`stg.sap_export_row` — nothing in the pilot database is touched and every write is rolled back — and
**compares A against B cell for cell** (`CHECKSUM_AGG` over all 50 columns plus row numbers and cell counts,
both ways). A faster shred that stages a different row is worthless, so the run fails on any difference.

### Measured, real September FBL3N, 220,491 rows, 36.0 MB of JSON, 221 batches

| | mechanism | time | staged |
|---|---|---|---|
| **A** | the shipped pattern — `OPENJSON … WITH` + 50 × `JSON_VALUE`, 52 parses/row | 93.80 s | 220,491 |
| **B** | R__30's rewrite — one `OPENJSON … WITH` resolving `$.cells[0]…[49]`, 2 parses/row | **26.41 s** | 220,491 |
| **C** | `pyodbc` `fast_executemany`, no JSON at all | 47.04 s | 220,491 |

**A vs B: IDENTICAL** — `(220491, 24308250786, 3421979, -824002458)` both ways.

Worth noting that **B beats C** on this shape: binding 52 `nvarchar(500)` parameters per row over ODBC costs
more than one server-side parse of the same row. So "send it as parameters instead of JSON" is not
automatically the win it looks like — it becomes one together with column projection (§5.3).

### Measured, synthetic 1,000,000-row export, 13 columns, 140.8 MB of JSON, 1,000 batches

| | mechanism | time | staged |
|---|---|---|---|
| **A** | the shipped pattern | **520.98 s** | 1,000,000 |
| **B** | R__30's rewrite | **124.25 s** | 1,000,000 |
| **C** | `pyodbc` `fast_executemany`, no JSON | 212.88 s | 1,000,000 |

**A vs B: IDENTICAL** — `(1000000, 500000500000, 13000000, 1799328117)` both ways.

B is 4.2× A, and **B beats C at this scale too** (124.25 s against 212.88 s), the same way it did at 220 k:
binding 52 `nvarchar(500)` parameters per row costs more than one server-side parse of that row. So "send it
as parameters instead of JSON" is not on its own the win it looks like — it becomes one only together with
column projection (§5.3), which is what removes the 50 wide columns from both sides of the wire.

The point for the 10-second target is the absolute figures. **Staging 1,000,000 rows through the path that is
live today takes 8 minutes 41 seconds on this server**, 2 minutes even after R__30, and 3½ minutes with no
JSON at all — for a file that takes about 54 s just to read (§5). That is the whole case for §5.3: the
50-column verbatim staging contract, not the reader and not the shredding, is what puts 10 seconds out of
reach.

### The bug this benchmark caught in my own SQL, on its first run

The first version of R__30 used `CROSS APPLY OPENJSON(j.cells) WITH (c01 '$[0]', …)`. That looks equivalent
and is not: `OPENJSON` over an **array** with a `WITH` clause returns one row **per element**, so every staged
row was multiplied by its own cell count — **220,491 rows became 3,421,979**, and the "faster" version was
slower (110.41 s) as well as wrong. The correct form puts the cell paths in the same `WITH` clause that reads
the row (`'$.cells[0]' … '$.cells[49]'`). The comparison caught it immediately; a timing-only benchmark would
have shipped it.

---

## 7. Not done / known

* **R__30 is not applied** and `usp_stage_input_file` still uses the cursor path. Applying it is an owner
  decision.
* **The builder image still runs `mis-v14`,** which contains the *old* `intake`. The streaming reader
  therefore speeds up the **UI's validation today** but not WF-0.1's own intake inside the container until an
  image is rebuilt and cut over — an owner decision, with the usual tag-the-running-image-first rule. The
  Dockerfile and requirements are already updated for that rebuild.
* **No live Full MIS run was executed** with these changes. The evidence here is the parity harness, the
  offline tests, the staging benchmark and step-level timings — not an end-to-end run.
* **`sap_copy` is untouched and still costs ~32 s and 2,038 MB peak per FBL3N.** The streaming self-check was
  tried and reverted (§3g); the real fix is §5.4.
* `tools/input_layout._open_calamine` does **not** apply the declared-dimension check that `read_text_rows`
  does, so `read_matrix` (and therefore `sap_copy` and the UI's `probe`) still sees out-of-dimension cells. It
  was checked: no real FBL3N or KE5Z has any, and the trial balance never goes through `sap_copy` (its header
  is within the row-10 limit WF-0 accepts), so nothing is affected today. It could in principle make the UI's
  `probe` report a >50-column refusal for a file WF-0 would accept. Worth closing deliberately.
* **Two pre-existing test failures, confirmed not caused by this work** (both reproduced on unmodified code
  via `git show HEAD:…`):
  * `tests/test_input_layout.py::test_every_real_raw_tb_is_passed_through_unchanged[MIS_RAWTB_2026-07.xlsx]`
    — the served file on this machine now has a worksheet named `RAW TBL` while the test's own list expects
    `RAW TB`.
  * `tests/test_mis_ui_dual_mode.py::test_assembly_real_data_reproduces_client_raw_tb` — the served
    `MIS_RAWTB_2026-08.xlsx` no longer covers the same GLs as the WF-0.2 output it is paired with.

  Both read files that are not in git, so either the served files or the tests' expectations need correcting;
  that is an owner call.
