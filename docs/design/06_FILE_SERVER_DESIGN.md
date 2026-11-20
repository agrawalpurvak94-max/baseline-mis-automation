# 06 — File-Server Directory and Lifecycle Design (PROVISIONAL, path-agnostic)

**No paths, shares, permissions or ACLs are assumed.** Every location below is a **logical zone** bound to a physical location by configuration at Gate 3 (answers to M1_01: file-share locations, permissions, Windows/Excel host). The project owner has **accepted personal OneDrive as the chosen storage**; this design does not ask for that to change, move, or purge anything, and it makes processing safe *on top of* that storage (§5). Whether SQL Server and the builder run on the same machine as the synced folders is **unknown [M]**.

## 1. Logical zones
| Zone | Purpose | Writer | Mutability | Sensitivity |
|---|---|---|---|---|
| `INBOX` | where Finance drops SAP exports (FBL3N, KE5Z), RAW TB, Budget, Reference mapping updates | humans / upstream | any (untrusted) | financial |
| `REGISTERED` | **immutable copies** of accepted inputs, named by hash; the only input zone workflows read | file loader | write-once | financial |
| `RUNS/<run_id>/` | per-run working area: `work/` (builder staging), `evidence/` (manifests, findings extract without values), `markers/` (technical-failure markers) | n8n/builder | per-run; cleaned by retention | financial in `work/` |
| `PUBLISHED/<period>/client/` | the **8-tab client workbook** + sidecar manifest | builder `publish` only (pair publish) | write-once | financial (client-facing; distributed) |
| `PUBLISHED/<period>/audit/` | the **separate audit workbook** + sidecar manifest | builder `publish` only (pair publish) | write-once | financial + evidence (restricted: Finance/audit/IT) |
| `REFERENCE/` | read-only reference artefacts: the client workbooks (Trial, Trial-2/3/4), the Google POC export, golden-set expected outputs — **never an input to production runs** | owner only | write-once, hashed (hashes in file 10 §2) | financial |
| `TEMPLATE/` | approved `template.xlsx`, `workbook-contract.json` (versioned) | owner/dev via change control | versioned, hashed | none |
| `QUARANTINE/` | rejected inputs, failed builds | loader/builder | write-once | financial |
| `ARCHIVE/` | closed periods after retention rules | admin | write-once | financial |
Folder naming inside zones uses only `company`, `period (YYYY-MM)`, `logical_name`, `run_id`, `sha256` prefix — **never** GL numbers, amounts or personal data.

