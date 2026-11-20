# WF-2 (TB Current Month) — Offline Implementation, OQ-P2-01 Decision Writeup, and Live Evidence

**Date:** 2026-10-26
**Rule observed:** offline first — the SQL + oracle gate passed, with recorded evidence, before the
n8n workflow was built; the live run followed as a separate, later step.
**Authority:** the EXECUTED Google WF-2 ("WF-2-TBCM (Final Medreich MIS Phase 2)", tested + LOCKED
2026-08-31, `MIS Google/docs/n8n/02-wf2-design.md` AS-BUILT section), with ONE deliberate, documented
departure — see Sec.2.

---

## 1. Preserved: WF-1's live-validated state

WF-1 was **not** rewritten or refactored as part of this work. For the record (full detail:
`CLAUDE.md` Sec.5, `SESSION_HANDOVER_2026-10-25.md` A.11):

| Field | Value |
|---|---|
| WF-1 workflow id | `m91VQ1msyQJTd9ey` (n8n) |
| WF-1 live execution id | `10796` (n8n), PASS |
| WF-1 run_id | `MED-MIS-20261026-144941-a076e4` |
| Input SHA-256 | `77c089b1673b0af6281acfd7f03d08281d424dc222aba028131c8af418bda674` |
| WF-1 SQL evidence | `calc.wf1_result.status = PASS`, `validation_ok = 1`, 213 BS / 173 PL / 386 rows, 0 reconciliation breaches, worst variance 0.0000009683 INR |

