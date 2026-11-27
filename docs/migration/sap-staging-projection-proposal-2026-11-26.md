# Proposal: stage the fields WF-0 reads, not every cell of every row

**For:** the project owner and Finance — this is an **evidence-policy decision**, not an engineering one.
Nothing in this proposal is implemented. Nothing should be, until Finance has ruled.
**Date:** 2026-11-26 · **Companions:** `full-mis-performance-2026-11-26.md` (the measurements),
`r30-acceptance-2026-11-26.md` (the separate, already-reviewed R__30 change, which this does **not** depend on).

---

## 1. The decision in one paragraph

Today every cell of every row of the three SAP exports is copied into SQL Server as text, in a 50-column table,
and kept. The engine reads about **ten** of those columns. The rest is kept as evidence. But the real evidence —
the file Finance actually uploaded, byte for byte, with its SHA-256 recorded against the run — is **already** kept
separately and is already the thing every identity check compares against. The question is therefore not "may we
throw evidence away"; it is **"is the immutable original file, plus its hash, plus the run record, enough of a
record of what we were given — or must SQL also hold a second, cell-by-cell copy of it?"** If the original file is
enough, staging can carry the fields the engine types plus the one flag its exclusion findings are defined on,
which is the single largest remaining performance win and also the largest reduction in database growth. If the
second copy inside SQL is itself required evidence, then the current contract is correct and the answer is simply
no — in which case nothing further should be attempted here, and the honest position is that a Full MIS run on a
1,000,000-row export cannot be brought near ten seconds.

**Recommendation: adopt the projection, keeping the full header row and the blank-row flag, and keep the original
file as the evidence of record.** My reasoning and the exact losses are below. I am not asking for agreement on
the engineering; I am asking Finance to confirm the evidence position in §4.

---

## 2. What is staged today, and what it costs

`stg.sap_export_row` holds, per staged row: the run, the source code, the sheet row number, and **50
`nvarchar(500)` columns** — every cell of that row as text, position by position. The contract is deliberate:
"whatever the file had, in the position it had it, verbatim".

Measured costs of that contract (real September 2026 submission, FBL3N, 220,495 rows, 3,421,981 cells):

* the intake builds **36.0 MB of JSON** for that one file, and today sends it to SQL Server as a single
  interpolated T-SQL literal through an n8n expression;
* shredding that JSON into the 50 columns is the slowest database step in the whole pipeline;
* `stg.sap_export_row` and `stg.sap_fbl3n_line` together were **63% of all table data** in the pilot database
  before the November retention cleanup, which deleted 2,166,467 rows and recovered ~166.6 MB — i.e. the growth is
  not theoretical, it has already had to be managed by deletion once;
* at 1,000,000 rows the same contract means ~140.8 MB of JSON per file and, on this server, **8 min 41 s** of
  staging on the path that is live today, **2 min** even after R__30, and **3½ min** with no JSON at all —
  against a reader that needs about **54 s** just to read the file. The staging contract, not the reader and not
  the JSON shredding, is what puts ten seconds out of reach.

---

## 3. What the engine actually reads out of it

Read out of the SQL, not assumed. Two procedures consume the staged rows — `mis.usp_wf01_load_source` (R__04,
FBL3N and KE5Z) and `mis.usp_wf02_*` (R__05, the SAP trial balance) — and between them they use:

1. **The header row (row 1), in full**, through `stg.v_sap_export_cell`, to map each required field's aliases
   (`ref.sap_header_alias`) onto a column index. The header row's complete width is genuinely needed — the
   mapping is by name, not by position, which is what makes the pipeline tolerant of SAP re-ordering its columns.
2. **One flag per data row: "is this row entirely empty?"** — `stg.v_sap_export_row_text` concatenates all 50
   columns and the rule is `LEN(row_text) = 0`. This is what raises the `WF0_BLANK_ROW_EXCLUDED` findings. It
   depends on *whether* any cell had content, never on *what* the content was.
3. **The located field cells, and only those.** Per source:

   | source | fields the engine locates and types |
   |---|---|
   | FBL3N | `gl`, `profit_centre`, `amount_local`, `posting_date`, `company_code` |
   | KE5Z | `gl`, `profit_centre`, `amount_pclc`, `company_code`, `posting_period` |
   | RAW_TB (SAP TB) | `gl`, `nature`, `company_code`, `g`, `h`, `i`, `j`, `status` |

   Plus the key column's value for the `WF0_NON_DATA_ROW_EXCLUDED` rule — which is `gl`, already in the list.

