# Medreich MIS SQL Spike 1 — Review Revision V2

**Status: REVIEW DRAFT ONLY — NOT EXECUTED. Gate 1 remains NO-GO. Q-011 and Q-012 remain design decisions pending the remaining approvals and fresh memory measurement.**

## Decisions incorporated
- Q-011: owner-run privileged bootstrap/inspection plus a dedicated MIS-owned PowerShell client.
- Q-012: retain the 3,000 MB minimum; obtain a fresh six-sample/60-second passing measurement before any SQL-touching phase.
- Q-019: `TrustServerCertificate=True` permitted only for local synthetic testing with explicit acknowledgement that server certificate identity is not validated.
- Q-020: inspect authentication mode first; no authentication-mode changes now.
- Q-022: use a separate restricted `mis_spike_dev` principal, subject to validation and approval.

## Review V2 files
1. `DRAFT_01_bootstrap_medreichmis_dev_REVIEW_V2.sql`
2. `DRAFT_02_spike_principal_medreichmis_dev_REVIEW_V2.sql`
3. `DRAFT_98_teardown_spike_principal_medreichmis_dev_REVIEW_V2.sql`
4. `DRAFT_99_teardown_medreichmis_dev_REVIEW_V2.sql`

The original uploaded files have not been overwritten.

## Changes made
### DRAFT_01
- Added fail-closed checks for existing SQL-login type/default database and DENY/unexpected server permissions.
- Added checks for expected schema owners.
- Added checks for unexpected role permissions, database user-to-login SID mapping, and unexpected database role memberships.
- Avoids repeating the intended schema EXECUTE grant if it is already present.

### DRAFT_02
- Added equivalent checks for the spike login's type/default database and server permissions.
- Validates `spk` schema owner.
- Validates pre-existing spike role permissions and database user-to-login mapping.
- Avoids repeating the intended role grants when already present.

### DRAFT_98
- Adds login identity/permission preflight before destructive database changes.
- Checks for unexpected object types and intra-schema dependencies; dependencies cause a fail-closed stop before object drops.
- Wraps schema/object and database-principal cleanup in a transaction.
- Explicitly revokes the expected CREATE and schema CONTROL grants before dropping the role.
- Reports the unavoidable remaining partial-failure case if server-level login drop fails after database cleanup.

### DRAFT_99
- Checks database marker and login identity/permission state before the first destructive statement.
- Moves the login checks before `SINGLE_USER ... ROLLBACK IMMEDIATE` and database drop.
- Documents that ambiguous login state must stop for manual review.

## Important limitations / findings still open
1. **These are review revisions, not execution-ready scripts.** No SQL Server parser or instance validation was run. SQLCMD directives and T-SQL syntax/runtime are unvalidated.
2. **Login ownership is not cryptographically proven by the current design.** Matching name/type/default database and permissions reduce ambiguity but cannot prove that the login was created by this project. Stronger ownership evidence or explicit owner confirmation is still required before destructive login removal.
3. **DRAFT_98 intentionally stops if intra-schema dependencies exist.** A dependency-aware teardown plan must be reviewed if the synthetic objects depend on one another. The current check uses catalog dependency metadata and cannot discover every possible dynamic-SQL dependency.
4. **Bootstrap partial-failure recovery remains a manual procedure.** Database creation and marker assignment are separate SQLCMD batches; an interruption can leave an unmarked database. Do not auto-rerun or auto-delete it.
5. **Effective permissions need live verification.** The scripts inspect direct grants, role membership, schema owner and SID mapping, but catalog checks are not a substitute for the planned INSPECT_B/INSPECT_C results and an owner review.
6. **DRAFT_99 is destructive by design.** It uses `SINGLE_USER WITH ROLLBACK IMMEDIATE`. It requires a verified backup/retention decision, idle window, exact confirmation token, and a fresh review of the target database and login.
7. **TLS setting is not a security approval for production.** `TrustServerCertificate=True` is allowed only for this owner-approved local synthetic test, not production.

## Remaining approvals / prerequisites
- Explicit owner ratification of Q-011/Q-012 and recorded decision-log update (the user's choices are provided, but the project decision log has not been changed by this artifact).
- Fresh memory preflight: minimum Available RAM >= 3,000 MB across at least six samples over at least 60 seconds, immediately before each SQL-touching phase.
- Owner-run read-only inspection of authentication mode, `max server memory` value_in_use, memory pressure, database inventory, free disk, blocking, backup scope and existing `mis_*` names.
- Review and approval of all four V2 scripts and the rollback/partial-failure plan.
- Confirm mixed-mode status; do not enable it in this stage.
- Confirm owner-generated MIS-only secrets and approved secret handling; no secrets in scripts, arguments, logs or Git.
- Confirm the Inventory-idle window and notify the Inventory owner.
- Decide whether `MedreichMIS_Dev` or a disposable `MedreichMIS_Spike1` is the approved spike target.
- Approve read-only Docker baseline/log collection, or have the owner supply evidence.
- Approve the PowerShell client implementation and its DPAPI file ACL, script hash allowlist, command timeout, lock timeout, transcript/evidence path and certificate behavior.
- No execution until all applicable approvals are recorded. Do not run Docker, SQL, n8n, Excel, or services as part of this review.

## Static checks performed for this artifact
- Confirmed all four input files were present and read as text.
- Confirmed four distinct V2 output files and this report were written.
- No SQL Server connection, SQL execution, Docker command, n8n execution or Excel automation was performed.
- No SQL parser was available/run. These checks do **not** establish SQL syntax validity.
