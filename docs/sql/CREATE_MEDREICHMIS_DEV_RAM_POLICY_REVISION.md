# MedreichMIS_Dev creation — RAM-gate revision (runner r2)

**Date:** 2026-10-23 · **Status:** revision drafted and validated OFFLINE — **not executed.** Nothing was run against SQL Server for this revision, and no credential was requested or used.
**Trigger:** the owner's instruction that the host-RAM minimum of 3,000 MB cannot be a hard limit because the host and SQL are shared and always busy, and that the gate is prolonging the process.
**Gate status:** Gate 1 is not edited by this note. The earlier Q-012 position (retain 3,000 MB) is superseded **for this creation milestone** by the owner's instruction below; the same approach is recommended, but not yet decided, for later SQL-touching phases.

## 1. Evidence: the fixed gate cannot work on this host
| Run (UTC) | Mode | Minimum available RAM | Result |
|---|---|---|---|
| 2026-10-22 17:14 | PreflightOnly (stopped at the secret prompt) | 3,703 MB | gate passed |
| 2026-10-22 17:20 | PreflightOnly (completed, `PREFLIGHT_ONLY_OK`) | 3,198 MB | gate passed |
| 2026-10-22 17:33 | Create | **2,472 MB** | stopped at the gate, before any SQL contact |
| 2026-10-23 05:56 | Create | **1,337 MB** | stopped at the gate, before any SQL contact |
| 2026-10-23 06:02 | Create | **1,756 MB** | stopped at the gate, before any SQL contact |
Seven-sample minima over the last day ranged from 1,337 to 4,303 MB (earlier informational samples 3,972–4,303 MB; Gate 0: 2,861 MB). A fixed 3,000 MB threshold therefore passes or fails according to what else the host happens to be doing, not according to the risk of the operation.

## 2. Why 3,000 MB does not describe the risk of this milestone
- The figure was derived for **starting a new 2 GiB SQL container** (original Spike 1 plan). That plan was superseded by DL-008 (reuse the existing instance; no new container).
- The recomputed worst case for reusing the running instance was ≈ 2,300 MB (Q-012): SQL's `max server memory` 2,560 MB minus its current use ≈ 1,282 MB, plus 300 MB for host tools, plus a 700 MB reserve. That derivation assumed SQL could grow by ≈ 1.28 GB. **Creating an empty database cannot cause that growth:** the SQL process is already capped by its own configuration (effective 2,560 MB, recorded in the preflight evidence), the new files are 64 MB + 32 MB initial, and the operation lasts seconds. The PowerShell runner itself is small.
- What remains worth protecting is host stability. The Spike 1 assessment already documents an **emergency abort level of 700 MB** available.

## 3. New policy (runner r2)
| Element | Behaviour |
|---|---|
| Sampling | still at least six samples spanning at least 60 s; all samples and the policy are recorded in `ram_samples.csv`, `ram_gate.json` and `report.md` |
| **Hard safety floor** `-RamHardFloorMb` (default **700 MB**) | the run STOPS only if the minimum is below it. The parameter can be raised but never set below 700 (parameter validation). |
| **Advisory level** `-RamWarnBelowMb` (default **2,300 MB**) | a minimum below it is recorded as a **WARNING** in the log and the report and the run proceeds |
| Final sample | one more quick sample right before the CREATE batch (after the typed confirmation) must also be at or above the hard floor, otherwise `STOPPED_RAM_FLOOR_BEFORE_CREATE` and nothing is created |
The numbers 700 and 2,300 are not new: they are the existing documented emergency-abort level and the previously derived reuse threshold. They are the assistant's proposal for this decision; the owner can change either by command-line parameter without changing the runner hash (the floor cannot go below 700 without editing the file).

## 4. What changed and what did not
**Changed (new file `Invoke-CreateMedreichMisDev_r2.ps1`):** the RAM policy above; the report no longer says a secret was entered when the run stopped before the prompt; the repo baseline now records branch/HEAD/status correctly (the earlier runner recorded `(git unavailable)` because git's stderr tripped the error handling); the runner's own SHA-256 and the RAM policy are recorded in the report; the offline SelfTest covers the busy-host cases (1,337 MB warns and proceeds, 2,999 MB is no problem, exactly 700 passes, 699 stops, fewer than six samples and a short span still stop).
**Unchanged:** the SQL script and its SHA-256 `18cf7cebae314a1f3345aa8853cf5715887a2267946b87e69d233abe15c40af9` (so the owner's confirmation of the script stands); the pinned original runner (`0b48f8e3…c3626f526`, untouched); every other safeguard — hash check, server-side `PARSEONLY` check, the four named batches, the typed confirmation, the 20 VERIFY checks, the before/after InventoryDev comparison, new-evidence-directory-only, no cleanup, hidden secret prompt.
**Hash to confirm (runner r2):** `054d1d7007ce765133dc1239ecd1b4bdc4d58b9a9b168bfa7995e80807a42555` (pinned in `tests/fixtures/create_db_pins_r2.json`).

## 4a. Offline validation done
PowerShell parser 0 errors · ASCII-only · `-Mode SelfTest` PASS · parameter validation refuses `-RamHardFloorMb 500` · `tests/test_create_db_runner_r2_static.py` (text checks; not T-SQL or PowerShell execution). Live behaviour of r2 against SQL Server: NOT_RUN.

## 5. How to run (illustrative; nothing here has been run)
```
cd C:\Medreich-MIS-Dev\repo\sql\draft\create_db
$sha = '18cf7cebae314a1f3345aa8853cf5715887a2267946b87e69d233abe15c40af9'
powershell -NoProfile -ExecutionPolicy Bypass -File .\Invoke-CreateMedreichMisDev_r2.ps1 -Mode Create -ExpectedScriptSha256 $sha
```
Optional first step: `-Mode PreflightOnly` with the same arguments. The existing PreflightOnly evidence (20261022T172035) remains valid for the SQL-side checks because the SQL script is unchanged, but `-Mode Create` repeats the preflight anyway.

## 6. Still open (unchanged by r2)
- **Enumeration evidence gap:** the count of matching files from `sys.dm_os_enumerate_filesystem` is still not printed (the script is pinned); the pass is implied by `PREFLIGHT_ONLY_OK`. Options were listed in the previous review.
- **InventoryDev current size (check C05):** on a busy shared SQL the Inventory data/log current size can change between the before and after snapshots through its own activity; the runner reports that as FAIL with an explanatory note. If this blocks a run it is the next candidate for a "reported as a note" decision — recommended, but not changed here.
- The owner's final confirmation of the runner hash above and a typed `CREATE MedreichMIS_Dev` are still required; the assistant will not execute creation.
