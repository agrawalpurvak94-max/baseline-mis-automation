# 08 — Open Dependencies and Approval Gates

Nothing here is resolved by assumption. "Blocks" names the first gate/backlog item that cannot pass without the answer. Existing IDs refer to `On-Prem MIS/09_OPEN_QUESTIONS_AND_BLOCKERS.md`; new IDs introduced by this blueprint are marked **NEW**.

## 0. Status after the owner's Gate 1/2 approval (2026-10-21)
**Closed by the owner's decisions:** OQ-T-1 tolerance → **INR 100**; OQ-X-1 pivots → **native required**; OQ-S-2 deliverable → **8-tab CLIENT + separate AUDIT workbook**; DD-3 / OQ-W0-3 → **WF-0.2 output = WF-1 RAW TB**; OQ-X-5 (sheet name) → **superseded** by the naming convention `MIS Report For "Month-Year"`; D-1 → **narrowed** (format/values preserved; only the run-gating severity remains).
**Opened by this revision (file 10 §8):** **OQ-W-1** which 8 tabs · **OQ-W-2** scope of the naming convention (September = 31 chars, no spare) · **OQ-W-3** audit-workbook content · **OQ-W-4** formula traceability across the two workbooks (file 05 §3A.3) · **OQ-P-1** `GETPIVOTDATA` vs SUMIFS read-out · **OQ-V-1** 0.05–0.06 lakh residual Client Trial-4 vs POC export · **OQ-V-2** no non-scaled second period · **OQ-V-3** Trial-4 pivot-cache freshness.
Rows below keep their original text; where marked **CLOSED/SUPERSEDED** the status above governs.

## 0a. Gate 3 preparation update (2026-10-21, files 11–13)
**New approvals requested (A-1…A-9, file 11 §7):** eight worksheet names (P-A) · trailing-space preservation · `MIS Report For "Month-Year"` as **filename** convention with quote handling (a literal `"` is illegal in Windows file names — tested) · audit workbook contents · read-out family + Option B for OQ-W-4 · Nature policy `NATURE-1` (+ approver) · residual treatment · **test environment (A-7)** · spike authorisations (A-8).
**New open business/technical questions (file 12 §6):** OQ-V-4 dormant-unit balances in the function split (client includes 1120/1150/1460/1715/1799 in Manufacturing) · OQ-V-5 precision of disclosed parameters (exact vs rounded) · OQ-V-6 unexplained ₹12,480 extra deduction in the POC `PL INR` Admin Overheads fold (the only unexplained amount of the PBT/PAT gap) · OQ-V-7 freight/palletisation and below-EBITDA function-split differences. **Updated:** OQ-V-1 (PBT/PAT gap is 0.0470 lakh; Total Expenses 0.0552), OQ-V-3 (one of six `Mapping ` pivots verified current).
**Gate 3 status: NOT STARTED** — blocked on A-1…A-6 and the environment (A-7); this workstation lacks SQL Server (file 13 §1.2).

## 1. Decisions required from the owner / Finance / client