## 2. Input handling and immutability
1. A file in `INBOX` is **not read in place**. The loader (a) waits for **stability** (size and modified-time unchanged across two checks ≥ N seconds apart; N parameter), (b) rejects placeholders/not-yet-downloaded cloud files (§5), (c) copies it to `REGISTERED/<sha256>.<ext>` via temp-name + rename, (d) computes SHA-256, (e) records it in `run.run_input_file` (logical name, bytes, modified time), (f) leaves the `INBOX` original untouched (no delete, no move — owner's storage; retention is theirs).
2. A second registration of the **same hash** is idempotent (same `file_id`); a **different** file with the same name is a new file.
3. At run completion the loader re-hashes the registered file and the `INBOX` original **if it still exists**: change ⇒ `OPMIS_INPUT_CHANGED_DURING_RUN` (run not publishable).
4. Input files are **never edited**. No process writes into `INBOX` or `REGISTERED`.
5. Format contracts (xlsx vs csv; header aliases — `_locate_columns`; SAP junk rows) are enforced in **SQL staging**, after a **format-agnostic parse** by the loader that extracts rows to `stg` with the file's own row count (completeness assertion, file 03 §3). Production SAP export format is **unknown [M]** (OQ-F-2).

Reference-artefact handling (new): the client workbooks inspected in file 10 are treated as **evidence** — never opened for write, never modified, never used as production input; the inspection relied on read-only OOXML parsing and re-hashing confirmed zero change. Pivot-cache refresh states of reference files are recorded, not "fixed".

## 3. Run folder lifecycle and state machine
```
CREATED → INPUTS_REGISTERED → WF0_DONE → WF1_DONE → WF2_DONE → WF3_DONE → WF4_DONE → WF5_DONE
       → BUILT → VALIDATED → DECIDED → FINALISED → PUBLISHED → CLOSED
   any state → FAILED_BUSINESS | FAILED_TECHNICAL | FAILED_BUILD | FAILED_REGISTRY | FAILED_PUBLISH | FAILED_INPUT_CHANGED | CANCELLED
```
`usp_run_set_state` allows only legal transitions (single guard in SQL). A run folder is created at `CREATED` and contains only what the run needs. A failed run **keeps** its evidence (no values) and quarantined staging until retention (OQ-O-5). A run is **never deleted** by a workflow; clean-up is an admin/retention job with its own approval record.

## 4. Publishing (atomic)
`work/<build_id>.xlsx.partial` (client **and** audit) → both validated → rename to `work/<build_id>.xlsx` (same volume) → on `publish`: copy **both** to `PUBLISHED/<period>/client/…xlsx.tmp` and `…/audit/…xlsx.tmp` → verify both hashes → rename client then audit to final names under a **pair marker**; if the second rename fails, the first is rolled back (renamed to `.rolledback`, kept for diagnosis) and the run is `FAILED_PUBLISH`. **Publish never overwrites**; re-publication for the same period creates version `v<n+1>` of **both** and the `run_registry` records the pair. Consumers read only `PUBLISHED/` and only files with a sidecar manifest, a `pair_id`, and `final_status` of `PASS`/`REVIEW` (a `FAIL` workbook pair may exist in `RUNS/` for diagnosis but is **not** copied to `PUBLISHED/`; whether a labelled FAIL diagnostic workbook should be available to Finance is OQ-S-3). The client workbook is the **only** thing distributed to the client; the audit workbook never goes to the client distribution list.

## 5. Hazards of a synced personal-OneDrive location and how processing copes
(Design for robustness; **no sync setting is changed**, nothing is moved or purged.)
| Hazard | Mitigation |
|---|---|
| Files-On-Demand placeholders (cloud-only files) | detect recall-on-data-access / reparse attributes before reading; fail with `INPUT_NOT_LOCAL` and request "always keep on this device" **as an operator action**, never auto-hydrate silently inside a run |
| Partially synced or still-writing file | stability check (§2.1) + hash re-check at run end |
| Sync client locking the file during read/rename | bounded retry with backoff on `sharing violation`; permanent failure ⇒ `FAILED_TECHNICAL` (no partial publish) |
| Conflict copies (e.g. "…-<machine>" duplicates) | loader refuses names matching conflict-copy patterns in `INBOX` unless explicitly selected; zone listing shows them as `AMBIGUOUS_INPUT` |
| Version history/recycle bin retaining financial files | acknowledged in the data-protection note (M0 closure §2); no design reliance on deletion |
| Path length limits | short zone names, hash-based file names |
| Concurrent edits from another device | `REGISTERED` immutability makes later edits irrelevant to a run already started |
| Latency/atomicity of rename | publish verification re-reads the final file's hash after rename |
Recommendation (non-binding, for the owner): keep **SQL Server data files** and **builder staging** on local, non-synced storage; they are not "documents". If the owner prefers staging inside the synced tree, CT-7 must prove atomic publish under the sync client.

## 6. Locking and concurrency
- **Run-level lock** in SQL (application lock keyed by `company|period|mode`) — one active run per key (OQ-O-4 sets the policy; default: refuse a second active run, allow a new run after the previous is terminal).
- **Builder lock** per `run_id` (lock file in `RUNS/<run_id>/work/` plus the SQL state) — prevents two builders on the same run; stale lock detection by heartbeat age, never by deleting without checking state.
- **Input registration** is safe under concurrency by content-addressed names (same bytes ⇒ same file).
- Different periods/companies may run in parallel; the workflow engine concurrency cap and SQL resource limits are Gate-3 parameters.

## 7. Recovery
| Failure | Recovery |
|---|---|
| n8n crash mid-run | state is in SQL; operator re-triggers OPMIS-WF-6 with the existing `run_id` in `resume` mode: it re-runs from the last non-terminal state; steps are idempotent per run (delete-and-rewrite that step's rows) |
| SQL restart | transactions are per step; states reflect committed steps only |
| Builder crash | staging quarantined; new `build_id`; SQL data unchanged |
| Publish interrupted | recovery job inspects the pair marker: both finals present and hashes match ⇒ complete; one final present ⇒ roll back to `.rolledback` and re-publish; `.tmp` removed only if its hash mismatches state; otherwise re-verified and renamed. A pair is never left half-published |
| Input file changed after registration | run continues on registered copy; the change is reported (§2.3); a new run is required to use new data |
| Lost `REGISTERED` file | restore from backup (owner/IT); run cannot resume without it (hash check) |
| Registry write failed | run `FAILED_REGISTRY`; workbook not final; re-run only the registry step after the cause is fixed (idempotent on `run_id`) |
Backups: `REGISTERED`, `PUBLISHED`, `TEMPLATE`, SQL database — the owner/IT must confirm what is backed up (OQ-O-5; M1_01).

## 8. Permissions model (principles; actual ACLs pending AD-2/AD-5)
Separate service accounts for n8n, loader, builder; humans read `PUBLISHED`, write `INBOX` only; nobody but the loader writes `REGISTERED`; nobody but the builder writes `PUBLISHED`; `TEMPLATE` changes under change control; SQL access per file 03 §7. Credentials live in the n8n credential store/OS secret store, never in files, workflow JSON, run folders or reports.

## 9. Evidence and sensitive-data hygiene
- `RUNS/<run_id>/evidence/` holds hashes, counts, finding codes, manifests — **no row-level financial values**.
- Raw n8n execution payloads (M0 evidence) are not an operating artefact; the target workflows pass no financial data through n8n, so execution storage will not accumulate financial values.
- Existing M0 raw-evidence disposition (D1–D4 in `M0_CLOSURE_EVIDENCE_REPORT.md` §2.1): the owner has stated personal OneDrive is accepted; **no action is taken** and none is required by this design.
