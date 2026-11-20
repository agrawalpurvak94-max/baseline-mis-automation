# MIS implementation plan v1 — for owner review (nothing built yet)

**Date:** 2026-10-23 · **Scope:** OPMIS WF-0.1, WF-0.2, WF-1 … WF-6 on `MedreichMIS_Dev` · **Status:** PLAN ONLY. No business table, procedure, workflow or loader has been created. Written for the project owner.
**Basis (all read, MIS repo only):** `docs/design/00…10`, `docs/decision-log.md` (DL-001…026), `docs/open-questions.md` (Q-001…034), `docs/requirements-register.md`. The Python oracles (`phase1/wf*_logic.py`) and their tests live in the **parent** repo, read-only; this repo has no copy of them. Nothing from the Inventory Automation project is used.

## 1. Where the project actually stands (facts that shape the plan)
| Fact | Source | Consequence |
|---|---|---|
| `MedreichMIS_Dev` exists, empty; `mis_dev_app` connects, is `db_owner` (can CREATE TABLE/VIEW/PROCEDURE) | live checks 2026-10-23 | development can proceed, but this is **wider** than the Q-027/DL-021 design (`mis_claude_dev`, separate `dev` schema + owner promotion). See decision R-1 |
| `mis_n8n_app` is **not verified to exist**; creating a login is a server-level, owner-run action | DL-017/019, Q-011 | the runtime login and its grants are drafted as an owner-run script only; never created by me |
| **No MIS n8n instance.** The shared n8n is not isolated (blocker **B-N8N-1**, Q-028, DL-022) | DL-022 | workflow JSON can be authored and tested **statically**; live n8n execution is blocked until the separate MIS n8n (A1) or an explicit A0 exception |
| Gate 3 (technical proof) was **never authorised**; backlog 09 says no implementation before Gate 3/4 | 08 §7, 09 | I treat your message as the owner's start of **Gate 4 slice work for F0 → WF-0.1 → WF-0.2 only**; builder spikes (CT-*) and the security model remain unproven (see §6) |
| `MedreichMIS_Dev` is **synthetic-data-only** while the dev identity exists | Q-030, DL-021 | the live 35,792-row FBL3N case (G-1) cannot be loaded; all SQL tests use synthetic fixtures |
| SQL client = host-side `System.Data.SqlClient` via PowerShell only (no sqlcmd/ODBC/pyodbc) | Q-011, Q-018 | SQL tests run through a PowerShell harness; pytest cannot run SQL (isolation test bans subprocess) so it verifies **hash-pinned recorded evidence**, as for the runner |
| Rounding contract (Q-001) and tolerance level (Q-003), Nature-mismatch severity (Q-004/OQ-D1-1), SAP export format (OQ-F-2) are **open** | open-questions | proposed defaults below; each is a parameter/ref row, never a constant |

## 2. Dependency graph (target; names per `docs/design/04`)
```
F0 foundation ──► WF-0.1 ──► WF-0.2 ──► WF-1 ──► WF-2 ──► WF-3 ──► WF-4 ──► WF-5 ─┐
 (schemas, run/ctl/ref,    SAP clean   RAW TB    input     TB Cur.   mapping   reporting  plant    │
  migrations, harness)     +aggregate  enrich+   register  Month     FX,budget (CMPL,PL   (R1–R6)   │
                                       recon     +validate COA,review          INR,recon)          │
            WF-R reference load (COA, PL/BS mapping, FX, policies) ──► (needed by WF-3) ◄───────────┤
            Builder service (CLIENT+AUDIT workbooks, native pivots) ──► (needed by WF-4/5 sheets, WF-6)
                                                                                                    ▼
                                                              WF-6 orchestrator + fail-closed controls (+WF-99 error)
```
- **Hard data dependencies:** 0.1→0.2 (aggregates) · 0.2→1/2 (`calc.raw_tb_enriched` *is* the RAW TB, DL-004) · 3→4 (`op_main`/`op_mapping`, FX, budget) · 2→4 (unit split) · 4→5 (`Current Month PL`) · all→6.
- **Not in your list but required:** F0 (before anything), WF-R (before WF-3), the **file loader** (before WF-0.1 can ingest), the **Excel Workbook Builder** (WF-1 staging, WF-4/5 tabs, WF-6 end-to-end validation), WF-99. They are scheduled below but are separate deliverables.
- **No parallelism between workflow slices** (Gate 4: each slice approved before the next starts). WF-R and Builder spikes may overlap WF-1/2 only after your approval.

