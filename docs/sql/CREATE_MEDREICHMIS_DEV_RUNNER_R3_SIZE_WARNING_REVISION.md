# MedreichMIS_Dev creation runner r3 — current-size differences become warnings

**Date:** 2026-10-23 · **Status:** revision drafted and validated OFFLINE — **not executed.** No SQL Server connection, no Docker command, no credential, no CREATE. Gate 1 is not edited. This is a proposal for owner review; it is not authorization to run creation.
**Runner r3:** `repo/sql/draft/create_db/Invoke-CreateMedreichMisDev_r3.ps1` — SHA-256 `348c7bae8c0fe59eeb1c98cdac96d6ca57a5c3e5e3f7a935d3d9ac9b4cbf305e` (pinned in `tests/fixtures/create_db_pins_r3.json`). **Superseded r3 hash `d3d5f08c62725757acf99dd04ee8667889cbe9e2dc53871951baee41c053a7f8`** (identical except that its typed confirmation was case-insensitive); it was never confirmed by the owner and never run. The owner must confirm the hash above, not the superseded one.
**SQL script (unchanged):** SHA-256 `18cf7cebae314a1f3345aa8853cf5715887a2267946b87e69d233abe15c40af9`. r2 (`054d1d70…`) and the original runner (`0b48f8e3…`) are untouched.
**Why:** the owner's review of r2 showed that on a busy shared SQL Server the before/after comparison failed on any current-size change (check C05 and, independently, C02 which compared whole file rows including `size_pages`), including autogrowth of `MedreichInventoryDev`, tempdb, msdb or master that MIS creation cannot cause.

## 1. What changed (comparison only)
| Check | r2 | r3 |
|---|---|---|
| **C02** all other databases' registered files | whole-row equality (size included) | every property compared **individually and case-sensitively**; only `size_pages` is excluded from pass/fail. Missing file, additional file, duplicate key, a property present on only one side, identity (database + logical name), physical path, type, state, max size, growth, percent-growth: **FAIL** |
| **C02w** (new) | — | for tempdb, master, msdb, model and any other existing database file whose `size_pages` differs: a **WARN** result with before, after and signed delta |
| **C05** Inventory current size | FAIL on any difference | records before, after and signed delta (pages and MB) for **every** existing `MedreichInventoryDev` file: PASS when equal, **WARN** when different; FAIL only if the file is missing/duplicated after or the size is not numeric |
| C01, C03, C04, C06–C10 | — | semantics unchanged |
| Run log and report | — | each size difference is logged as `SIZE WARNING: …` and listed in the report's warning list and comparison section; the report adds a `Comparison summary: N FAIL, M WARN` line. Status logic is unchanged: **any FAIL still prevents `VERIFIED`**, and a warning can never hide a FAIL (every FAIL is listed). |
Other edits: the report labels the runner hash `(r3)`; the SelfTest gained 41 comparison scenarios, 14 flow checks and an optional `-SelfTestReportPath` (never overwrites).

### 1a. Exact typed confirmation (safety fix, 2026-10-23)
The typed confirmation is now an **exact, case-sensitive, ordinal** match of `CREATE MedreichMIS_Dev`. Only the condition changed (prompt text, `ABORTED_BY_OWNER` status, the throw message and all other behavior are unchanged):
`if ($answer -ne $script:ConfirmPhrase)` → `if (-not [string]::Equals($answer, $script:ConfirmPhrase, [System.StringComparison]::Ordinal))`.
**Why ordinal instead of plain `-cne`:** an offline experiment showed that PowerShell `-cne`/`-ceq` is case-sensitive but still *culture-aware*, so it treats a phrase containing an ignorable character (soft hyphen U+00AD, zero-width joiner U+200D, NUL U+0000, or a byte-order mark U+FEFF) as equal to the required phrase. An ordinal comparison rejects all of them. The SelfTest records, per case, whether plain `-cne` would have rejected it (`plain_cne_would_reject`), so the difference is visible in the evidence (four cases: soft hyphen, ZWJ, NUL, BOM).
**Offline proof:** the SelfTest extracts the runner's own confirmation condition from its AST and evaluates it on 41 answers: the exact phrase is accepted; lowercase, uppercase, title case, partially cased, leading/trailing spaces and tabs, trailing line feed / CR+LF, double space, missing space or underscore, extra or partial text, quoted, `yes`/`y`, empty, null, whitespace-only, non-breaking space, zero-width space, soft hyphen, zero-width joiner, NUL, BOM, combining accent, Greek iota, Turkish dotted I and Cyrillic E variants are all rejected. Four further negative controls (revert to `-ne`; plain `-cne`; ordinal-ignore-case; trimmed input) are each detected.

## 2. Unchanged safety controls
Script-hash gate before anything else (and before any sampling, prompt or connection) · RAM policy of r2 (≥ 6 samples over ≥ 60 s recorded; hard floor 700 MB, never settable lower; advisory 2,300 MB warning; final sample before CREATE) · hidden `SecureString` prompt, `SqlCredential`, no plaintext conversion, no environment/transcript use · server-side `SET PARSEONLY` check of all four batches · SQL PREFLIGHT (including the file-collision enumeration, memory 2,560 MB, ≥ 4 GiB free) · instance-identity check · only the four named batches, CREATE once · exact typed confirmation phrase `CREATE MedreichMIS_Dev` before CREATE · the 20 VERIFY checks of the SQL script · before/after snapshots · new evidence directory only (never overwritten) · no DROP / DETACH / RENAME / ALTER of anything and no automatic cleanup · `PreflightOnly` never reaches CREATE · `MedreichInventoryDev` is only read.

