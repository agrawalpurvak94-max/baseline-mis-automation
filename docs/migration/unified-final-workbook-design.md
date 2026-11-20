# Unified Final Workbook — One Customer-Visible Deliverable (fixed 2026-11-04)

> Closes the Workbook Service Consolidation task's Objective 1: WF-4 and WF-5 each independently
> published their own diagnostic workbook into the same customer-visible File Service `Output`
> zone as WF-6's genuine final deliverable. Nothing downstream ever read either back, so a
> customer browsing `Output` could mistake one for the authoritative report.

## 1. Why three workbooks were ever generated

Forensic investigation (read-only, no code touched) mapped every workbook-producing node across
WF-0.1 through WF-6:

| Phase | Builder route | What it writes | Who reads it back |
|---|---|---|---|
| WF-4 | `mis_wf4_reporting/build` (`mis_wf4_workbook.py`) | 5 sheets (`RAW TB`, `Budget 26-27`, `Current Month PL`, `PL INR`, a Mapping pivot) | **nothing** |
| WF-5 | `mis_wf5_reporting/build` (`mis_wf5_workbook.py`) | 6 sheets (embedded `Current Month PL`, `Plant-wise Operating Statement`, `Plant-wise P&L`, `WF-5 Config`, `WF-5 Review`, a 3-level pivot) | **nothing** |
| WF-6 Finalize | `mis_wf6_finalize/build` (→ `mis_wf6a_final_workbook.py`) | the approved 10 tabs | the customer |

WF-5 does **not** read WF-4's *published* Output-zone file back — it reads a separate,
filesystem-staged hand-off copy from the Input zone (CLAUDE.md §5.5, a disclosed limitation of the
File Service's pre-2026-10-29 publish-only Output zone). WF-6 Finalize reads **neither** WF-4's nor
WF-5's workbook — `mis_wf6_finalize.py`/`mis_wf6a_final_workbook.py` contain no `load_workbook`/
`openpyxl.load`/`read_excel` call; every cell is re-derived straight from `calc.wf4_*`/`calc.wf5_*`
SQL result tables plus the original RAW TB data already staged in SQL.

**Root cause:** three independent serializations of the same underlying SQL facts — not one
workbook computed once and carried forward. WF-4's and WF-5's own reports have real diagnostic
value (the Excel-COM audits in `tools/verify/` already use them), so the fix is not to stop
generating them; it is to stop **publishing them to the same folder as the one real deliverable.**

## 2. The fix: a third File Service zone, `Intermediate`

The File Service (`services/mis_file_service/server.js`) already had two zones — `Input`
(read-only to n8n) and `Output` (publish + read-back, added 2026-10-29). This change adds a third,
`Intermediate`, with the identical PUT / GET / GET-metadata routes as `Output`, by generalizing the
existing publish handler (`handlePutOutputFile` → `handlePutFile(rootDir, ...)`) rather than
duplicating it. `/healthz` now also reports `intermediate_dir_ok`.

| Zone | Customer-visible | Written by | Read by |
|---|---|---|---|
| `Output` | **yes** | WF-0.2 (RAW TB release), WF-6 Finalize (the final workbook) | the customer; WF-6's own hash-verification step |
| `Intermediate` (new) | **no** | WF-4, WF-5 (their own diagnostic reports) | diagnostic/Excel-COM audit tooling, pointed at a local download of the file |
| `Input` | n/a (drop zone) | the customer / SAP exports | every phase |

`n8n/build_mis_wf4.py` and `n8n/build_mis_wf5.py` changed exactly one line each — their "Publish
Output" node's URL now targets `/files/intermediate/...` instead of `/files/output/...`. The
hash-verification flow (`usp_wf4_record_publication`/`usp_wf5_record_publication`, the
`@verified_match` gate), node names, and every other node are unchanged. WF-6 Finalize's own
"Publish Final Workbook" node is untouched and still targets `/files/output/...` — confirmed by a
new static test in both `test_mis_wf4_workflow_static.py` and `test_mis_wf5_workflow_static.py`
(`test_wf4/wf5_never_publishes_to_the_customer_visible_output_zone`) that scans every PUT/POST/
DELETE node in the generated workflow and asserts none targets `/files/output/`.

## 3. Deployment

Built as an overlay image, same convention as the 2026-10-29 Output-read-back cutover: `docker
build -f Dockerfile.mis-overlay -t medreich-file-service:mis-v3 .` (FROM `medreich-file-service:
local`, `COPY server.js` — the Dockerfile itself needed no change, only a new tag). The running
`mis-v2` container was stopped and renamed `medreich-mis-file-service-v2-rollback` (preserved,
not deleted) before the `mis-v3` container was created with the **identical** environment,
volumes, network, port mapping and memory limits (`deploy/Start-MisServices.ps1`'s own
documented invocation, unchanged). `medreich-file-service:local` itself was not touched — the
shared tag Inventory Automation's own containers still reference.

WF-4 and WF-5's live n8n workflows were updated in place (`tests/live_n8n/mis_wf4_live.py` /
`mis_wf5_live.py` gained a `--update` flag, mirroring the one `mis_wf6_live.py` already had) —
`PUT /api/v1/workflows/<id>` onto their existing ids, so WF-6's own fixed-id Execute-Workflow
reference to each child needed no change.