## 3. Phase plan (each phase = document → review → build → test → evidence → approval)
| Phase | Content | Needs live SQL | Needs n8n | Needs Excel |
|---|---|---|---|---|
| **P0 (this)** | plan review; decisions R-1…R-8 | no | no | no |
| **F0** | migration runner (numbered, hash-journalled, idempotent), schemas `ref run stg calc ctl out mis`, `run.run/run_step/run_input_file/run_event`, `ctl.finding`, `ref.tolerance_policy/parameter/reporting_period`, `usp_run_create/register_file/set_state/validate_parameters`, test harness | yes (T2) | no | no |
| **WF-0.1** | §4 | yes (T0,T1,T2,T5) | static only (T3) | no |
| **WF-0.2** | `stg.raw_tb_line`, `calc.raw_tb_enriched` (long form, blank≠0), K/M/AC, ₹100 recon, release gate; Nature severity parameter (OQ-D1-1) | yes | static | no |
| **WF-1** | input registration/immutability (hash before/after), RAW TB + Budget structure validation; **staging of workbooks is a Builder step, deferred** | yes | static | later |
| **WF-2** | TB Current Month, COA join (299 rows byte-equal), per-GL recon, review; AA:AC decision OQ-T-3 | yes | static | no |
| **WF-R + WF-3** | `ref` loaders (COA, PL/BS, exclusions, FX, policies), exclusion, mapping, FX, budget | yes | static | no |
| **Builder core** | separate contract (05); CT-* spikes need a Gate 3 authorisation | no | no | **yes** |
| **WF-4 / WF-5** | facts, CMPL, PL INR, 4-level budget recon, plant tables R1–R6 (SQL); native pivots via Builder | yes | static | yes (pivots) |
| **WF-6 (+WF-99)** | `usp_run_collect_controls`/`decide`/ledger/registry, fail-closed controls, negative-control suite NC-01…22 | yes | static; live blocked by B-N8N-1 | yes (error scan of 8+ tabs) |

**Per-phase documentation (written and reviewed *before* the phase builds):** inputs · outputs · SQL objects (DDL listing) · n8n changes · validation rules (BR-ids) · error handling (findings codes, states) · acceptance tests (named, with layer T0–T6 and run/NOT_RUN status). Location: `docs/implementation/phase-<id>.md`.

## 4. WF-0.1 — exact first deliverables (in order; each stops for review)
Source rules: BR-01…06, BR-12, BR-14 (`02`), oracle `run_wf0_1` and helpers (`clean_sap_rows`, `validate_fbl3n_input`, `validate_ke5z_input`, `aggregate_*`, `resolve_source_selection`, `validate_run_context`).
1. **Phase docs** `phase-F0.md`, `phase-WF01.md` (spec per §3 template, DDL listing, finding-code table copied verbatim from the oracle, acceptance-test list).
2. **F0 migrations** `sql/migrations/0001…` + `sql/migrate/Invoke-MisMigrate.ps1` (reads `secrets/mis_dev_app.connection.txt`; never prints the secret; refuses a changed already-applied migration; evidence in a new folder). Static lint tests first (no secrets, no `DROP`/`ALTER` outside migrations, no `sa`, object names whitelisted).
3. **WF-0.1 objects:** `ref.approved_profit_centre` (15, ordered), `ref.ke5z_gl_route` (versioned; GL list from `config/wf0-raw-tb-config.json`), `stg.sap_fbl3n_line`, `stg.sap_ke5z_line` (row identity `source_row`, raw text + typed parse + `row_class`), `calc.sap_aggregate`, `calc.sap_source_selection`; scalar functions for GL plausibility, profit-centre normalisation, SAP date, number parse; `usp_wf01_load_*`, `_validate`, `_aggregate`, `_select_source`, `_finish` (fixed result set `status, proceed, blocking_count, info_count, rows_in, rows_out, message`).
4. **File loader** `Load-SapExport.ps1` (SqlBulkCopy; asserts `rows_read == rows_in_file`, else `OPMIS_STG_COUNT_MISMATCH`). Starts with CSV/xlsx synthetic fixtures; production format = OQ-F-2.
5. **Equivalence harness (T1):** fixture → oracle JSON (Python, parent repo imported read-only by path, **no copy**) vs SQL result dump; compare finding `code+severity+row`, aggregates within 0.0005 INR; **shuffle-invariance** (BR-14); synthetic 7401000 routing cases.
6. **OPMIS-WF-0.1 workflow JSON** (thin: trigger → call procedures → IF `proceed` → return), static T3 tests (no Code-node arithmetic, no secrets, credentials by name only).
7. **Negative controls (T5):** missing column, bad PC, non-numeric amount, count mismatch, wrong company code, absent authoritative source ⇒ `EXCEPTION_PENDING`; each must FAIL closed.

