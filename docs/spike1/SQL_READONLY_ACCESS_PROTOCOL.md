# SQL Read-Only Access Protocol (shared instance) — DRAFT, NOT IN FORCE

**Date:** 2026-10-22 · **Status:** draft for owner review; **never exercised**. Gate 1 = NO-GO · Q-011 = BLOCKED · Q-012 = NO-GO — this protocol does not unblock anything and must not be used until the approvals in `SPIKE1_SHARED_INSTANCE_PLAN.md` §9 are given.
Governs *how* anything (the agent, a script, a human acting for MIS) may query the shared SQL Server, so that inspection can never change state.

## 1. Principles
1. **Identity separation:** three principals only — the **owner/DBA** (privileged, never delegated), `mis_n8n_dev` (EXECUTE on schema `mis`), `mis_spike_dev` (DDL/DML confined to schema `spk`; temporary). The agent never holds, requests, stores or guesses the `sa` or any sysadmin credential, and never uses an Inventory login.
2. **Read-only by construction, not by promise:** (a) the executed text comes only from hash-pinned files under `sql/readonly/` that pass the static check (SELECT-only); (b) each batch runs inside `BEGIN TRANSACTION … ROLLBACK`; (c) the connecting login has no write right outside its own schema; (d) no dynamic SQL, no `EXEC`, no `USE`.
3. **No probing:** access to other databases is evaluated through `HAS_DBACCESS` / `HAS_PERMS_BY_NAME`, never by attempting to connect or select (attempts produce failed-access audit noise and may reveal data).
4. **Least information:** catalog metadata and aggregates only. Never `password_hash`, never `sys.dm_exec_sql_text` / query text of other sessions, never rows from an Inventory table.
5. **Fail closed and stop early:** an unexpected value on a line marked STOP ends the session; the protocol never "works around" a denied permission by asking for a broader one.

## 2. Allowed and forbidden
| Allowed | Forbidden (any of these = protocol violation, stop and report) |
|---|---|
| `SELECT` from `sys.*` catalog views and the DMVs listed in INSPECT_A/B/C; `SERVERPROPERTY`, `HAS_PERMS_BY_NAME`, `HAS_DBACCESS`, `IS_SRVROLEMEMBER`, `SUSER_SNAME` | any DML/DDL/DCL on instance or Inventory objects; `sp_configure`, `RECONFIGURE`, `xp_*`, `EXEC` of any procedure from the inspection files; `USE` of another database; `DBCC`; `ALTER/CREATE/DROP LOGIN`; `BACKUP/RESTORE`; trace flags; changing `max server memory` |
| `SET NOCOUNT ON`, `SET LOCK_TIMEOUT 5000` | long-running scans, cross joins over large DMVs, `sys.dm_exec_sql_text`, `sys.sql_logins.password_hash`, `OPENROWSET`/linked servers |
| One connection at a time, one login per phase | connecting with an Inventory credential; reusing a connection across principals |