**A correction to my own earlier note.** `full-mis-performance-2026-11-26.md` §5.3 said "WF-0 types only 5
fields". That figure is FBL3N's. The union across the three sources is **ten distinct field codes**, and the
SAP trial balance alone needs eight. The proposal below is sized on the real union, not on the FBL3N figure.

Nothing else in the project reads `stg.sap_export_row`: grepped across every migration and repeatable. The
columns outside that set are written, stored, backed up and never read by any calculation.

---

## 4. What the proposal is — and precisely what leaves SQL

**Stage, per file:** the header row verbatim and in full (unchanged from today); then, per data row, the located
field values as **typed** columns, plus the one boolean "this row had content".

**What stops being in SQL, stated plainly, with nothing softened:**

* the **text of every cell outside the located fields**, for every data row. For an FBL3N row that is the
  document number, document date, assignment, clearing document, reference, user name, text, currency, tax code
  and whatever else that month's export carried;
* the **position** of those cells (which column a given value sat in);
* the ability to answer, **from SQL alone**, a question of the form "what did row 48,120 of the September FBL3N
  say in its Reference column?" or "show me every staged row whose Text column mentions X";
* the ability to **re-derive a new field from staged data without re-reading the file** — if Finance later needs a
  field nobody has needed so far (say, Document Date), today it is already in SQL; afterwards the file must be
  read again to get it.

**That last point is the only one I consider a genuine operational loss**, and §6 is how it is handled.

**What remains, and where:**

| the record | where it lives today | after this change |
|---|---|---|
| the file Finance uploaded, byte for byte | File Service `Input` zone + the submission's own job folder | **unchanged** |
| its SHA-256, size, name, and which run used it | `run.run_submission_file`, checked on every stage (`THROW 50103` on any mismatch) | **unchanged** |
| the sheet name, row count and batch count the reader saw | `run.run_event` `FILE_STAGED`, and the intake result | **unchanged** |
| the header row, in full, as text | `stg.sap_export_row` row 1 | **unchanged** |
| which rows were excluded and why | `ctl.finding` (`WF0_BLANK_ROW_EXCLUDED`, `WF0_NON_DATA_ROW_EXCLUDED`), per row number | **unchanged** |
| the typed, per-row figures the reports are built from | `stg.sap_fbl3n_line` / `stg.sap_ke5z_line` / the WF-0.2 tables | **unchanged** |
| every cell of every data row, as text, by position | `stg.sap_export_row` c01…c50 | **no longer stored** |

So the audit chain is unbroken in this sense: the original file is immutable and hashed, the hash is bound to the
run, and the run records which rows it kept, which it excluded and why, and the typed value it derived for every
field it used. What is lost is a **second copy, inside SQL, of material the engine never consults** — not the
primary record, and not any figure that reaches a report.

---

## 5. How auditability works afterwards

Three questions an auditor or Finance actually asks, and how each is answered after the change:

**"Is this the file you were given?"** Unchanged, and this is the strongest link in the chain: the original file
is kept, its SHA-256 is recorded against the run, and the staging procedure itself refuses to proceed if the file
the reader read does not match the file the run was opened with, by name **and** hash (`THROW 50103`). Verbatim
cell staging never contributed to this answer.

**"How did GL 5100450 / profit centre 1410 / this amount get into the report?"** Unchanged. The typed per-row
lines (`stg.sap_fbl3n_line` and its siblings) carry both the **raw text** and the **typed value** of every field
the engine used, per source row number, together with its parse status. That is the trace the engine's own rules
run on, and it is not affected by this proposal.

**"What else was on that row in the file?"** This is the one that changes. Afterwards it is answered from the
original file — opened at the recorded row number — rather than from a SQL query. The answer is the same answer,
because the file is the thing the staged copy was copied from; it takes a tool run instead of a `SELECT`. I
propose that this be made a first-class, scripted operation rather than an ad-hoc one, so the capability is
genuinely retained and not merely asserted: a small verifier that takes a run id, a source and a row number,
re-reads the hashed original, and prints that row exactly as the reader saw it — including a re-check of the
file's hash against the run record, so the answer is self-proving.

---

## 6. How reprocessing works afterwards

