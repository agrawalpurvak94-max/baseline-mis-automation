# Spike 1 — Synthetic Test Plan, Pass/Fail Criteria and Rollback Boundaries (shared instance)

**Date:** 2026-10-22 · **Status:** PLAN ONLY — nothing executed. Gate 1 = NO-GO · Q-011 = BLOCKED · Q-012 = NO-GO. Companion of `SPIKE1_SHARED_INSTANCE_PLAN.md` and `SQL_READONLY_ACCESS_PROTOCOL.md`.
**Question Spike 1 answers (and only this):** can SQL Server on the shared instance reproduce the four oracle behaviours (keyed aggregation, source selection, recon/tolerance, USD conversion) on synthetic data, with differences *classified* — without affecting Inventory and with fully reversible effects?
**Data:** synthetic fixtures only — `test-output\synthetic\spike1\fx_a_aggregation.json`, `fx_b_source_selection.json`, `fx_c_recon.json`, `fx_d_usd.json` + `manifest` (hashes of the oracle expected outputs: FX-A `d8e1e9e6cc321fdc`, FX-B `6049e5d2654f9434`, FX-C `c86bf96e825f44b5`, FX-D `a8e6d0f26aa2b3ad`). No real client data, no Inventory data.

## 1. Entry criteria (all required — otherwise stop)
E-1 approvals A-1…A-9 · E-2 memory gate (min Available ≥ 3,000 MB as written, or an explicit written owner decision changing it) · E-3 INSPECT_A baseline reviewed (A-02 mixed mode, A-07 = 0/0, A-10 ≥ 2 GB, A-04 no pressure, A-12 = 0) · E-4 DRAFT_01 + DRAFT_02 run by the owner/DBA with matching verification sets · E-5 INSPECT_B and INSPECT_C pass (isolation) · E-6 isolation baseline captured · E-7 fixture hashes re-verified against the manifest · E-8 no Excel job running.

## 2. Tests
Principal: `mis_spike_dev`, schema `spk` only. All objects are prefixed `SPIKE_`. Prototype T-SQL is written and reviewed at Gate 1 (not in B-4); its contract is below.

| ID | Test | Method | Pass criterion | Fail ⇒ |
|---|---|---|---|---|
| S1-01 | Connectivity & identity | INSPECT_B B-01/B-09 and C-01 | login as expected, not sysadmin/db_owner, `encrypt_option` TRUE | stop |
| S1-02 | Isolation | B-04, C-03; A-03 `cross db ownership chaining`=0; A-06/A-08/A-09/A-11/A-12 before-vs-after (excl. `mis_*`) | `inventory_db_access = 0`; comparison rule of protocol §6 holds | **immediate stop + rollback (L2→L1)**, notify owner |
| S1-03 | DDL confinement | C-02; then attempt `CREATE TABLE ref.SPIKE_x` and `CREATE TABLE dbo.SPIKE_x` as `mis_spike_dev` | both attempts fail with a permission error; creation in `spk` succeeds | stop; fix grants via owner |
| S1-04 | FX-A aggregation (keyed SUM, 3-dp rounding; D-095 not involved) | load 22 lines with `DECIMAL(38,6)` parameters; `SPIKE_aggregate` groups by (GL, profit centre), `ROUND(…,3)` | 10/10 groups present; no key merged across profit centres; sums equal oracle for all groups **except** the pre-registered half-cases (9300004/1170, 9300006/1510, 9300009/1900) which must differ **exactly as predicted** and be proven by exact `decimal` arithmetic (`ROUNDING_HALF_CASE`) | any other difference = `MISMATCH` |
| S1-05 | FX-B source selection | `SPIKE_select_source` per D-095 rules | records and finding codes/severities identical to the oracle for all cases (authoritative present/absent, FBL3N-expected, KE5Z-only) | `MISMATCH`/`MISSING` |
| S1-06 | FX-C recon & tolerance | `SPIKE_enrich_recon`: K, M, AC, tolerance 100 on the **unrounded** difference, blank vs zero, pending accept/reject | 12/12 statuses equal the oracle; 99.99 PASS; **100.00 PASS**; **100.0004 FAIL** (displayed AC 100.0); −100.00 PASS; BS row NOT_APPLICABLE; the no-aggregate row and the pending accepted/rejected rows take exactly the status recorded in the fixture's oracle expected output (not assumed here) | any status difference |
| S1-07 | FX-D USD conversion (`÷ 93.68`, 2-dp) | `SPIKE_usd` with `DECIMAL` | 14/14 equal oracle **except** the 3 pre-registered half-cases (94.1484, 250.594, 0.4684), classified `ROUNDING_HALF_CASE`; rate 0/NULL ⇒ the oracle's failure outcome | other differences |
| S1-08 | Determinism | run S1-04…07 twice, and once with input rows in reverse order | output hashes identical across runs and orders | non-determinism = fail |
| S1-09 | Atomicity | inject an error in the middle of a load inside `SET XACT_ABORT ON` | no partial rows remain; counts equal the pre-test state | fail |
| S1-10 | Resource footprint | owner-run A-04/A-05 before, at the end of S1-08, and after rollback; host Available RAM sampled every 15 s | host Available never < 700 MB; instance `physical_memory_in_use` growth < 300 MB (proposed, owner may set another); wall-clock for S1-04…08 < 10 min; `spk` data < 50 MB; no deadlock/blocking sustained in A-12 | stop; rollback; record |
| S1-11 | Secret hygiene | scan every evidence file and transcript for the secret file names' contents' patterns, `Password=`, `pwd`, `-P ` and for any value taken from the secret files | zero matches | stop; treat as incident (rotate/drop logins) |
| S1-12 | Rollback rehearsal | owner runs DRAFT_98; then C-04 and INSPECT_A | `spk` objects 0; `mis_spike_dev` absent; `MedreichMIS_Dev` marker and schemas intact; A-03/A-06/A-08/A-09/A-11/A-12 equal the P1 baseline (excl. time counters and the retained MIS objects) | fail ⇒ manual cleanup plan, owner review |