WF-2 was built as a genuinely **independent** workflow: its own `run_id` (via `mis.usp_run_create`,
not WF-1's), its own `calc.wf2_*` tables, no foreign key to any `calc.wf1_*` table, no n8n
Execute-Workflow edge to `MIS-WF-1 - Inputs`. It reuses the EXISTING, stateless
`POST /v1/phases/mis_wf1_inputs/validate` builder route purely for its RAW TB parsing side effect —
a reuse of a shared utility, not a connection to WF-1's run or SQL state.

---

## 2. OQ-P2-01 — the WF-2-specific business-rule blocker

### 2.1 The precise business decision required

**Which source governs PL classification (`Main grouping` / `Grouping`) for a given GL: the
reference workbook's `PL ` tab, or the BS_PL workbook / COA family?** The two disagree on the
classification TEXT for **80 GLs** (plus one GL, 5100450, present in only one of them). A decision
is needed because `TB Current month`'s own classification columns (Google's `AA`/`AB`, this
project's `calc.wf2_mapping.ref_*` / `.bspl_*`) must eventually collapse to ONE value per GL for
the customer-facing report — WF-2 defers that collapse (Sec.2.3), but something downstream must
still make it.

### 2.2 Source evidence and the conflicting interpretations

| Source | Position |
|---|---|
| `D-062` (`MIS Google/config/wf4-report-config.json`) | the reference workbook's `PL ` tab is *"the SINGLE AND FINAL authoritative source for PL classification"*; COA / BS_PL *"MUST NEVER override"* it |
| The Phase 2 directive | names the **BS_PL workbook** as the source |
| The EXECUTED Google WF-2 (tested + LOCKED 2026-08-31) | used **COA** (the BS_PL family, via `Chart_of_Accounts_Mapping_Rules.md`) exclusively for its `AA`/`AB` columns — `IFNA(VLOOKUP($D,COA!$B:$E,3,FALSE),"UNMAPPED")` |

These three do not agree, and the disagreement is not symmetric: D-062 and the executed WF-2
**actively contradict each other** (D-062 says COA must never override the reference tab; the
executed WF-2 used only COA and never consulted the reference tab at all). The most likely
explanation, stated plainly rather than resolved by assumption: **D-062 postdates the 2026-08-31
WF-2 test** — the 80-GL conflict between the reference tab and COA/BS_PL was only discovered during
Phase 2 of this On-Prem rebuild (`docs/migration/phase-2-reference-foundation.md` Sec.5), so the
executed WF-2 could not have taken it into account.

**Measured disagreement** (`docs/migration/phase-2-reference-foundation.md` Sec.5, confirmed again
here against the real 2026-07 period, Sec.2.5 below):

| Comparison | Rows | Whitespace-only | Genuine content conflicts |
|---|---|---|---|
| COA vs BS_PL `[PL]` | 299 vs 299 | 56 | 0 |
| COA vs reference `['PL ']` | 299 vs 300 | 0 | 80 |
| BS_PL vs reference `['PL ']` | 299 vs 300 | 30 | 80 |

`Main grouping` has **0** conflicts across all three sources — only `Grouping` (sub-line detail)
and the one extra GL differ. Section rollups are therefore unaffected regardless of which way this
is decided; only WF-3/WF-4's sub-line detail is.

### 2.3 Impact on WF-2 output and downstream phases

**WF-2 itself is NOT blocked**, for a specific, checkable reason, not an assumption: WF-2's own
PASS/WARN/FAIL gate (Sec.3) depends on whether a GL is mapped by **at least one** authority and on
the per-GL reconciliation — never on which authority's TEXT is "correct". `MIS Google/docs/n8n/
03-wf3-design.md` independently confirms this is the right posture one phase downstream too: WF-3's
own documented rule is *"operational Mapping != COA grouping -> logged, NON-blocking"* — i.e. the
project already decided, before this session, that a classification-text disagreement must never
block a run. Applying that same rule one phase earlier (where Google's executed WF-2 actually
writes the columns) is reuse of an accepted pattern, not an invented one.

**What IS deferred, and must eventually be decided:** the single, final `Main grouping` /
`Grouping` text that appears on the customer-facing report. WF-2 (this implementation) carries
**both** authorities side by side per GL (`calc.wf2_mapping.ref_main_grouping`/`.ref_grouping` and
`.bspl_main_grouping`/`.bspl_grouping`), flags disagreement, and collapses nothing. Until OQ-P2-01
is ruled on, **WF-3/WF-4 cannot pick one of these two values to print** — that is where the
business decision actually bites, exactly as `CLAUDE.md` Sec.7 already records (OQ-P2-01 blocks
WF-2, WF-3). This document narrows that: WF-2's *technical* gate is unblocked; the *downstream
report content* is not.

### 2.4 The safest proposed resolution (a proposal, not a decision — nothing here is invented)

1. **Do not pick an authority now.** Both are evidence, both are loaded (`ref.pl_bs_mapping`,
   neither `ref.ref_version` row active), and picking one in code would silently decide a business
   question nobody with the authority to decide it has been asked.
2. **Carry both forward, labelled, through WF-2** (done — `calc.wf2_mapping`) **and recommend the
   same pattern for WF-3/WF-4**: compute both, flag disagreement, let the display-layer decision be
   made ONCE, by whoever rules on OQ-P2-01, applied at the LAST point before the customer-facing
   report is rendered — not baked into every intermediate table along the way. This keeps the
   eventual ruling a one-line config change (which `ref.ref_version.is_active` flag to flip) rather
   than a re-implementation.
3. **When ruled on:** activate the chosen `ref.ref_version` row (`pl_bs_mapping_reference_workbook`
   or `pl_bs_mapping_bs_pl_workbook`) and set `ref.parameter.pl_authority_unresolved = 0`. No other
   schema change is needed — `ref.pl_bs_mapping.source_authority` already names a column WF-3/WF-4
   can key off once one is chosen. The 40 disagreement rows recorded against the real 2026-07 period
   (Sec.2.5) immediately become the answer key for validating that cutover.
4. Given the executed-workflow precedent used COA (Sec.2.2) and WF-3's own documented posture
   already treats COA-vs-operational disagreement as informational, the **lower-risk default if a
   decision is needed quickly** would preserve the executed behaviour (COA/BS_PL family) while
   explicitly flagging the 40 real disagreements for Finance review — but this is an engineering
   observation about which choice is lower-risk to implement, **not a recommendation on the
   accounting question itself**, which only Finance/the owner can answer.

### 2.5 Measured against the real 2026-07 period (this session, SQL-verified)

Running the dual-authority join against the real input: **0 unmapped PL GLs** (every real PL GL
this period is covered by at least one authority — consistent with the executed WF-2's own note
that "all 173 real PL GLs are in the 299-row COA"), **40 genuine disagreements** (of the 80
known-conflicting GLs across the full roster, 40 actually carry a balance this period), confirmed
sample `GL 3111300`: reference tab says `Sales Promotlon`, BS_PL/COA says `Forwarding /
Distribution` — an exact match to the example already cited in Phase 2's forensic record.

---

## 3. What was built

| Artifact | Purpose |
|---|---|
| `services/mis_workbook_builder/mis_wf2_tbcm.py` | offline oracle (dedup, fractional-GL detection, dual-authority classification, reconciliation, PASS/WARN/FAIL gate) — **not** a builder HTTP phase |
| `sql/migrations/V0015__mis_wf2_tables.sql` | `stg.wf2_cell`, `calc.wf2_line`, `calc.wf2_unit`, `calc.wf2_reconciliation`, `calc.wf2_mapping`, `calc.wf2_result` |
| `sql/repeatable/R__12_mis_wf2_procs.sql` | `mis.usp_wf2_open / _stage_cells / _build_lines / _classify / _reconcile / _finish` |
| `n8n/build_mis_wf2.py` | deterministic generator (13 nodes, same uuid5 convention as WF-1, own namespace) |
| `n8n/workflows/MIS-WF-2 - TB Current Month.json` | the generated export |
| `tests/live_n8n/mis_wf2_live.py` | live driver (`status`/`import`/`run`), scoped only to this workflow + its own temporary harness |
| `tests/test_mis_wf2_tbcm.py` | 35 offline oracle tests |
| `tests/test_mis_wf2_workflow_static.py` | 33 offline n8n-JSON static tests |

**WF-2 does not implement** (unchanged from the executed Google WF-2's own stated scope,
`02-wf2-design.md` Sec.1): `Current month PL` function split, `Mapping` pivots, `PL`/`BS`/`PL
INR`/`PL USD`, FX, MTD, budget variance, plant-wise anything, HO manpower allocation, LLM
classification. No LLM arithmetic. Never creates a workbook (TB Current month is an intermediate
fact table, not one of the 8 customer-facing tabs).

### 3.1 Node architecture (13 nodes, matching WF-1's budget and conventions exactly)

```
When Executed by WF-6 / Manual Trigger ─┬─> Load WF-2 Config ─> Get Input Metadata
                                         │
                      ─> Create Run + Open WF-2 ─> Submission Accepted? ─┬─> Read Input Workbook
                                                                         └─> (fail) Record WF-2 Failure
       ─> Parse RAW TB (shared builder) ─> Stage Cells ─> Validation Passed? ─┬─> Build + Classify
                                                                               │   + Reconcile + Finish
                                                                               └─> (fail) Record WF-2 Failure
                                                                                          ─> Stop: WF-2 failed
```

`Parse RAW TB (shared builder)` calls the EXISTING `mis_wf1_inputs` phase — no new, permanent
builder phase was created for WF-2, per the directive. `Stage Cells` filters the response to
`RAW_TB` cells only (the same response also carries `BUDGET` cells, which are WF-1's concern) and
has deliberately no trailing `SELECT`: the validation gate reads `validation_ok` directly off the
builder's own HTTP response node, not off `Stage Cells`' output, so no SQL result-set is needed at
that step at all.

### 3.2 Business rules, precisely

- **Nature / GL class:** the executed rule, unchanged — `gl < 2999999 -> BS, else PL`.
- **Dedup:** one row per distinct GL; first occurrence (by row order) wins; every later occurrence
  of the same GL is a non-blocking `WF2_DUPLICATE_GL` finding (WARN), matching the executed Google
  WF-2's own "first occurrence used" rule (table 9 row C of `02-wf2-design.md`).
- **Fractional GL:** flagged (`WF2_FRACTIONAL_GL`, BLOCKING) and **excluded** — never silently
  truncated to an integer GL. (Observation, not a change: WF-1's own `usp_wf1_build_lines` casts a
  GL straight to `int` with no fractional check; this is disclosed here, not fixed there, per the
  instruction to preserve WF-1's validated behaviour unchanged.)
- **Reconciliation:** `company_total = balance_carryforward + debit - credit`; `unit_total = SUM`(the
  15 profit-centre columns); `variance = unit_total - company_total` for PL rows (`0` for BS rows,
  matching the workbook's own `IF($B="BS",0,...)` formula); judged against the **same central INR
  100 policy** WF-1 uses (`mis.usp_resolve_tolerance @scope='WF-2'`, which falls through to the
  `'ALL'` row — no new threshold).
- **Classification:** dual-authority, never merged (Sec.2).
- **GL 3104000:** the executed workflow's named, uncontested explicit check (`Sales` / `Other
  Operational Income Toll`), confirmed by **at least one** authority — never requiring the still-
  disputed pair to agree on this one GL to pass it.
- **Status gate:** `FAIL` on any unmapped PL GL, any reconciliation breach, any fractional GL, or
  GL 3104000 present-but-wrong; `WARN` (never escalated to FAIL) on a duplicate GL or an authority
  disagreement with no FAIL condition present; `PASS` otherwise.

---

## 4. A deliberate simplification, disclosed

WF-2's structural gate (`Validation Passed?`) is the SAME 15-check gate WF-1 already enforces
(reused via the shared builder route), which also covers the Budget sheet — a sheet WF-2 has no
business interest in at all. A Budget-only structural defect would therefore currently stop WF-2
too, even though WF-2 never reads the Budget sheet. This is accepted rather than engineered around,
for two reasons: (1) the real input is known clean on both sheets (WF-1's live PASS already proved
this), and (2) a workbook that fails ANY structural check is reasonably distrusted wholesale rather
than selectively — but it is recorded here as a known coupling, not hidden.

`coa_only_pl_gl_count` (a GL present in a classification authority but absent from this period's
RAW TB — informational only in the executed Google WF-2, never blocking) is **not** computed here.
It adds no correctness value (the field is explicitly non-blocking in the executed contract) and
computing it against TWO authorities would require deciding which authority's full roster to count
against — exactly the question this phase declines to pre-empt. Omitted, not defective.

---

## 5. Offline test evidence

| Suite | Result |
|---|---|
| `tests/test_mis_wf2_tbcm.py` | **35 passed** — gl_class boundary, dedup (first-occurrence-wins + a clean set), fractional GL (flagged, excluded, never conflated with its integer part), empty input, reconciliation (zero / under / at-the-100-boundary / just-over / negative-at-boundary / negative-over / BS-excluded), classification (agree / disagree / one-authority-only / unmapped-by-both / BS-always-BS_NOT_IN_COA), GL 3104000 (ok / fails / absent-is-informational), overall gate (PASS / FAIL-unmapped / FAIL-recon / FAIL-fractional / WARN-duplicate / WARN-disagreement / FAIL-takes-priority-over-WARN), and the real input's line/BS/PL counts (386/213/173, matching WF-1's verified expectation exactly) |
| `tests/test_mis_wf2_workflow_static.py` | **33 passed** — structure, reachability, credentials, no secrets, host allowlist (Docker names only), WF-0/WF-1/Inventory independence (while confirming the deliberate builder-phase reuse is still present), no Code nodes, no duplicated business arithmetic, SQL-proc allowlist, quote-escaping, provenance-before-open, lineage fields, fail-closed routing on every fallible node and both gates, `isExecuted`-guarded failure recorder, terminal-state protection, deterministic generator, distinct UUID namespace from WF-1 |
| `tests/test_sql_objects_static.py` | **7 passed** (generic; V0015/R__12 auto-covered: schema placement, forbidden statements, every `@run_id` procedure THROWs on an unknown run) |
| Full offline suite | **1,024 passed, 7 skipped, 1 xfailed, 0 failed** (baseline 952 + 35 + 33 + 4; no regression) |

A genuine bug was caught and fixed during this offline pass, before any SQL ever ran: `R__12`
originally reused two adjacent string literals with no `+` between them inside a `CONCAT(...)` call
(T-SQL does not auto-concatenate adjacent literals) and `CAST(EXISTS(...) AS bit)` (`EXISTS` is a
predicate, not a castable expression) — both caught by actually applying the migration, not by
static review; both fixed before the SQL smoke test below ran.

---

## 6. SQL-level smoke test (direct, before n8n)

Run manually against the real input (same cells the builder already proved clean for WF-1),
independent of any n8n layer:

```
run_id = MED-MIS-20261026-160112-ca5d1e
status = WARN · unmapped_pl_gl_count = 0 · recon_breach_count = 0 · fractional_gl_count = 0
duplicate_gl_count = 0 · authority_disagreement_count = 40 · gl_3104000_ok = 1
raw_tb_gl_count = 386 · bs_gl_count = 213 · pl_gl_count = 173 · worst_abs_variance_inr = 0.0000
business_validated = 1
```

Retry/idempotency confirmed: re-running `mis.usp_wf2_open` against the same, now-terminal `run_id`
returns `open_action = ALREADY_COMPLETED`, `status = WARN` — no rework, no duplicate rows.

---

## 7. LIVE n8n execution — PASSED on the first attempt

Unlike WF-1 (which needed five attempts to find three real infrastructure/code defects live — all
disclosed in `CLAUDE.md` Sec.5.2), WF-2 incorporated every one of those fixes from the start
(Docker-network hostnames, single-result-set discipline per SQL node, `'true'`-not-`'1'` boolean
comparison, `isExecuted`-guarded failure recorder, the `EXECUTE`-only-safe classification query) and
**passed its first live execution**:

| Field | Value |
|---|---|
| n8n workflow id | `FEqOXBkCFOgbdfHu` |
| n8n execution id | `10798` |
| run_id | `MED-MIS-20261026-160807-667f4b` |
| HTTP | 200, 3.7 s |
| Every node | `success`, exactly one item through each step |

**Independently re-verified from SQL** (not inferred from n8n's own success signal):

| Field | Value |
|---|---|
| `status` | `WARN` |
| `source_kind` / `source_sha256` | `CLIENT_WORKBOOK` / matches the owner file exactly |
| `raw_tb_gl_count` / `bs_gl_count` / `pl_gl_count` | 386 / 213 / 173 |
| `duplicate_gl_count` / `fractional_gl_count` / `unmapped_pl_gl_count` | 0 / 0 / 0 |
| `authority_disagreement_count` | 40 (OQ-P2-01 — expected, non-blocking, surfaced not hidden) |
| `recon_breach_count` / `worst_abs_variance_inr` | 0 / 0.0000 |
| `gl_3104000_present` / `_ok` | True / True |
| `business_validated` | 1 |

Evidence file: `test-output/evidence/mis_wf2_live/live_wf2_20261026T1.json`. WF-2 was restored to
`active = false` after the run, same terminal-state discipline as WF-1.

---

## 8. Open items / next action

1. **OQ-P2-01** (Sec.2) remains an owner/Finance decision — WF-2's technical gate does not need it,
   WF-3/WF-4's report content does.
2. **OQ-P2-02** (the five "dormant" units) is unaffected by WF-2 — it governs the function split,
   which WF-2 does not implement.
3. **WF-3** is the next concrete action once OQ-P2-01 is ruled on, or can begin its own offline-first
   scaffolding against the executed `WF-3 - Mapping + Currency + Budget Ingestion` definition now,
   with its own classification kept provisional/dual exactly as WF-2's is, per Sec.2.4.
4. Nothing was committed or pushed. WF-1 and WF-0.1/WF-0.2 were not modified.