## 4. Live verification (2026-11-04)

All 8 required checks passed, run live against the `mis-v3` container and a real WF-6 chain
execution (period 2026-08, run_id `MED-MIS-20261104-150359-9e323e`):

1. **Health check** — `{"status":"ok","input_dir_ok":true,"output_dir_ok":true,"intermediate_dir_ok":true}`.
2. **Input GET** — list + content download both still work unchanged (Input has never had a PUT
   route — by design, it is a drop zone written externally, not through this API; unchanged by
   this fix).
3. **Output PUT/GET** — round-tripped a test file, hash matched exactly.
4. **Intermediate PUT/GET** — round-tripped a test file, hash matched exactly.
5. **Intermediate metadata + hash** — `GET .../metadata` returned the same SHA-256 as the local
   source file.
6. **WF-4 live publication** — `MIS_WF4_REPORT_b181687b61b3.xlsx`, SQL-recorded SHA-256
   `b181687b61b3...`, found at `/files/intermediate/...` (200, hash match) and **absent** from
   `/files/output/...` (404).
7. **WF-5 live publication** — `MIS_WF5_REPORT_f1c8d17b6f9e.xlsx`, SQL-recorded SHA-256
   `f1c8d17b6f9e...`, found at `/files/intermediate/...` (200, hash match) and **absent** from
   `/files/output/...` (404).
8. **WF-6 final publication** — `MIS_FINAL_REPORT_f1ec43801c8b.xlsx`, found at
   `/files/output/...` (200), hash matches the webhook response's `output_sha256` exactly.

Master run `MED-MIS-20261104-150359-9e323e`: `status=REVIEW`, `chain_completed=True`, 0 automation
defects, all 5 children recorded (WF-1 PASS, WF-2 WARN, WF-3/4/5 PASS_WITH_WARNINGS) — the same
healthy pattern every prior documented WF-6 run shows, confirming the zone change altered nothing
about business outcomes.

**Result: exactly one file lands in the customer-visible `Output` zone per completed run** — the
RAW TB (WF-0.2) and the final merged workbook (WF-6). WF-4/WF-5's own diagnostic reports remain
fully generated, hash-verified, and retrievable for Excel-COM auditing — just no longer in the
folder a customer would browse.

## 5. Rollback

`medreich-mis-file-service-v2-rollback` (image `medreich-file-service:mis-v2`) is preserved,
stopped, not deleted. `medreich-file-service:local` is untouched. To roll back: stop/remove the
`mis-v3` container, rename the rollback container back to `medreich-mis-file-service`, and start
it — no SQL or n8n change is needed to roll back, since WF-4/WF-5's node URL is the only thing
that would need reverting in lockstep (re-run `build_mis_wf4.py`/`build_mis_wf5.py` against the
pre-2026-11-04 source, or `git` revert this change, then `--update` the two workflows again).