| ID | Question | Why it matters | Options / blueprint default | Blocks | Who |
|---|---|---|---|---|---|
| **OQ-T-1 — CLOSED (INR 100, owner 2026-10-21; named Finance approver still to be recorded in `ref.tolerance_policy`)** | ~~Reconciliation tolerance: ₹100 everywhere (A), ₹1,000 for WF-4/5 + ₹100 WF-0/2 (B), or report both and gate on one parameter (C)~~ | confirmed rule is ₹100 but WF-4/5/6 code uses 0.01 lakh = ₹1,000; **no outcome flipped in the one retained run** (M1_02 §3) | blueprint builds a policy table + both-threshold reporting (C) so any answer is configuration; **PRODUCTION refuses WF-4/5 until a policy row is active** | Gate 1 (policy) / B-12 | Finance (M1_02 drafted, not sent) |
| **OQ-D1-1 (NARROWED)** | Owner decided: preserve expected client report format and values, no unapproved classification/presentation/value change. **Remaining approval:** should a supplied-vs-derived Nature mismatch **block a production run** (architecture/legacy reading) or be **recorded and continue** (observed `run_wf0_2` behaviour)? Report content is identical either way | doc-vs-code discrepancy D-1 | parameter `nature_mismatch_severity`, **unset until answered** (NC-31) | Gate 3 start (needed to freeze WF-0 contract) | Finance + owner |
| OQ-S-1 | Are `PL USD`, `BS PL format`, `Plant wise Exp`, MIS BS in scope? | never built in Google | out of scope unless approved | Gate 1 | owner/client |
| OQ-S-2 — CLOSED | Deliverable = 8-tab CLIENT + separate AUDIT workbook (composition: OQ-W-1/OQ-W-3) | — | — | — | owner |
| **OQ-W-1 NEW** | Exactly which 8 tabs form the client workbook (file 10 §8) | workbook contract, template, WF-6 contract, pivot set | none chosen | **Gate 3 spike specification** | owner/Finance |
| **OQ-W-2 NEW** | To what does `MIS Report For "Month-Year"` apply (one tab? the workbook? a prefix)? Max length at September = 31 | tab names, formulas, pivot sources | none chosen | Gate 3 (CT-4) | owner/Finance |
| **OQ-W-3 NEW** | Audit workbook content/purpose acceptance (no client layout precedent) | file 05 §3A | candidate list in 05 | Gate 4 slice | Finance controller / audit |
| **OQ-W-4 NEW** | Formula traceability across the two workbooks: A) live upstream chain inside client workbook, B) SQL-sourced values + audit trace, C) hidden support tabs | pivot cache sources, formula-preservation scope | none chosen | **Gate 3 spike specification** | owner |
| **OQ-P-1 NEW** | Pivot read-out: reproduce client `GETPIVOTDATA` (parity; pivot-state critical) or SUMIFS + independent pivot reconciliation | calculation chain, CT-2/CT-6 | none chosen | Gate 3 | owner/Finance + developer |
| **OQ-V-1 NEW** | Which figure is accepted for PBT/PAT/Total Expenses (Client Trial-4 vs POC export; Δ 0.05–0.06 lakh, 8 of 11 lines agree) and why they differ | golden numeric baseline | none | Gate 5 (not Gate 3) | Finance + developer |
| **OQ-V-2 NEW** | Is a non-scaled, different-period real data set available? (Trial-2/3/4 = one period at ÷2/÷5/÷7) | golden set; INR 100 evidence | none | Gate 5 | owner/Finance |
| **OQ-V-3 NEW** | Are Client Trial-4's pivot caches consistent with its data? (caches dated 2026-09-01, file saved 2026-09-18) | use of Trial-4 as numeric reference | none | Gate 5; read-only follow-up B-05b | developer |
| **OQ-S-3 NEW** | Should a FAIL run produce a labelled diagnostic workbook for Finance (not in `PUBLISHED/`)? | usability vs risk of misuse | default: diagnostic kept in `RUNS/` only | Gate 2 | Finance |
| OQ-X-1 — CLOSED | **Native Excel PivotTables required** (owner 2026-10-21); no static/values-only substitute | builder engine → CT-5/6/11 prove feasibility | — | — | owner |
| OQ-X-5 — SUPERSEDED | (33-char name) replaced by the approved naming convention and OQ-W-2; Excel limit verified 31 (file 05 §3.2); the Google export truncated the name | — | — | — | — |
| OQ-X-2/-3 | Cached values required? Whole-column refs vs bounded ranges? | engine, performance | default: formulas kept as Google; cached values required if engine can save | Gate 3 | developer + Finance |
| OQ-T-3 | Keep/drop `TB Current month` AA/AB/AC | WF-2 invention (D-064c) | carry as informational until decided | Gate 1 | Finance |
| OQ-T-4 / D-4 | Live Reference PL/BS vs COA divergences (40 vs 0) | mapping parity | record measured count per pinned version | B-08 | Finance |
| OQ-T-5 | Numeric parity tolerance and rounding mode | T1 criterion | file 02 §B | Gate 1 | developer |
| OQ-B-7 / OBR-7 | Source of prior-period YTD for MTD (MTD blank in POC) | whether SQL must persist prior periods | MTD stays blank | Gate 1 | Finance |
| OQ-B-1…-22 | open business rules (manpower ±1010 L, Sales Promotion IC, export reallocation, asset-sale reclass, plant columns, function reclass OBR-10/11, per-plant COGS, constants, CO column, CCPC, hedging…) | disclosed, **not applied**; become `ref.poc_parameter` / review rows | unchanged from POC | sign-off at Gate 5 | CFO/Finance |
| OQ-B-22 | PAT the client accepts after D-082 | parity reference | not recorded | Gate 5 | Finance |
| OQ-T-6 | Trial-4 `Direct Sales USD` = −2,159.58 under overrides: expected? | golden-case plausibility | reproduce, flag | Gate 5 | Finance |
| DD-3 — CONFIRMED | WF-0.2 output *is* the RAW TB consumed by WF-1 (owner 2026-10-21) | removes re-upload | conformance tested at T6 | — | — |
| OQ-O-1…-5 | operator/approver roles, trigger model, notification, duplicate-run policy, retention/RPO/RTO | operations | defaults in file 06/04 | Gate 2/5 | Finance + IT |
| OQ-R-1 | How the Reference PL/BS mapping is maintained/approved outside Google (format, versioning, approver) | OPMIS-WF-R | version+hash+approver in `ref` | Gate 1 | Finance |
| OQ-F-2 | SAP export format, column stability, producer | loader | format-agnostic loader + SQL contract | Gate 3 | Finance + SAP admin |