**Classification rule (unchanged from the Spike 1 assessment §4):** `EXACT` · `ROUNDING_HALF_CASE` (only where the Python float `round()` and the exact-decimal half-away-from-zero result differ and exact `decimal` arithmetic proves it) · `MISMATCH` · `MISSING`. Rounding behaviour is **not decided** here (Q-001): the spike reports, it does not force. A third behaviour (the deployed JavaScript Code nodes) is out of scope until backlog B-03.

## 3. Overall pass/fail
- **PASS (Spike 1 technical):** S1-01…S1-12 pass; zero `MISMATCH`/`MISSING`; every non-`EXACT` result is pre-registered and proven; evidence complete and hashed; isolation unchanged.
- **PASS WITH FINDINGS:** as PASS but with documented, non-blocking observations (e.g. TLS stance, `DENY VIEW ANY DATABASE` recommendation, memory delta higher than expected but under the abort limits).
- **FAIL:** any isolation failure, any unclassified difference, any non-reversible side effect, any credential exposure, any breach of the abort limits.
- A PASS **does not** approve production, does not decide rounding (Q-001), and does not lift any other gate.

## 4. Abort limits (during the run)
Immediate clean stop, then rollback L2 (and L1 if isolation failed) when: host Available RAM < 700 MB · instance reports memory pressure · blocked requests persist > 60 s · any isolation or permission deviation · unexpected error in the client · the owner or the Inventory team asks to stop · a credential appears anywhere it should not.

## 5. Rollback boundaries
| Level | State created | Rollback | Performed by | Leaves behind (not reversible) | Never touched |
|---|---|---|---|---|---|
| L0 | nothing (plans/files only) | none | — | — | — |
| L1 | `MedreichMIS_Dev` + marker, schemas `ref/run/stg/calc/ctl/out/mis`, role `mis_exec_role`, login/user `mis_n8n_dev` (DRAFT_01) | `DRAFT_99` (token-guarded; marker-checked; drops DB then login) | owner/DBA | SQL error-log lines and audit of the creation; database file growth already allocated in the volume; `msdb` backup history (if any) | any Inventory object, any instance setting |
| L2 | login/user `mis_spike_dev`, role `mis_spike_role`, schema `spk` (DRAFT_02) | `DRAFT_98` (drops spk objects, user, role, schema, login) | owner/DBA | same log lines; freed pages remain allocated inside the file | L1 objects; Inventory |
| L3 | synthetic rows/tables inside `spk` | covered by `DRAFT_98` (drops tables) or, mid-test, by transaction rollback | agent (mid-test) / owner | none after DRAFT_98 | — |
| L4 | host-side artefacts: secret files, DPAPI copy, evidence directories | secrets: delete only with the owner's instruction **after** L1/L2 logins are dropped (otherwise access is lost); evidence: **never deleted** (new directories only) | owner | evidence retained by design | — |
**Hard boundaries:** no rollback step touches `MedreichInventoryDev`, any Inventory login, `master`/`msdb` content other than the MIS login/database objects, instance configuration, Docker objects, volumes or n8n. No `prune`, no volume removal, no restore. If a rollback script fails closed (marker missing, login in a server role, objects remain in `spk`), the owner reviews manually — nothing is forced.
**Non-reversible side effects to accept in advance:** SQL error-log entries and (if enabled) login auditing; allocated file space; transaction-log growth; `msdb` history.

## 6. Evidence to be produced at execution time (new directory per phase)
Host memory sample files and the gate verdict · INSPECT_A outputs (P1, P2, P4-end, P5) · INSPECT_B/C outputs · fixture manifest verification · prototype T-SQL files (reviewed) with hashes · raw SQL outputs and comparator outputs (`EXACT/ROUNDING_HALF_CASE/MISMATCH/MISSING` per row) · run transcript (no secrets) · secret-scan result · rollback verification · a results summary (`SPIKE1_RESULTS.md`) stating exactly what ran, what passed, what failed and what was NOT_RUN.
