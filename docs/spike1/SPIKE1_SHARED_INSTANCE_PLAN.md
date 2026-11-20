# Spike 1 — Shared-Instance Plan and SQL Access-Method Evaluation (B-4)

**Date:** 2026-10-22 · **Status:** PLAN ONLY — files only. **Nothing in this document or in the referenced scripts has been executed.** No SQL statement was run, no SQL Server connection made, no Docker command issued, no database or login created, no service started, no permission changed, the Inventory environment was not touched.
**Gate status preserved:** **Gate 1 = NO-GO · Q-011 = BLOCKED · Q-012 = NO-GO.** The existing memory threshold (**min Available ≥ 3,000 MB**) is **not changed** by this document (§6).
**Supersedes:** `SPIKE1_READINESS_ASSESSMENT.md` §7 (the *new-container* command plan; conflict S-1 in the Gate 0 report). That file's §1–§5 (memory method, image viability, fixtures FX-A…D, oracle comparison without touching the parent) remain valid and are reused here.
Evidence tags: **[F]** observed (Gate 0 / this task's host-only checks) · **[S]** stated by documentation/spec, not verified here · **[I]** inferred · **[U]** untested · **[M]** missing.

## 0. Decision requested and recommendation in one paragraph
Use the **existing shared SQL Server** (DL-008) with a dedicated database `MedreichMIS_Dev`, performing the one-time privileged bootstrap as an **owner/DBA-run, reviewed script** (Q-011 option a), and thereafter reach SQL only through a **MIS-owned, host-side .NET `System.Data.SqlClient` PowerShell client over the loopback published port `127.0.0.1:14331`** using least-privilege MIS logins (method **M1**). Server-level inspection queries are run by the owner/DBA (the MIS logins never receive `VIEW SERVER STATE`). No `docker exec`, no Inventory-owned client, no shared n8n. Nothing starts until every approval in §9 is given and the memory gate is satisfied *as currently written* or changed by an explicit owner decision recorded in the decision log.

## 1. Facts this plan rests on
| Fact | Tag | Source |
|---|---|---|
| Shared instance `medreich-sqlserver`: SQL Server 2022 Developer 16.0.4305.5 (image evidence), running since 2026-10-22 13:15:48 UTC, 0 restarts, container memory cap 4 GiB, live use 1.252 GiB | [F] | Gate 0 report §2 |
| Published as `127.0.0.1:14331 → 1433` (loopback only); the host listening table shows `127.0.0.1:14331` owned by `com.docker.backend` (no connection made) | [F] | Gate 0 §2; `test-output/evidence/spike1_plan/20261022T204705/host_client_facts.md` |
| `max server memory` was changed 2147483647 → 2560 at 14:12:23 UTC; **run value unverified** (Q-013) | [F] | SQL error log (Gate 0) |
| Only `MedreichInventoryDev` + system databases have ever started; no `MedreichMIS*` database | [F] | error log (Gate 0) |
| `sa` password belongs to Inventory; `sa` (from shared n8n) and `wf1_app` have failed to log in before — not MIS actions | [F] | error log; Q-017 |
| Host has **no** `sqlcmd`, SSMS, Azure Data Studio, ODBC Driver 17/18 (only the legacy in-box "SQL Server" ODBC driver), no `pyodbc`/`pymssql`/`sqlalchemy`, no `SqlServer`/`dbatools` PowerShell module | [F] | host facts file |
| Windows PowerShell 5.1 with .NET Framework 4.8 `System.Data.dll` (FileVersion 4.8.9221.0) present ⇒ `System.Data.SqlClient` needs **no installation** (not yet exercised) | [F] file present / [U] behaviour | host facts file |
| Authentication mode of the instance (mixed vs Windows-only), `RECONFIGURE` status, free disk on the SQL volume, backup arrangements | [M] | resolved by INSPECT_A (A-02, A-03, A-10, A-14) |
| The login packet of a TDS connection is always encrypted with the server certificate even if the client does not request encryption; the server certificate on a default Linux container is self-signed | [S] | Microsoft documentation (not re-verified) |
| Memory preflight measured min Available **2,861 MB** (6 samples/50 s) against the 3,000 MB gate | [F] | Gate 0 §3 |

## 2. Access-method evaluation
Criteria: (C1) does it avoid using or changing Inventory-owned assets, (C2) credential exposure, (C3) can run read-only-by-construction, (C4) installation/approval burden, (C5) auditability, (C6) resource impact on the shared host, (C7) reuse for later gates.

| ID | Method | C1 isolation | C2 credentials | C3 read-only enforceability | C4 burden | C5 audit | C6 resources | C7 reuse | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| **M1** | **Host-side MIS-owned PowerShell + `System.Data.SqlClient` → `127.0.0.1:14331`**, MIS logins, `SqlCredential` (SecureString) from a DPAPI-protected secret file | Good: connects as a *client of a published port*; no Docker command, no process inside the Inventory container; port ownership remains Inventory's (risk R-5) | Good: password never in argv/env/connection string/log; DPAPI file ACL'd to the user | Good: allow-listed, hash-pinned scripts; every batch wrapped in `BEGIN TRAN … ROLLBACK` for inspection; MIS logins hold no write rights outside their schema | None (no install); needs owner approval to use the Inventory-published port and TLS acknowledgement | Good: SQL login name distinguishes MIS from Inventory in the SQL error log/sessions; our own transcript | Minimal: one short-lived connection | Medium: n8n later needs its own path (§2.2) | **RECOMMENDED** |
| M2 | `docker exec` into `medreich-sqlserver` and use its `sqlcmd` (tools18 present [S]) | Poor: runs a process in an Inventory-owned container (uses its cgroup memory, its filesystem/proc namespace), needs Docker control of a protected resource | Poor/medium: password must be piped through stdin; any `docker exec -e` leaks; Docker access is a broad privilege | Medium: client side is easy to restrict but the container-side process is outside MIS control | Needs approval for Docker commands on Inventory's container (the prompt says not to) | Ambiguous: process lives in Inventory's container | Counts against the 4 GiB cap shared with Inventory | None | Not recommended; acceptable only as an **owner-run** fallback for the bootstrap |
| M3 | Install ODBC Driver 18 + `pyodbc` (or `mssql-python`) on the host | Good | Good | Good | Software installation on the host (needs approval; changes the machine) | Good | Minimal | **High**: Python gates 3–4 tooling | Preferred *later* for production-grade Python/CI parity; not required for Spike 1; decide at Gate 2 |
| M4 | Separate MIS SQL Server instance/container (Q-011 option c) | Best | Own credentials, full control | Best | New container + volume + secrets; contradicts DL-008 ("no new SQL container"); adds ≈ 2 GiB which today **fails** the memory gate | Own logs | High (+≈ 2 GiB) | High | **Fallback** if the owner withdraws DL-008 or the shared instance proves unsafe |
| M5 | Owner/DBA runs scripts in their own tool (SSMS/ADS/sqlcmd) and returns outputs | Good | Best for the bootstrap (admin credential never leaves the owner) | Good (owner reviews the text) | Owner effort; no automation | Manual | None | None | **Required for the privileged bootstrap and server-level inspection** (Q-011 option a); not suitable for the repeated spike runs |
| M6 | One-time admin credential handed to the agent (Q-011 option b) | Weak | Poor: a sysadmin secret would exist in the MIS environment | Poor | needs a secret channel | Weak | — | — | **Rejected**: contradicts least privilege and the "never expose credentials" rule |
| M7 | Shared n8n SQL node | Violates isolation | — | — | — | — | — | — | **Excluded** (standing rule: no attachment to shared n8n) |

### 2.1 Why M1 + M5
M5 keeps the only powerful credential with its legitimate owner and produces the one-time artefacts (bootstrap, baseline inspection). M1 then gives repeatable, automatable, auditable access with credentials that can do almost nothing. This is the smallest set of moving parts that satisfies DL-008, the isolation rules and the no-new-install constraint.

### 2.2 Production note (not a Spike 1 concern)
M1 is a *host-process* path. The future MIS n8n container will need its own route to SQL (e.g. `host.docker.internal:14331` or a shared user-defined network). Whether a port published on `127.0.0.1` is reachable from another container on this Docker Desktop is **[U]**; resolve at Gate 4 together with M3. Spike 1 does not need it.

## 3. Prerequisites for M1 (all must be true before the first connection)
1. Approvals A-1…A-9 of §9.
2. Memory gate satisfied exactly as written (§6) immediately before every SQL-touching phase.
3. INSPECT_A baseline captured by the owner/DBA (§4 P1) and reviewed: mixed-mode authentication confirmed (A-02), no `MedreichMIS*`/`mis_*` objects (A-07), free space ≥ 2 GB (A-10), no memory pressure (A-04), no blocking (A-12).
4. `DRAFT_01` (and `DRAFT_02`) reviewed line-by-line and run by the owner/DBA; verification result sets match the stated expectations.
5. Secret files created by the operator in an ACL-restricted, git-ignored `C:\Medreich-MIS-Dev\secrets\` directory (does not exist today [F]); values never printed or committed.
6. The host client script (`mis_sql_client.ps1`, to be written at Gate 1 **after** review of the protocol — not part of B-4) implements every control in `SQL_READONLY_ACCESS_PROTOCOL.md` §3.
7. A fresh isolation baseline (`Get-IsolationBaseline.ps1`) — this issues read-only Docker queries, so it needs approval A-6.

## 4. Phases (each ends with a stop/go review)
| Phase | Actor | Content | Writes to SQL? | Output |
|---|---|---|---|---|
| **P0 approvals** | Owner | answer Q-011, Q-012, Q-018…Q-025; approve §9 list | no | decision-log entries (ratified, not drafted) |
| **P1 baseline** | Owner/DBA (M5) | run `INSPECT_A` ×1 and save to a new evidence dir | no (SELECT only) | `A-01…A-14` result files |
| **P2 bootstrap** | Owner/DBA (M5) | run reviewed `DRAFT_01` (then `DRAFT_02`) with the passwords supplied only through environment variables; re-run `INSPECT_A` | **yes** (creates DB, logins, schemas) | verification result sets + A re-run |
| **P3 access proof** | Agent (M1) | connect as `mis_n8n_dev`, run `INSPECT_B`; connect as `mis_spike_dev`, run `INSPECT_C` | no (SELECT only; transaction rolled back) | B-01…B-09, C-01…C-04 |
| **P4 synthetic spike** | Agent (M1, `mis_spike_dev`) | the tests in `SPIKE1_TEST_PLAN_AND_ACCEPTANCE.md` | yes, **only schema `spk`** | parity results, hashes |
| **P5 rollback rehearsal** | Owner/DBA (M5) | `DRAFT_98`; verify `INSPECT_C` C-04 = 0 and `INSPECT_A` unchanged | yes (removes spk) | rollback evidence |
| **P6 close** | Owner | keep `MedreichMIS_Dev` (bootstrap result) or run `DRAFT_99`; record Gate 1 outcome | optional | decision |

## 5. Risks (shared instance + method M1)
| ID | Risk | L / I | Mitigation |
|---|---|---|---|
| R-1 | Memory pressure on the host or inside the 4 GiB container degrades Inventory | M / High | gate (§6); abort level 700 MB Available; spike data tiny (< 50 MB) [I]; run when Inventory is idle (Q-024); P1/P4 A-04/A-05 comparison |
| R-2 | The MIS login can reach Inventory data (enabled `guest`, ownership chaining, broad grants) | L / Critical | HAS_DBACCESS isolation checks B-04/C-03 (no access attempt); STOP rule; A-03 `cross db ownership chaining` = 0; optional Q-021 hardening |
| R-3 | Credential exposure (argv, env of long-lived process, logs, history, git) | M / High | protocol §3 (DPAPI file, SecureString, `SqlCredential`, no `-P`/`-e`/`-v`); secret scan of every evidence file; env var used only by the owner for the one-time `CREATE LOGIN` |
| R-4 | TLS: default container certificate is self-signed; `TrustServerCertificate=True` disables certificate validation | M / Medium | acceptable for synthetic data on a host-local loopback hop, **only with explicit acknowledgement (Q-019)**; production needs a MIS-approved certificate or a different transport |
| R-5 | The published port and instance belong to Inventory: they may restart, move, change auth mode, or be firewalled | M / Medium | M1 treats the port as an externally owned dependency; failures stop the spike (no retry storms); owner notified before any Inventory maintenance |
| R-6 | Password-policy lockout or expiry of MIS logins (CHECK_POLICY/EXPIRATION) | L / Low | operator-generated 24+ char random passwords; rotation procedure to be defined (Q-020) |
| R-7 | DDL/log growth on the shared volume | L / Medium | A-10 precondition ≥ 2 GB free; spike inserts < 10 k rows; row counts recorded |
| R-8 | Instance-level backup/restore or Inventory maintenance includes or rolls back the MIS database | L / Medium | A-14 reported; owner confirms backup scope (Q-025) |
| R-9 | `public` default metadata visibility lets MIS logins list all database names | H / Low | informational B-05; optional `DENY VIEW ANY DATABASE` (Q-021) — not in any draft |
| R-10 | Untested T-SQL in the drafts (only text-linted) | M / Medium | owner review; first execution only on the owner side with the verification result sets; static lint recorded |
| R-11 | Mixed-mode authentication may be disabled (`IsIntegratedSecurityOnly=1`) | L / Blocks | A-02 STOP; then Q-020 (enable mixed mode = instance change, owner decision) or M4 |
| R-12 | Observation noise: unrelated failed `sa`/`wf1_app` logins (Q-017) may be confused with MIS activity | H / Low | MIS logins have distinct names; evidence includes our connection timestamps |

## 6. Memory gate — preserved, with the decision made explicit
**Rule in force (unchanged): start only if, over ≥ 6 samples across ≥ 60 s immediately before the phase, min(Available MB) ≥ 3,000, commit ≤ 85 % of the limit, no Excel job running, isolation baseline unchanged; abort if Available < 700 MB or the SQL container > 1.9 GiB (the container cap is 4 GiB).** Last measurement: min 2,861 MB ⇒ **NO-GO** (short by 139 MB). **No relaxation is made here.**
For the owner's decision (Q-012) the options and their consequences are:
| Option | What changes | Evidence needed |
|---|---|---|
| (1) keep 3,000 MB | owner frees ≥ 139 MB of host memory (e.g. closes browser/editor windows) or uses another host | a new 6-sample/60 s measurement ≥ 3,000 MB |
| (2) adopt a recomputed threshold ≈ 2,300 MB for *reuse of the running instance* (SQL cap 2,560 MB − current use ≈ 1,282 MB ≈ +1,278 MB, + 300 MB host tools + 700 MB reserve) | a **written, dated owner decision in the decision log** citing the derivation; the derivation assumes the instance will not grow beyond its 2,560 MB cap — verify `value_in_use` (A-03/Q-013) first | A-03, A-04, A-05 and a new host measurement |
| (3) separate host/VM or method M4 | different environment | new plan |
Whichever is chosen, A-04/A-05 (instance memory) are captured before and after P4, and the 700 MB abort rule stays.

## 7. What B-4 deliberately does not do
No client script is written (it must follow the reviewed protocol); no T-SQL prototype procedures (`SPIKE_*`) are written (their contracts are in the test plan); no Docker/SQL command was run; `DRAFT_01/99` are unchanged; the regression suite and all recorded evidence are untouched (hash comparison recorded in `test-output/evidence/spike1_plan/20261022T204705/`).

## 8. Files created by B-4
`docs/spike1/SPIKE1_SHARED_INSTANCE_PLAN.md` (this file) · `docs/spike1/SQL_READONLY_ACCESS_PROTOCOL.md` · `docs/spike1/SPIKE1_TEST_PLAN_AND_ACCEPTANCE.md` · `sql/readonly/INSPECT_A_instance_admin_readonly.sql` · `sql/readonly/INSPECT_B_mis_login_readonly.sql` · `sql/readonly/INSPECT_C_spike_principal_readonly.sql` · `sql/draft/DRAFT_02_spike_principal_medreichmis_dev.sql` · `sql/draft/DRAFT_98_teardown_spike_principal_medreichmis_dev.sql` · `spike1_plan/static_check.py` · evidence in `test-output/evidence/spike1_plan/20261022T204705/`.

## 9. Approvals required before any execution
| # | Approval | Why |
|---|---|---|
| A-1 | Q-011: choose the access method (this plan recommends M5 for bootstrap + M1 for the spike) | blocks all SQL writes |
| A-2 | Q-012: which memory threshold governs (3,000 MB stays until you decide otherwise) | blocks Gate 1 start |
| A-3 | Line-by-line review/approval of `DRAFT_01`, `DRAFT_02`, `DRAFT_98`, `DRAFT_99` | they create/remove logins and a database on a shared instance |
| A-4 | Owner/DBA to run P1/P2/P5 and return outputs (or to name who does) | privileged steps |
| A-5 | Permission to create `C:\Medreich-MIS-Dev\secrets\` with generated MIS-only secrets and a DPAPI-protected copy | credential handling |
| A-6 | Permission to run read-only Docker commands for the isolation baseline and container log capture (or the owner supplies the logs) | the standing rule says no Docker commands without approval |
| A-7 | Permission to use the Inventory-published loopback port `127.0.0.1:14331` as a client, and the TLS stance (Q-019) | the port is Inventory-owned |
| A-8 | A time window in which Inventory is idle, and notification to the Inventory/shared-n8n owner (Q-017, Q-024) | R-1, R-5 |
| A-9 | Decision on DRAFT_02 (separate spike principal) vs the owner running spike DDL (Q-022) | least privilege vs convenience |

## 10. Unresolved questions (new; added to `open-questions.md`)
Q-018 access-method decision detail (M1/M5 split) · Q-019 TLS stance for the loopback hop · Q-020 authentication mode + password rotation/expiry owner · Q-021 `DENY VIEW ANY DATABASE` hardening · Q-022 spike principal vs owner-run DDL · Q-023 permission for read-only Docker baseline/log capture · Q-024 Inventory-idle window + notification · Q-025 backup scope, retention/location of Spike evidence, and whether the spike lives in `MedreichMIS_Dev` (schema `spk`) or a disposable `MedreichMIS_Spike1`. Inherited: Q-001/Q-003 (rounding and tolerance level — classify, do not force), Q-011, Q-012, Q-013, Q-017.
