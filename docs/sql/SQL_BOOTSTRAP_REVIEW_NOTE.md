# SQL bootstrap draft — review note (NOT EXECUTED)

**Files:** `repo/sql/draft/DRAFT_01_bootstrap_medreichmis_dev.sql`, `repo/sql/draft/DRAFT_99_teardown_medreichmis_dev.sql` · **Status:** draft for owner/DBA review. Never executed; no SQL connection was made while preparing it. Q-011 stays BLOCKED, Q-012 stays NO-GO.

## Inputs inspected
`docs/design/03_SQL_DATA_CONTRACT_AND_PROCEDURES.md` (§1 provisional layer-based schemas `ref/run/stg/calc/ctl/out`; §7 principals: n8n = EXEC on `mis.usp_*` only, no table DML; migrations applied by the DBA; credentials never in SQL/n8n/reports), `docs/open-questions.md` (Q-011, Q-012), `docs/decision-log.md` (DL-008: shared instance, dedicated database `MedreichMIS_Dev`, dedicated least-privilege login), `docs/spike1/SPIKE1_READINESS_ASSESSMENT.md` (credential handling pattern: secrets never in argv/env of the container/logs).

## What the draft does (and only this)
1. Preflight, read-only: aborts unless the caller is sysadmin; prints server facts.
2. Creates database `MedreichMIS_Dev` **only if absent** (instance defaults). If it exists it must carry the extended property `MIS_PROJECT = MedreichMIS`; otherwise it ABORTS (never adopts a foreign database).
3. Creates login `mis_n8n_dev` **only if absent**. If present, it must be in no server role and hold no server permission beyond `CONNECT SQL`; otherwise ABORTS. An existing password is never changed.
4. Inside the MIS database only: seven empty provisional schemas, role `mis_exec_role`, user `mis_n8n_dev` (default schema `mis`), and **one** grant: `EXECUTE ON SCHEMA::[mis]`.
5. Prints a verification report (database marker, schemas, effective grants, server-role count) — no secrets.

## What it deliberately does not do
No `sp_configure`/memory/trace-flag change; no change to any other database or to any Inventory object; no `sa` use; no table, view or procedure; no builder/reader/admin principals (later gate); no data; no DROP/ALTER of anything pre-existing.

## Credential handling
The password is read only from the operator's environment variable `MIS_LOGIN_PASSWORD` (sqlcmd scripting variable `$(MIS_LOGIN_PASSWORD)`); it appears **once** in the script, as the non-dynamic `CREATE LOGIN … WITH PASSWORD` statement so SQL Server's trace masking applies. Not allowed: `-v`, `-P`, `-e`, committing the value, printing it, storing it in n8n JSON/logs/reports. Residual risk (to be reviewed): the substituted batch text exists transiently in the sqlcmd process and in SQL Server's request memory during execution.

## Administrative assumptions the reviewer must confirm
A1–A8 in the script header (sysadmin operator; SQLCMD mode; operator-generated policy-compliant password stored only in the approved store; names not owned by any other application; instance-default collation/recovery/files; provisional schema layout OQ-D-1; EXECUTE-only grant; no instance configuration change).

## Known limitations / reviewer questions
- Untested T-SQL: only a text lint exists (`tests/test_sql_bootstrap_draft_static.py`). A parse/dry-run on a **disposable** instance is a Gate 1 activity.
- SQL authentication assumed (instance authentication mode unknown [M]); if mixed mode is disabled the login cannot be created.
- `CHECK_EXPIRATION = ON` means the password will expire per the host policy — confirm operationally (rotation procedure not defined).
- Access method (Q-011 options a/b/c) and which client may run the script (no MIS-owned client exists; `docker exec` into the Inventory container is not assumed) are **not decided** here.
- Teardown is destructive and token-guarded; it requires its own approval.