## 3. Client controls (M1; to be implemented at Gate 1 after review — not written in B-4)
| # | Control | Verification |
|---|---|---|
| C-1 | Host-side Windows PowerShell 5.1 + `System.Data.SqlClient`; connection string has **no password**: `Server=127.0.0.1,14331;Database=MedreichMIS_Dev;Encrypt=True;TrustServerCertificate=True;Connect Timeout=10;Application Name=MIS-Spike1;Pooling=False` and the password is passed as `SqlCredential(user, SecureString)` | static scan of the script for `Password=`/`pwd`; B-09 `encrypt_option = TRUE` |
| C-2 | The secret is a DPAPI-protected file (`ConvertFrom-SecureString`, current-user scope) in `C:\Medreich-MIS-Dev\secrets\` (ACL: the operating user only; git-ignored). The plaintext never exists in a variable of type string, a file, the environment, the transcript or a log | file ACL check; secret scan of all evidence |
| C-3 | The script runs only files from `sql/readonly/` whose SHA-256 equals a hash recorded in a reviewed manifest; any difference aborts before connecting | manifest + hash check logged |
| C-4 | Each batch is wrapped: `BEGIN TRANSACTION; <batch>; ROLLBACK TRANSACTION;`, `SET LOCK_TIMEOUT 5000`, command timeout 30 s | transcript shows the wrapper |
| C-5 | Output is written only to a **new** timestamped directory under `test-output\evidence\spike1\`, as CSV/JSON plus a SHA-256 manifest; existing files are never overwritten | `New-Item` without `-Force`; manifest |
| C-6 | Memory gate and baseline are checked immediately before connecting; failure ⇒ no connection | recorded sample set |
| C-7 | No retry loops: one attempt per query; on error stop and report | transcript |
| C-8 | The connection is closed and disposed in `finally`; no pooling; no persistent session | code review |
| C-9 | No cmdlet/function that starts, stops or inspects Docker or Windows services is called by the client | static scan |

Illustrative invocation (documentation only, **not executed**): `powershell -NoProfile -File repo\bin\mis_sql_client.ps1 -Principal mis_n8n_dev -Script INSPECT_B_mis_login_readonly.sql -OutDir <new timestamped dir>` — `mis_sql_client.ps1` does not exist yet.

## 4. Who runs which inspection
| File | Principal | Why that principal | Frequency |
|---|---|---|---|
| `INSPECT_A_instance_admin_readonly.sql` | **owner/DBA** (M5) | needs `VIEW SERVER STATE`/`VIEW ANY DEFINITION`; granting those to a MIS login would expose Inventory session and query metadata | before bootstrap, after bootstrap, after spike, after rollback |
| `INSPECT_B_mis_login_readonly.sql` | `mis_n8n_dev` (M1) | proves the production-intended login is least-privileged and isolated | after bootstrap; before and after each later phase |
| `INSPECT_C_spike_principal_readonly.sql` | `mis_spike_dev` (M1) | proves DDL confinement to `spk` | after DRAFT_02; before the spike; after rollback |

## 5. Stop conditions (apply to every session)
STOP, record, and do not continue if: any "STOP" line in the inspection files triggers · `inventory_db_access ≠ 0` · any `mis_*` principal is sysadmin or holds a server permission beyond CONNECT SQL · the instance reports memory pressure (`process_physical_memory_low = 1`) · blocked requests persist · the memory gate fails · an unexpected login/database named `MedreichMIS*`/`mis_*` already exists without the MIS marker · a credential string appears in any output · the Inventory team reports activity/maintenance.

## 6. Evidence and comparison
After each phase the owner/DBA (A-files) and the client (B/C files) write a new directory `test-output\evidence\spike1\<UTC timestamp>_<phase>\` with: raw result files, `manifest.sha256`, the wall-clock and memory samples. **Comparison rule:** A-03 configuration values, A-06 database list (excluding the MIS database), A-08/A-09 principals (excluding `mis_*`), A-11 sessions (excluding `mis_*`) and A-12 must be identical before vs after, except for time-varying counters (`last_request_end_time`, memory use). Any other difference is a finding. Evidence directories are never deleted or edited.

## 7. Expected results summary
| Check | Expected | Meaning of a deviation |
|---|---|---|
| A-02 `IsIntegratedSecurityOnly` | 0 | 1 ⇒ SQL logins impossible ⇒ Q-020 / M4 |
| A-03 `max server memory (MB)` value / in use | 2560 / 2560 (or 2147483647 in use if RECONFIGURE never ran) | answers Q-013; in-use 2147483647 ⇒ the 2,560 MB assumption in Q-012 option (2) is invalid |
| A-04 pressure flags | 0 / 0 | 1 ⇒ STOP |
| A-06 databases pre-bootstrap | system DBs + `MedreichInventoryDev`, no MIS | MIS name present ⇒ marker check, else STOP |
| A-07 | 0 and 0 | > 0 ⇒ do not bootstrap |
| A-09 | no `mis_*` | STOP |
| A-10 free GB | ≥ 2 | < 2 ⇒ no spike |
| A-12 | 0 | sustained > 0 ⇒ Inventory busy ⇒ wait |
| B-01/C-01 | not sysadmin, not db_owner | STOP |
| B-03 | exec_on_mis = 1, all other columns 0 | any unexpected 1 ⇒ STOP |
| B-04/C-03 | inventory_db_access = 0 | 1 ⇒ STOP, notify owner |
| B-08 pre-spike | 0 rows | rows ⇒ unexplained objects |
| C-02 | spk ALTER/CREATE = 1; every other column 0 | STOP |
| B-09 | encrypt_option TRUE | FALSE ⇒ fix client before any data |
