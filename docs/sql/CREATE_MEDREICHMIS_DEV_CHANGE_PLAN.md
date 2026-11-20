# Create the empty `MedreichMIS_Dev` database — change plan and confirmation request

**Date:** 2026-10-22 · **Status:** SCRIPT DRAFTED AND VALIDATED OFFLINE — **NOT EXECUTED.** No SQL statement has been run and no connection to SQL Server has been made by the assistant. The assistant does not have, and will not ask for, the `sa` secret; the run is **owner-run** (the owner types the secret at a hidden prompt in their own terminal). **Awaiting the owner's explicit final confirmation** of the script and plan below.
**Gate status:** this document changes no gate. Gate 1 is not edited here; this milestone only creates and verifies an empty database. The memory gate stays **3,000 MB** minimum available host RAM (six or more samples over at least 60 s), re-measured by the runner immediately before it connects.
**Scope (and only this):** create `MedreichMIS_Dev` on the existing `medreich-sqlserver` instance (`127.0.0.1,14331`), `SIMPLE` recovery, data file maximum 1,024 MB, log file maximum 512 MB, then verify it and compare `MedreichInventoryDev` with its pre-run snapshot. **Not in scope:** any login, user, schema, table, procedure, credential, workflow, File Service credential; any server configuration; any change to InventoryDev.

## 1. Files (exact)
| File | SHA-256 |
|---|---|
| `C:\Medreich-MIS-Dev\repo\sql\draft\create_db\CREATE_MedreichMIS_Dev_empty_database_REVIEW.sql` | `18cf7cebae314a1f3345aa8853cf5715887a2267946b87e69d233abe15c40af9` |
| `C:\Medreich-MIS-Dev\repo\sql\draft\create_db\Invoke-CreateMedreichMisDev.ps1` (owner-run runner) | `0b48f8e3e7e4ae7a181216a0ec7049d2243253d37423cc55a08d7cfc3626f526` |
Both are pinned in `tests/fixtures/create_db_pins.json`. The earlier V3 bootstrap scripts are **not** used (known findings F-Q27-01..14, unvalidated).