## 2. Environment and access dependencies (M1_01; request drafted, **not sent**)
| ID | Needed | Status |
|---|---|---|
| AD-1 | SQL Server version/edition/collation/auth; dev/test instance; DBA process | unknown [M] |
| AD-2 | File-share location/permissions or file-service front-end; OneDrive-synced folders accepted as storage | unknown paths [M]; storage choice accepted |
| AD-3 | n8n version, hosting, DB, retention, workflow **version history**, DB backup of 2026-09-08 (Trial-4 executions), error-workflow capability | API read-only access granted 2026-10-21; admin items pending |
| AD-4/5 | builder host OS, Excel licence/version, service accounts | unknown [M] |
| AD-6 | read-only export of remaining Google assets (Trial outputs, `MIS Run Registry`, Reference mapping, input sheets) before any decommissioning | pending owner |
| AD-7 | SAP export producers for test files | pending |
| AD-8 | internal CA/TLS between n8n, builder, SQL, file server | pending |

## 3. Evidence gaps that limit certainty
- Deployed vs repo code: WF-3/4/6 = generator outputs, WF-1/2 = frozen/locked exports, WF-5 note text older, WF-0.x env ids (OQ-T-7); no n8n version history via the public API.
- WF-6 run 10110 root cause: hypothesis H1 (multi-range read) **unverified** — needs the admin UI view of `Read Final Controls` output or an authorised diagnostic (not run).
- Oracle-vs-Trial-4 version skew (M0-7) not done; Code-node-vs-oracle diff (M0-5) not done (≈ 706 KB JS) — **B-02/B-03** before Gate 3.
- Cell-level style extraction (M0-4) not done — formats/widths in the contract are provisional.
- "My Sub-Workflow 1" (`Sxr1FmfkrMhLC3OJ`) relation to MIS unknown; not exported.
- Earlier trial executions (before 2026-10-14) unrecoverable unless the admin has backups.

## 4. Approvals pending from earlier steps (not actioned; need explicit authorisation)
1. Git commit/tag of the workspace (nothing committed; repo has no remote; all MIS work uncommitted — the zip snapshot is a stop-gap). 2. Export of "My Sub-Workflow 1". 3. Sending M1_01 (admin/IT) — **M1_02 (Finance tolerance) is superseded by the INR 100 decision and need not be sent** (a short note recording the Finance approver is enough). 4. Copying the Trial-4 export into a restricted evidence store (the owner has accepted personal OneDrive; this is optional). 5. Whether to treat/correct the Google WF-6 FAIL baseline (not corrected; reference preserved). 6. H1 verification.

## 5. Approval gates and exit criteria
| Gate | Entry | Exit criteria (all required) | Approver |
|---|---|---|---|
| **1 — Mapping approval** | this blueprint (files 01–02, 08) delivered | (a) workflow→target mapping approved; (b) rule traceability accepted incl. D-1…D-7 resolutions or parameterisation; (c) OQ-T-1 policy path chosen (A/B/C); (d) OQ-D1-1, OQ-S-1, OQ-S-2, OQ-X-1, OQ-X-5, DD-3 answered; (e) F-1…F-9 accepted as "do not carry over" | owner + Finance |
| **2 — Design approval** | Gate 1 passed; files 03–07, 09 delivered | SQL contract, workflow graph incl. fail-closed controls, builder contract, file design, acceptance matrix approved; security model approved; precision contract (OQ-T-5) fixed | owner (+ IT for security) |
| **3 — Technical proof** | Gate 2 passed; environment facts obtained (AD-1…AD-8) | CT-1…CT-10 pass on the actual host; SQL connectivity/permissions proven; n8n executes the thin pattern (call a proc, gate, call builder); compatibility of storage (incl. sync client) shown; golden case G-2 validated or re-baselined (M0-7); Code-node/oracle diff complete | developer + IT; owner accepts |
| **4 — Incremental implementation** | Gate 3 passed | each slice (run/ref → WF-0 → WF-1/2 → WF-3 → WF-4 → WF-5 → builder → WF-6 controls) passes T1–T5 and is approved **before the next starts**; changes to approved contracts versioned | owner per slice |
| **5 — Parallel validation** | Gate 4 passed | N periods run old vs new (default 5 per the trial plan) with parity report (both tolerances), negative-control suite green, security/recovery tests passed, Finance sign-off on open business rules shown as disclosed; separate **cut-over decision** | CFO/Finance + owner |
**Current position:** Gates 1 and 2 **approved by the owner with conditions (2026-10-21)**; no later gate work has started.