Acceptance for the slice: all T0/T1/T2/T5 cases green on `MedreichMIS_Dev` with recorded evidence; T3 green; items needing the live data set (G-1: 35,792 → 542) explicitly **NOT_RUN**.

## 5. Security and secrets (applies to every phase)
- Development uses `mis_dev_app` only; runtime is reserved for `mis_n8n_app`, which will have **EXECUTE on an explicit list of procedures only** (Q-034) and no table rights. Its creation/grants = owner-run script, drafted in F0, not executed by me.
- No password, token or connection string in source, logs, evidence or Git: credentials come from `repo/secrets/` (git-ignored) or n8n's credential store by name. Evidence and reports contain counts, hashes and run ids, not row-level financial data.
- No access to `MedreichInventoryDev`, its credentials, or the shared n8n. Every harness run records that the Inventory database was not referenced.
- All schema objects are created **only** through numbered migration files that you can review; no ad-hoc DDL.
- Nothing is committed or pushed without your approval.

## 6. Test inventory: what can run where
| Layer | Runs now offline (pytest) | Needs live SQL (`mis_dev_app`, harness) | Needs n8n | Needs Excel/Builder | Needs other |
|---|---|---|---|---|---|
| Static lint of SQL/PowerShell/JSON, secret scan | ✔ | | | | |
| Oracle runs on synthetic fixtures (Python) | ✔ | | | | parent repo read-only |
| T0 reference load, T1 equivalence, T2 procedure contract, T5 negative controls | verify recorded evidence only | ✔ | | | |
| T3 n8n structure (static JSON) | ✔ | | | | |
| n8n live execution, gating, error workflow | | | **✘ blocked (B-N8N-1)** | | |
| T4 builder V-01…13, CT-1…10, pivot refresh | | | | **✘ needs Gate 3 + supervised Excel** (7 tests already NOT_RUN) | |
| G-1/G-2 real-data cases, SAP production format, notifications | | | | | **✘ real data/OQ-F-2/OQ-O-3** |

## 7. Decisions I need from you before F0 starts
| ID | Decision | My recommendation |
|---|---|---|
| **R-1** | `mis_dev_app` is `db_owner` (wider than DL-021's `dev` schema + promotion). Accept for the synthetic dev database, with migrations-only DDL and a runtime login of EXEC-only? | Accept; record as a decision-log entry |
| **R-2** | Gate position: confirm this message starts **Gate 4 slices** for F0/WF-0.1/WF-0.2, with Gate 3 builder/pivot spikes still separately authorised, and that no n8n execution happens until B-N8N-1 is resolved | Confirm |
| **R-3** | Oracles: may the harness import `phase1/wf0_logic.py` (+tests' fixtures) from the parent repo **read-only by path**, without copying (Q-015-style approved-copy rule)? | Yes, read-only import |
| **R-4** | Precision (Q-001/OQ-T-5): `DECIMAL(19,6)` storage, decisions on exact values, 3-dp presentation, parity ≤ 0.0005 INR; half-case rounding pinned by fixture against the oracle | Adopt for WF-0; revisit for WF-3 USD |
| **R-5** | OQ-D1-1: Nature mismatch severity stored as `ref.parameter`, **unset ⇒ procedures refuse PRODUCTION mode**, TEST mode uses record-and-continue (oracle behaviour) | Adopt |
| **R-6** | SAP file format for the loader (OQ-F-2): build CSV + xlsx readers against synthetic fixtures first | Adopt |
| **R-7** | MIS n8n: authorise designing the separate MIS n8n (A1: own container/volume/key) as its own task before any live workflow run | Yes, separate task after WF-0.1 |
| **R-8** | Naming: use design names `OPMIS-WF-0.1 … 6, R, 99` (reconciles Q-014) | Adopt |

## 8. What I will not do until you approve this plan
Create any table/procedure/function/schema, migration runner, loader, harness or workflow JSON; run any SQL beyond read-only checks; touch the parent repo, Inventory, or the shared n8n; commit or push.
