# Live n8n validation of OPMIS-WF-0.1 / OPMIS-WF-0.2 — result (2026-10-23)

| Workflow | Live verdict | Evidence |
|---|---|---|
| **OPMIS-WF-0.1** (n8n id `A4pyYHObgH0MKdX4`) | **PASS** | executions 10158 (LIVE-A, valid -> PASS), 10160 (LIVE-B, invalid -> FAIL), 10163 (LIVE-C), 10165 (LIVE-D) |
| **OPMIS-WF-0.2** (n8n id `lck9iROaPFr6o5cx`) | **PASS** | executions 10167 (LIVE-C, balanced -> PASS/released), 10169 (LIVE-D, unbalanced -> FAIL/not released) |

Evidence: `test-output/evidence/live_n8n/20261023T084510/` (pointer `tests/fixtures/live_n8n_result.json`; verified by `tests/test_live_n8n_evidence.py`). n8n credential bound: `Medreich MIS — Dev` (id `z7oshnfvrSFZg5os`, resolved by name on import).

## How it was executed
1. `probe`: authenticated API OK (key read from the owner-designated file into the process only; never printed/stored).
2. `import --credential-id by-name`: created only the two `OPMIS-*` workflows, inactive; verified against the repo (same nodes, connections, credential, query).
3. Phase 1 (WF-0.1, LIVE-A + LIVE-B) through a temporary MIS-only webhook harness; verified against the pinned expectations; **only then** phase 2 (WF-0.1 then WF-0.2 for LIVE-C + LIVE-D).
4. Cleanup in `finally`: harness deactivated and deleted; the two OPMIS workflows restored to inactive. n8n requires sub-workflows referenced by an active workflow to be published, so the OPMIS workflows were active only for the duration of each run (the first attempt failed at harness activation for that reason; the harness was deleted cleanly and nothing ran).

## Expected vs actual (expectations hand-calculated and hash-pinned before preparation; oracle agreed 14/14)
| Case | Run id | Expected | Actual (n8n response = SQL) |
|---|---|---|---|
| LIVE-A WF-0.1 | `MED-MIS-20261023-084553-2a37dc` | PASS, 6 aggregated, 1 pending exception, amounts as hand-calculated | PASS, proceed, blocking 0, rows 9->6, amounts equal |
| LIVE-B WF-0.1 | `MED-MIS-20261023-084553-188327` | FAIL, 2 blocking: INVALID_PROFIT_CENTRE row 2, INVALID_AMOUNT row 3 | FAIL, proceed false, blocking 2 at rows 2 and 3, run state FAILED_BUSINESS |
| LIVE-C WF-0.2 | `MED-MIS-20261023-084553-1a460f` | PASS, 4 PL rows AC 0, 1 BS n/a, pending 7102100 accepted | PASS, released, tolerance INR 100, AC 0 x4, exception accepted |
| LIVE-D WF-0.2 | `MED-MIS-20261023-084553-04c8fb` | FAIL: 3102000 AC -250 (> 100); 3101100 AC -100 passes (boundary) | FAIL, proceed false, 1 blocking WF0_RECON_FAIL (GL 3102000), 3101100 PASS, not released |

Every check (60+) passed: step row present, `n8n_execution_id` recorded in SQL and equal to a real n8n execution of the right workflow (status success, finished, mode integrated), SQL equals the oracle (findings, counters, every aggregate / enriched row / profit-centre cell), hand-written expectations, release gating, run states. Node-level detail (`n8n/execution_detail.json`): every node of all 6 executions ran with status success and no error; business FAILs left through the gate's FAIL branch (returned, not thrown, not converted to success).

## Isolation
Only `OPMIS-*` ids and the temporary harness were created/activated/deactivated/deleted (code-inspected mutation list; API key never printed). No pre-existing workflow was modified. Two Inventory-project workflows (`TMP_IH_HARDENING_validation_failure`, `WF2_Inventory_Holding_SQL_Engine`) were created/updated during the window by someone else; the driver never addressed them. `mis_dev_app` has no database access to `MedreichInventoryDev`. No harness workflow remains; both OPMIS workflows are inactive.

## Not tested / remaining
- The `Stop: malformed run_id` branch live; retry-on-fail behaviour; running a workflow from the editor's Manual trigger.
- No OPMIS-WF-99 error workflow yet (placeholder removed on import); File Service / Workbook Builder credentials are not used by WF-0.1/0.2.
- Not production data or the real SAP formats; the file loader is still pending.
- The imported workflows remain in n8n (inactive) for reuse; delete them only on request.