## 3. Offline validation (all produced without any SQL contact)
| Evidence | Result |
|---|---|
| PowerShell parser / ASCII | 0 errors / 0 non-ASCII bytes |
| Runner `-Mode SelfTest` (executes the real `Compare-Snapshots` / `Compare-FileRows` on controlled before/after fixtures) | **PASS: 41/41 comparison scenarios, 14/14 flow checks** — report `test-output/evidence/create_medreichmis_dev_r3_offline/confirm_fix_20261023T064721/selftest_report.json` (41/41 comparison scenarios, 14/14 flow checks, 41/41 confirmation checks; the earlier bundle `final_20261023T120631/` belongs to the superseded r3 hash and is kept) (bound to the runner by SHA-256; hashes in `tests/fixtures/create_db_r3_offline_evidence.json`) |
| Scenarios — pass or warn only | no change (S01); Inventory data-file growth (S02) and log-file growth (S03): 1 warning each, comparison passes; tempdb / master / msdb growth: 1 warning each; Inventory shrink: warning with negative delta; Inventory + tempdb growth together: 3 warnings |
| Scenarios — all FAIL | file path, max size, growth setting, percent-growth, file type, file state (Inventory and tempdb), Inventory database state, recovery model, access mode, read-only, compatibility level, another database's recovery model, server configuration (value changed / row added), login added / disabled / removed, additional or missing database, additional or missing file (Inventory and tempdb), logical-name change, `size_pages` missing or non-numeric, new database not created |
| Scenarios — warning does not conceal failure | S09 (Inventory growth + tempdb path change) and S41 (Inventory growth + login added): FAIL **and** the warning are both recorded |
| Flow checks (PowerShell AST, not string matching) | exactly one reference to the CREATE batch; it sits inside the guarded `try`; hash mismatch, RAM floor, syntax failure, failed preflight, identity mismatch, typed-confirmation mismatch and final-RAM-floor each `throw` before it; `PreflightOnly` never reaches it; the hash gate and RAM floor precede every SQL connection and the secret prompt; no command drops/detaches/renames/alters |
| Negative controls on deliberately broken copies | size excluded under a wrong property name → 8 scenario failures detected; C02 ignoring every non-size property → 10 detected; confirmation reverted to `-ne` → 10, plain `-cne` → 4, ordinal-ignore-case → 6, input trimmed → 7 detected (6 controls, all detected; re-run against the current runner) |
| Real run with a **wrong script hash** | stopped immediately: no RAM sampling, no prompt, no SQL connection (evidence in the same folder) |
| `tests/test_create_db_runner_r3_static.py` | reads the pinned evidence and the r3 source; full suite result is in the delivery report |

## 4. Remaining limitations
- **Not run against SQL Server.** Behaviour against the live instance (including whether real snapshots reproduce the fixture shapes) is NOT_RUN; the comparison was exercised on controlled fixtures that mirror the recorded snapshot columns.
- **"Failed preflight → CREATE not attempted" and "exact typed confirmation" are proven structurally (AST: the throwing guards precede the single CREATE reference in the same `try`), not by a live run** — a live run needs a connection. The typed-confirmation *condition* is exercised offline (see 1a), but that the live `Read-Host` answer reaches it, and that a mismatch aborts before CREATE, is proven structurally (AST), not by a live run. (The earlier r3 text said the confirmation was case-insensitive `-ne`; that limitation is fixed — see 1a. Remaining: a live `Read-Host` could in principle return an answer with characters the console alters; only an exact paste/typing is accepted.)
- A size warning has **no upper bound**: a very large jump is still only a warning. Other properties (including max size and growth) catch any configuration cause.
- Warnings apply to files that exist both before and after; files of the new database are not compared (they are verified by the 20 VERIFY checks).
- The enumeration-count evidence gap (pinned SQL script prints no count) is unchanged.
- The offline evidence is recorded output of running PowerShell; the pytest checks verify that record, they do not themselves execute PowerShell.

## 5. Files
**Created:** `sql/draft/create_db/Invoke-CreateMedreichMisDev_r3.ps1` · `tests/test_create_db_runner_r3_static.py` · `tests/fixtures/create_db_pins_r3.json` · `tests/fixtures/create_db_r3_offline_evidence.json` · `docs/sql/CREATE_MEDREICHMIS_DEV_RUNNER_R3_SIZE_WARNING_REVISION.md` (this note) · helper `spike1_plan/apply_r3_doc_updates.py` (plus the one-shot build scripts `scratch_*` in `spike1_plan/`) · evidence `test-output/evidence/create_medreichmis_dev_r3_offline/` (an earlier bundle `20261023T120321/` is superseded and kept; it was produced by a runner revision that mislabelled the report's runner hash).
**Modified (append-only):** `docs/decision-log.md` (DL-025), `docs/README.md`.
**Not modified:** the SQL script, the original runner, r2, any pinned test fixture, the existing test modules, the parent repository, InventoryDev, any SQL setting.

## 6. To use r3 (illustrative; not run)
```
cd C:\Medreich-MIS-Dev\repo\sql\draft\create_db
$sha = '18cf7cebae314a1f3345aa8853cf5715887a2267946b87e69d233abe15c40af9'
powershell -NoProfile -ExecutionPolicy Bypass -File .\Invoke-CreateMedreichMisDev_r3.ps1 -Mode Create -ExpectedScriptSha256 $sha
```
The owner must first confirm the r3 hash above and then type the confirmation phrase; the assistant will not run creation.