**Re-running a period** is unchanged in every respect. A re-run already re-reads the original file from the
`Input` zone through WF-0.1's own intake — it does not read `stg.sap_export_row` from the earlier run. Staging is
already immutable per run (`THROW 50070`), and a corrected run already requires superseding the earlier one. None
of that machinery is touched.

**Needing a field nobody needed before** — the real loss in §4 — is handled the same way, and this is why it is
manageable rather than serious: the field is added to `ref.sap_header_alias`, and the period is re-run. The file
is still there, hashed, and the alias mechanism already exists for exactly this. What changes is that such a
change now requires a **re-run** rather than a `SELECT` against already-staged text. For a closed period that
means superseding the published run, which is a deliberate, recorded act — and is already the required procedure
for any correction.

**Historic data staged before the change** is unaffected: it stays as it is, in the 50-column form, queryable as
today. The proposal changes what *new* runs write, and should not migrate or rewrite anything already recorded —
consistent with the project's no-overwrite-evidence rule.

---

## 7. What it would cost, and what it would not change

Build: a new typed staging table and its procedure; a projecting intake in the builder (the reader already yields
one row at a time, so this removes work rather than adding it); the header-mapping step moves from SQL to the
intake *or* stays in SQL against the staged header row — the latter is preferable, because it keeps the
alias-mapping rule in one place, in SQL, where it is today; the two load procedures read the new table; the
verifier in §5; and a parity run proving that for every real export April–September the **typed lines** produced
are identical, row for row, to those the current path produces. That parity run is the acceptance test, and it is
the same discipline used for the reader swap (32 real files, every cell compared, 0 differences) and for R__30
(every staged row compared, 0 differences).

What would **not** change, and must be stated because it is the thing most worth protecting: no business rule, no
threshold, no classification, no tolerance, no FX rate, no mapping, no report layout, no source precedence. The
typed values the reports are built from are produced by the same helpers from the same cells. If the parity run
shows a single differing typed line, the change does not ship.

**Expected gain** — to be measured rather than promised, but the shape is known from the figures in §2: the JSON
payload per file falls by roughly the ratio of staged cells, the shredding falls with it, and database growth
falls by about the same factor. Combined with R__30, with not sending the payload through an n8n expression, and
with reading the three files concurrently, this is the only one of the five identified steps that changes the
order of magnitude rather than the constant. It is still **not** a promise of under ten seconds at 1,000,000
rows: the reader alone needs about 54 s for such a file today, so that target additionally requires reader
parallelism and should not be treated as settled until measured.

---

## 8. Risks, and what would be irreversible

| risk | severity | mitigation |
|---|---|---|
| Finance later needs a cell outside the projected set, for a closed period | **the main one** | the original file is kept and hashed; add the alias and re-run (superseding). The §5 verifier answers one-off questions without a re-run |
| a subtle difference in how a projected field is located or typed | high if it happened | the parity run on every real export April–September; no ship on one differing typed line |
| the blank-row / non-data-row findings change | high if it happened | the blank flag is carried explicitly, and `gl` (the key column) is in the projected set, so both rules keep their inputs; pinned by parity on `ctl.finding` too |
| an auditor expects the cell-level copy to exist in SQL | **this is the decision, not a risk to mitigate** | if so, do not do this |

**What is irreversible:** for a run staged *after* the change, the un-projected cell text is not in SQL and cannot
be reconstructed from SQL. It can be reconstructed from the original file for as long as that file is retained —
so **the file retention policy becomes load-bearing** in a way it is not today. If Finance adopts this, the
retention policy for the `Input` zone should be stated explicitly and deliberately in the same decision, because
the proposal's whole evidence argument rests on it.

---

## 9. What I need from Finance

1. Confirm that **the immutable, hashed original file is the evidence of record** for what was supplied, and that
   SQL is not independently required to hold a cell-by-cell copy of it.
2. Confirm the **retention policy for uploaded input files** (how long the `Input` zone keeps them), since the
   answer to (1) depends on it.
3. Confirm that **answering "what else was on that row" by re-reading the hashed original** — with a scripted,
   self-proving verifier — is acceptable in place of a SQL query.

With those three answered yes, I would implement it behind the parity run in §7. With (1) or (3) answered no, the
current 50-column contract stands, and the ten-second target at 1,000,000 rows should be formally dropped rather
than pursued.
