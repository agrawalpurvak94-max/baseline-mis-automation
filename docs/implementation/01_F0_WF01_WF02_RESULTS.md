# Foundation + WF-0.1 + WF-0.2 — implementation results (2026-10-23)

Supersedes the plan in `00_IMPLEMENTATION_PLAN.md` for these slices. Live evidence: `test-output/evidence/wf0_sql/20261023T082033/` (pointer: `tests/fixtures/wf0_sql_evidence.json`).

## Reused (authoritative, not re-derived)
| Asset | Path / id | Used for |
|---|---|---|
| WF-0 oracle | parent repo `phase1/wf0_logic.py` (read-only import by path, no bytecode written) | rules, finding codes/severities/rows/fields, aggregation, D-095 source selection, RAW TB join, reconciliation |
| WF-0 config | parent repo `config/wf0-raw-tb-config.json`, `config/project-config.json` | 14-GL KE5Z master, 15 profit centres, INR 100 tolerance, header aliases, rounding 3 dp |
| Deployed n8n definitions | parent repo `docs/n8n/WF-0.1 - SAP Input Processing.json` (10 nodes), `WF-0.2 - RAW TB Build, Reconciliation & Release.json` (14 nodes); snapshots `On-Prem MIS/M0-Baseline/snapshots/*` | node inventory; Code nodes replaced by SQL |
| Target design | `docs/design/01,03,04,07,09` | schemas, procedure contract, thin workflow pattern, test layers |

## Created in `MedreichMIS_Dev` (all by numbered migration, applied as `mis_dev_app`)
- Migrations `V0001…V0006` (schemas `ref run stg calc ctl out`; run lineage; findings/metrics; WF-0 reference data; WF-0.1 staging/calc; WF-0.2 tables) and repeatable `R__01…R__05` (helper functions, views, `mis.usp_run_*`, `mis.usp_wf01_*`, `mis.usp_wf02_*`). Journal: `ctl.schema_migration` (hash-checked; an edited applied migration is refused).
- Runtime surface = schema `mis` only (procedures/functions; no tables). `mis_n8n_app` reaches data only through EXECUTE with ownership chaining — proven live (impersonation): EXEC works; SELECT/DELETE/CREATE denied.

## Tests (counts)
| Layer | Result | Executed live? |
|---|---|---|
| WF-0.1 oracle-vs-SQL parity | 15 synthetic cases, 0 differences (findings by code/severity/source/sheet/row/field, 17 counters, every aggregate/decision row) | yes, SQL Server 16.0.4305.5 |
| WF-0.2 oracle-vs-SQL parity | 13 cases, 0 differences (findings, counters, every enriched row incl. K/M/plant total/AC, every profit-centre cell, blank = absent) | yes |
| Comparison not vacuous | 8 injected corruptions, all detected | offline on recorded results |
| Contract / failure paths | 36 (foundation, WF-0.1, runtime login) + 18 (WF-0.2) = 54 pass, 0 fail | yes |
| Static SQL lint, n8n structure (T3), evidence binding | `test_sql_objects_static.py`, `test_opmis_workflows_static.py`, `test_wf0_sql_evidence.py` | offline |
| Whole offline suite | 647 passed, 7 skipped (Excel NOT_RUN), 1 xfail (known) | offline |

## Defect found by the tests and fixed
Duplicate (GL, profit centre) hand-off key made WF-0.2 enrich fail with a primary-key error instead of the oracle's first-wins behaviour + BLOCKING finding (`W2-13`). Fixed (`#lk` first-wins lookup) and re-proven.

## Known differences / hazards (disclosed, not hidden)
1. **Oracle hazard kept:** a non-numeric RAW TB balance cell is read as 0 (`_num0`) — silently. Parity case `w12` records it. Recommend a WARNING finding; needs Finance decision.
2. **Hardened parse:** SQL rejects `inf`/`nan`/`1_000`/`1d2` as amounts (Python `float()` accepts them). No fixture or real export is known to contain them.
3. **Rounding:** exact decimal, half away from zero (Python `round` is banker's on binary floats); identical on 2-dp SAP data; tie cases at the 4th decimal not exercised.
4. **Nature mismatch (OQ-D1-1):** `ref.parameter nature_mismatch_severity` is unset; PRODUCTION mode refuses to run (50050), TEST mode records INFO (oracle). Both proven.
5. Header matching is case/whitespace-insensitive; Nature and company-code comparisons are case-sensitive (binary collation), as in the oracle.

## NOT_RUN / not built
- **Live n8n execution** of `OPMIS-WF-0.1/0.2` (JSON generated and structure-tested only). Blocker is narrow: importing and running needs an n8n where the MIS credential and workflow can be isolated from Inventory (DL-022).
- **File loader** for real SAP exports (FBL3N/KE5Z xlsx/csv, RAW TB) — staging is currently done by the test harness; the loader (SqlBulkCopy, row-count assertion) is the next deliverable.
- Real-data case (35,792 FBL3N rows → 542 aggregates): not run; `MedreichMIS_Dev` is synthetic-only (Q-030).
- Excel/builder-dependent layers (T4) and parity against Google: later slices.