## 6. Do Gates 1 and 2 meet their exit criteria? (assessment, revision 2)
**Gate 1 — Mapping approval**
| Criterion | Status |
|---|---|
| (a) workflow→target mapping approved | **MET** (owner approval; files 01 revised for the two-workbook model) |
| (b) rule traceability accepted incl. D-1…D-7 | **MET WITH ONE OPEN APPROVAL** — D-1 narrowed to the run-gating severity (OQ-D1-1); D-8…D-11 added and carried as open items |
| (c) tolerance path | **MET** — INR 100 approved; named Finance approver for the policy row still to be recorded |
| (d) OQ-D1-1, OQ-S-1, OQ-S-2, OQ-X-1, OQ-X-5, DD-3 answered | OQ-S-2, OQ-X-1, DD-3 **answered**; OQ-X-5 **superseded**; **OQ-D1-1 partly answered**; **OQ-S-1 (scope of `PL USD`/`BS PL format`/`Plant wise Exp`/MIS BS) NOT answered** — subsumed by **OQ-W-1** |
| (e) F-1…F-9 accepted as do-not-carry-over | **MET** (consistent with the owner's control requirements §F) |
**Gate 1 verdict: met in substance; two items must be closed before the Gate 3 spike specification can be fixed — OQ-W-1 (the 8 tabs, which also settles OQ-S-1) and OQ-D1-1 (gating severity).**
**Gate 2 — Design approval**
| Criterion | Status |
|---|---|
| SQL contract, workflow graph incl. fail-closed controls | **MET** (files 03/04 revised: INR 100 policy, paired deliverables, pivot manifest) |
| Builder contract, file design, acceptance matrix | **MET as design**; contain **explicit undecided items by owner instruction** (no engine selected; Excel-native automation determined by evidence at Gate 3) |
| Security model approved | **NOT YET** — needs IT facts (AD-1…AD-8) |
| Precision contract fixed (OQ-T-5) | **NOT YET** — proposed in file 02 §B; INR 100 on exact values added; developer/Finance confirmation pending |
**Gate 2 verdict: design approved by the owner; the security model and precision contract are open items that must be closed at or before Gate 3 (they do not alter any approved decision).**
Not claimed anywhere: that INR 100 has been validated across multiple periods; that the client Trial-4 or the POC export is numerically authoritative; that a builder engine is suitable.

## 7. Exact approval required before Gate 3 (technical proof) may begin
Gate 3 is **not authorised** by the 2026-10-21 message (it forbids test execution and implementation). To begin it, the owner must give an explicit written authorisation that:
1. **Names the environment** in which spikes may run (builder host, SQL Server dev/test instance, n8n instance, file location) — currently unknown (AD-1…AD-5);
2. **Authorises, with limits,** the actions the spikes need: creating throw-away workbooks and pivot parts from **synthetic data** in an isolated folder; installing/using candidate engines on a non-production host; starting a non-production Excel instance if the Excel route is to be tested (CT-11); running the Python oracles **read-only on copies** if M0-7 skew check (B-04) is wanted;
3. **Fixes the prerequisites that shape the spikes:** answers to **OQ-W-1** (the 8 tabs), **OQ-W-2** (naming scope), **OQ-W-4** (cross-workbook traceability option), **OQ-P-1** (`GETPIVOTDATA` vs SUMIFS) and **OQ-D1-1** (gating severity); names the Finance approver for the INR 100 policy row;
4. **States the data rule** for the spikes (synthetic only; no client financial data copied to new locations; client workbooks stay read-only in place);
5. Confirms that Google workflows remain untouched and no production workflow is executed.
Until then: no SQL, n8n workflows, builder code, test runs or live executions.