## 2. Baseline gathered without credentials (assistant side, 2026-10-22 22:31–22:32 IST)
| Item | Observation |
|---|---|
| MIS repository | branch `main` (unborn), **0 commits**, HEAD none, 10 untracked paths; parent repository HEAD `473f99b`, 132 status entries (read only) |
| Existing creation script | none standalone; `CREATE DATABASE` appears only inside the earlier `DRAFT_01` drafts (original and V3) — untouched |
| Container | `medreich-sqlserver`: running, 0 restarts, `OOMKilled=false`, started 2026-10-22 13:15:48 UTC, hostname `medreich-sqlserver`, image `mssql/server:2022-latest` |
| Memory limit | **4,294,967,296 bytes (4 GiB) — a MEMORY limit, not a disk quota**; swap limit equal |
| Endpoint | `1433/tcp -> 127.0.0.1:14331` (loopback only) |
| Data mount | Docker volume `medreich-sql-data` -> `/var/opt/mssql` (rw) |
| Host RAM (informational; the runner re-measures) | 7 samples over 66.6 s: 3996, 4029, 4026, 3972, 4303, 4293, 4203 MB — minimum **3,972 MB** (≥ 3,000) |
| Only Docker commands used | `docker ps` and `docker inspect` with selected fields (no environment, no exec, no logs, no stats) |
**Not checked by the assistant (needs the SQL login — done by the runner's PREFLIGHT):** SQL version/identity, InventoryDev state and FULL recovery, InventoryDev file paths, absence of `MedreichMIS_Dev`, file-path collisions, effective `max server memory`, available data-volume space.

## 3. What the script does
Four named batches run by the runner in this order (the CREATE batch only after the typed confirmation):
1. **PREFLIGHT** (read only; errors 52000–52010): target is `master`; caller is sysadmin; no database named like `MedreichMIS_Dev` (case-insensitive); `MedreichInventoryDev` is ONLINE and FULL; default data/log directory is `/var/opt/mssql/data/`; InventoryDev's files are under `/var/opt/mssql/`; no registered database file uses the target paths; **no file whose name starts with `medreichmis_dev` exists in `/var/opt/mssql/data` (case-insensitive directory enumeration; if the directory cannot be enumerated the run STOPS — it never guesses)**; effective `max server memory` = 2,560 MB; at least 4 GiB free on the data volume. Any failure = nothing created.
2. **SNAPSHOT** (read only): databases, all files, all server configuration values, logins, instance identity — taken before and after.
3. **CREATE** (the only changing batch): re-asserts the essential preconditions, then one `CREATE DATABASE` and one `ALTER DATABASE … SET RECOVERY SIMPLE`, both on `MedreichMIS_Dev` only. Reports **PRE-CREATION FAILURE**, **FAILURE DURING CREATE DATABASE** or **PARTIAL POST-CREATION FAILURE** distinctly. **It never drops, detaches, renames or deletes anything.** SQL Server itself also refuses to overwrite an existing file when creating a database.
4. **VERIFY** (read only; error 52080 on any mismatch): 20 explicit checks listed in §4.

**File parameters (documented in the script):**
| | Data file | Log file |
|---|---|---|
| Logical name | `MedreichMIS_Dev_data` | `MedreichMIS_Dev_log` |
| Path | `/var/opt/mssql/data/MedreichMIS_Dev.mdf` | `/var/opt/mssql/data/MedreichMIS_Dev_log.ldf` |
| Initial size | 64 MB = 8,192 pages | 32 MB = 4,096 pages |
| Growth | 64 MB fixed = 8,192 pages | 32 MB fixed = 4,096 pages |
| **Maximum** | **1,024 MB = 131,072 pages** | **512 MB = 65,536 pages** |
`sys.master_files.size / max_size / growth` are counted in **8-KB pages** (1 MB = 128 pages). The caps limit growth of the MIS files only; they are not a disk quota and not a memory limit. `SIMPLE` recovery is not a backup, retention or recovery strategy (Q-026).

## 4. How success is judged (never by `CREATE DATABASE` completing)
VERIFY compares, with explicit expected values: database exists (V01), `ONLINE` (V02), `SIMPLE` (V03), exactly 2 files = 1 data + 1 log (V04–V06), logical names and physical paths (V07, V08, V12, V13), **data `max_size` = 131072 and log `max_size` = 65536 pages** — the unlimited sentinels (-1, 268435456) are deliberately not used (V09, V14), current sizes valid and ≤ max (V10, V15), fixed growth steps (V11, V16), read-write MULTI_USER (V17), TRUSTWORTHY and DB_CHAINING off (V18), no user objects (V19), no database principals beyond the built-in ones (V20). The runner then compares the before/after snapshots: every other database and file unchanged (C01–C02), InventoryDev paths / max size / growth / current size / state ONLINE / recovery FULL (C03–C07), server configuration unchanged (C08), no login created or changed (C09), exactly one new database (C10). InventoryDev's **current size** can change through Inventory's own activity; if it differs the check is reported as FAIL with an explanatory note — run during an Inventory-idle moment to avoid a false alarm. Final status `VERIFIED` requires every check to pass.

## 5. Offline validation done (no SQL Server involved)
| Check | Result |
|---|---|
| Text rules on the SQL (`tests/test_create_db_script_static.py`) | exact constants, one `CREATE DATABASE` and one `ALTER DATABASE` (MIS only), no forbidden statement, no sentinel-only cap test, unique error codes, pre-creation vs partial messages, no cleanup, preflight before creation, Inventory only read, ASCII |
| Runner rules (same test file) | hidden secure prompt, `SqlCredential`, no plaintext conversion, no env/transcript/Docker/delete, phase order, typed confirmation before the CREATE batch, new evidence directory only |
| PowerShell parser | 0 errors |
| Runner `-Mode SelfTest` (offline logic, no connection) | PASS (hash check, batch split, RAM gate good/bad cases, snapshot comparison including changed Inventory max size / current size / server configuration / missing new database); it also found and fixed one defect in the runner's own test |
| Server-side syntax check | **not done yet**: the runner performs `SET PARSEONLY` on all four batches (changes nothing) before PREFLIGHT in both online modes |
**Cannot be validated without a live SQL Server and therefore remain unverified assumptions:** T-SQL syntax and semantics on this build (notably `sys.dm_os_enumerate_filesystem` on a Linux path, `sys.dm_os_volume_stats`, creating files with the stated sizes, the `ALTER DATABASE` step); behaviour of `System.Data.SqlClient` against this instance (TLS handshake, not yet exercised); whether a leftover file in the data directory would be detected exactly as described.

## 6. How the owner runs it (illustrative — nothing here has been run)
In your own PowerShell terminal (the secret is typed at a hidden prompt and goes nowhere else):
```
cd C:\Medreich-MIS-Dev\repo\sql\draft\create_db
$sha = '18cf7cebae314a1f3345aa8853cf5715887a2267946b87e69d233abe15c40af9'
powershell -NoProfile -ExecutionPolicy Bypass -File .\Invoke-CreateMedreichMisDev.ps1 -Mode SelfTest -ExpectedScriptSha256 $sha
powershell -NoProfile -ExecutionPolicy Bypass -File .\Invoke-CreateMedreichMisDev.ps1 -Mode PreflightOnly -ExpectedScriptSha256 $sha
powershell -NoProfile -ExecutionPolicy Bypass -File .\Invoke-CreateMedreichMisDev.ps1 -Mode Create -ExpectedScriptSha256 $sha
```
`-Mode PreflightOnly` changes nothing and is the recommended first online step (RAM gate, hidden secret prompt, server-side syntax check, PREFLIGHT, BEFORE snapshot, evidence). `-Mode Create` repeats those, shows the change plan with the script hash and requires you to type exactly `CREATE MedreichMIS_Dev`. The runner writes a **new** directory `C:\Medreich-MIS-Dev\test-output\evidence\create_medreichmis_dev\<UTC timestamp>_<Mode>\` (never overwritten) with `report.md`, the RAM samples, preflight and verification results, both snapshots, the comparison and the run log — **no secret is recorded**. Share the directory path or `report.md` with the assistant; the assistant then reviews the evidence and reports.
**Stop conditions (nothing is created):** RAM gate fails, script hash mismatch, syntax check fails, PREFLIGHT error, instance identity not `medreich-sqlserver`, wrong confirmation text. **Failure handling:** on any failure the runner stops, keeps whatever exists, records evidence and never drops or cleans up; a partial state is reviewed by the owner.

## 7. Decisions and confirmations requested from the owner
1. **Final confirmation of this exact script** (SHA-256 above) and plan — required before `-Mode Create` is run. (The assistant will not execute it.)
2. **Initial sizes and growth** (64 MB / +64 MB data, 32 MB / +32 MB log) were chosen by the assistant as modest and explicit; the caps (1,024 / 512 MB) and `SIMPLE` are your decisions. Approve or change before the hash is confirmed.
3. **No ownership marker** (extended property) is added, to keep the database empty and the task minimal. The earlier V3 drafts refuse to adopt an unmarked database; adding a marker later would be a separate approved step. Confirm.
4. The new database will be **owned by the login that runs the script (`sa`)**, not a personal login (this also bears on Q-029).
5. Whether a difference in InventoryDev's **current size** (Inventory activity) should be treated as a blocker or a reviewed note (the runner reports it as FAIL with a note).
6. Using `-ExecutionPolicy Bypass` for this one process (process scope only) — or your own signing policy.

## 8. After a successful run (not part of this task)
Creating logins, users, schemas, objects, the development identity, n8n or File Service access remains subject to the earlier designs and approvals (`docs/sql/MIS_CLAUDE_SQL_DEV_ACCESS_DESIGN.md`); backup/retention is still an open decision (Q-025).
