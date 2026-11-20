# Spike 1 — Readiness Assessment (SQL parity with synthetic fixtures)

**Date:** 2026-10-22 · **Status:** PLANNING ONLY. Nothing below has been executed except read-only inspection. **No SQL Server was started; no Docker container, network, volume, credential, certificate or database was created.** The only new files are documents, planning scripts and synthetic fixtures inside `C:\Medreich-MIS-Dev`.
Evidence tags: **[F]** observed · **[S]** static evidence (read from the image) · **[I]** inferred · **[U]** untested.

## 0. Verdict
# **NO-GO for Spike 1 today.** (GO is possible after the conditions in §9.)
Primary blocker: **memory headroom has collapsed** (Available 398–1,059 MB now vs 3.3 GB when the plan was drawn). Technically the approach is viable.

## 1. Windows memory headroom and go/no-go threshold
**Measured now (6 samples / 60 s, read-only) [F]:** Available RAM min **398 MB**, avg **757 MB**, max **1,059 MB** (total 15.7 GB). Commit 23.9 GB of 34.3 GB (70 %); pagefile in use 1.7 GB. Largest consumers: `vmmemWSL` 2.46 GB (WSL VM, capped at 10 GB by `.wslconfig`), Chrome ≈ 3.5 GB across processes, VS Code 0.7 GB, the user's Excel 0.35 GB. Existing containers (not ours, not to be touched): Inventory SQL 1.25 GiB, n8n 0.39 GiB, builder 0.06 GiB, file service 0.02 GiB. Earlier session (21 Oct): Available 3.29 GB.
**Spike 1 footprint estimate [I]:** SQL container hard cap 2 GiB (Microsoft: 2 GB is the minimum memory to start SQL Server on Linux; an equivalent idle instance here uses 1.25 GiB) + host Python/PowerShell 0.1–0.3 GB + Docker overhead ⇒ **peak +2.3 GB**.
**Conservative threshold (proposed):** start only if, over **≥ 6 samples across ≥ 60 s immediately before start**, **min(Available MB) ≥ 3,000** *and* commit used ≤ 85 % of limit *and* no Excel job running *and* the isolation baseline is unchanged. Rationale: 2,048 (cap) + 300 (host tools) + ≈ 650 reserve so the host does not enter heavy paging; the 700 MB reserve equals the abort level below.
**Abort during the run:** sample every 15 s; if Available < **700 MB** or the container exceeds 1.9 GiB, issue the clean stop (§7 step 9) automatically.
**Not an option:** stopping/limiting the Inventory containers or changing `.wslconfig`/Docker Desktop settings (would affect other projects). **Owner-side options to regain ≈ 3 GB:** close browser/editor windows, or run Spike 1 on another host/VM. WSL may keep reclaimed memory after the container stops (no `autoMemoryReclaim` configured) — record Available before/after; do not "fix" it.

## 2. Is the existing SQL image viable with the secret-file approach? — YES (static evidence), with untested items
Image: `mcr.microsoft.com/mssql/server:2022-latest`, ID `sha256:cf8f0ab2…` (SQL Server 16.0.4305.5, Developer, Ubuntu 22.04), already local. Scripts were extracted by **streaming `docker save` through a pipe** (creates no Docker resource, writes only to `test-output\evidence\spike1_prep\`). [S]
| # | Finding | Evidence | Consequence |
|---|---|---|---|
| S-1 | `ENTRYPOINT /opt/mssql/bin/launch_sqlservr.sh`, `CMD /opt/mssql/bin/sqlservr`, `USER mssql` (uid/gid **10001**, non-root) | image config; `/etc/passwd` line | wrapper can pass the secret as an environment variable to the same chain |
| S-2 | `launch_sqlservr.sh` (544 bytes): runs `permissions_check.sh` (informational), `source init_custom_setup.sh`, starts `"$@"` in the background, runs `run_custom_setup.sh`, then `wait`s | extracted file | **A wrapper that exports `MSSQL_SA_PASSWORD` from a file and `exec`s `launch_sqlservr.sh /opt/mssql/bin/sqlservr` is compatible**; the child `sqlservr` inherits the variable |
| S-3 | `run_custom_setup.sh` exits immediately unless `MSSQL_CUSTOM_INIT` is set (set only when `MSSQL_DB` is given or `/mssql-server-setup-scripts.d` exists) | extracted file | with neither, the Microsoft hook is inert and does not interfere |
| S-4 | Microsoft's own hook authenticates with `SQLCMDPASSWORD="$MSSQL_SA_PASSWORD" /opt/mssql-tools18/bin/sqlcmd -C -S 127.0.0.1 -U SA …` (inline env assignment, no `-P`) | extracted file | **env-var authentication for `sqlcmd` is the image's own pattern**; `sqlcmd` (tools18) is present |
| S-5 | `MSSQL_DB`/`MSSQL_USER`/`MSSQL_PASSWORD` route puts the user password in an environment variable and builds the login via `printf … \| sqlcmd` | extracted file | works but exposes the password in `docker inspect` ⇒ **not used**; our own init script reads secret files in-container and pipes T-SQL through stdin |
| S-6 | Microsoft documentation lists no `_FILE` variant or secrets-file mechanism; `MSSQL_SA_PASSWORD` only; password policy ≥ 8 chars, 3 of 4 classes | Microsoft Learn (read in the previous iteration) | wrapper is needed (not a workaround to a documented feature) |
| S-7 | Non-root containers on this Docker Desktop already read bind-mounted files: the Inventory builder (user `workbookbuilder`) serves TLS from bind-mounted cert/key files; the file service (user `fileservice`) starts with a bind-mounted key file; **no read errors in their logs** (the 4 "Permission denied" lines in the builder log are `gunicorn` control-socket `/nonexistent`, unrelated) | `docker inspect`, log line counts | **strong indirect evidence** that uid 10001 can read read-only bind-mounted secret files [I]; direct test pending [U] |
**Credentials — design (unchanged, now backed by S-2/S-4):** host secret files (random, ACL-restricted, git-ignored) → mounted read-only at `/run/secrets/*` → read by our non-secret scripts inside the container → exported only into the process that needs them; T-SQL containing a password is generated by shell built-ins and **piped through stdin** to `sqlcmd` (never argv); `sqlcmd` runs without `-e`, `-P`, `-v password`. `docker inspect` shows only paths. No `--env-file`, no `docker exec -e SECRET`.
**Untested [U]:** (a) uid 10001 reading the mounted file; (b) the exact `docker inspect` output showing no password variable; (c) `/proc/1/environ` is readable inside the container by the `mssql` user (accepted residual); (d) wrapper start-up; (e) `sqlcmd` with `SQLCMDPASSWORD` set by a script (not inline); (f) **shutdown semantics** — PID 1 is a bash script without a signal trap, so `docker stop` may wait and SIGKILL SQL Server; mitigation for the disposable spike database: stop with T-SQL `SHUTDOWN` first, then let the container exit by itself (§7 step 9).

## 3. Smallest isolated SQL parity test
**Scope (Spike 1 = "SP1"):** one throw-away SQL Server container, **no network** (`--network none`, which uses Docker's built-in null network — **no network is created**), **no published port**, one scratch database `MedreichMisSpike`, one login `mis_spike_dev` (`db_owner` on that database only), **spike-only T-SQL prototypes** (prefix `SPIKE_`, not production objects). Four fixture groups, all synthetic (§4). Access only through `docker exec -i … /mis/bin/sqlrun.sh` with the script/fixtures sent over **stdin** and results read from **stdout** into workspace files — nothing is copied into the container and no host port or driver is needed (pymssql/pyodbc are not installed anyway).
**Procedures to prototype (T-SQL, disposable):** `SPIKE_aggregate` (keyed SUM + ROUND 3 dp), `SPIKE_select_source` (D-095 rules 1–3), `SPIKE_enrich_recon` (K, M, AC, tolerance 100 on unrounded values, blank vs zero, pending accept/reject), `SPIKE_usd` (÷ rate, ROUND 2 dp).
**Not in scope:** n8n, builder, file service, Excel, any business rule beyond the four oracle functions, any production schema.

## 4. Proposed parity fixtures (generated, with the existing oracles' expected outputs)
Files: `test-output\synthetic\spike1\` (new). Generated by `repo\spike1_prep\make_parity_fixtures.py` which imports `phase1.wf0_logic` / `phase1.wf3_logic` **in place, read-only** (bytecode disabled; `PYTHONPYCACHEPREFIX` → workspace; the parent `phase1\__pycache__` newest-write time was identical before and after).
| Fixture | Oracle function | Content (synthetic) | Expected-output hash | Classification notes |
|---|---|---|---|---|
| **FX-A** `fx_a_aggregation.json` | `aggregate_fbl3n` (keyed SUM, `round_money` 3 dp) | 22 lines / 10 keys: float-artefact sums (0.1+0.2+0.3; −8,465,472.1 from 7 lines), +100.0005−0.0005, invalid amount/GL skipped, same GL two profit centres (must not net), half-cases 1.0005, −1.0005, 0.0005, 2.0005, 12,345,678.9015 | `d8e1e9e6cc321fdc` | oracle verified order-independent; **3 of 10 groups predicted to differ** under exact-decimal rounding: (9300004,1170) oracle 1.0 vs 1.001; (9300006,1510) −1.0 vs −1.001; (9300009,1900) 12345678.901 vs 12345678.902 |
| **FX-B** `fx_b_source_selection.json` | `resolve_source_selection` (D-095) | ke5z set {9100001–3}; cases: authoritative + other source present (other discarded, INFO), authoritative absent + other present (PENDING + exception), FBL3N-expected GLs, KE5Z-only GL | `6049e5d2654f9434` | records and finding codes/severities exact |
| **FX-C** `fx_c_recon.json` | `enrich_raw_tb` / `evaluate_recon` (INR 100, full-precision decision) | 12 RAW TB rows: differences 99.99, **100.00 (PASS)**, **100.0004 (FAIL; displayed AC 100.0)**, 150, 1000, −100.00 (PASS), 0, blank-vs-zero (one profit centre), BS row (`NOT_APPLICABLE`), no aggregate at all, pending accepted (diff 99), pending rejected (diff 1000) | `c86bf96e825f44b5` | oracle verified order-independent; status must match on **unrounded** difference |
| **FX-D** `fx_d_usd.json` | `convert_inr_to_usd` (rate 93.68, `round(,2)`) | 14 amounts incl. half-cases and invalid inputs, plus rate 0/None | `a8e6d0f26aa2b3ad` | **3 values predicted to differ** under exact-decimal rounding: 94.1484→oracle 1.0 vs 1.01; 250.594→2.67 vs 2.68; 0.4684→0.0 vs 0.01 |
**Interpretation rule:** the Python oracle rounds the *binary float* (`round()`); SQL `DECIMAL` rounds the exact decimal half away from zero. Where they differ the result is **classified, not forced** (`ROUNDING_HALF_CASE`), and the decision of which behaviour the target adopts is **OQ-T-5** (precision contract) — and, because the *deployed* Code nodes are JavaScript, a third behaviour may exist (Code-node-vs-oracle diff, backlog B-03, not done). Any difference outside the classified half-cases is a **MISMATCH**.
**Comparator (to build at Spike 1):** reads fixture + oracle expected + SQL output; categories `EXACT`, `ROUNDING_HALF_CASE` (proved by exact `decimal` arithmetic), `MISMATCH`, `MISSING`; writes only into the workspace; fails closed if any expected row is absent.

## 5. Comparing SQL with the Python oracles without modifying the parent repository
1. Import by path from the parent (`sys.path.insert(0, parent)`; `import phase1.wf0_logic`) — read-only access to source files.
2. `sys.dont_write_bytecode = True`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPYCACHEPREFIX=C:\Medreich-MIS-Dev\pycache` — no `.pyc` is written beside the sources (**verified [F]**: `phase1\__pycache__` newest write time unchanged before/after the fixture run).
3. Only pure functions are called; no oracle reads or writes client data; configs are read, never written.
4. Expected outputs are computed once, stored as hashed JSON in the workspace, and used as the comparison target (the parent code is not re-executed during SQL tests unless re-baselining is approved).
5. A baseline comparison before/after is mandatory (parent tree listing, git state, index time).

## 6. Keeping SQL outputs, logs and caches inside the isolated workspace
| Item | Where it lives | Mechanism | Residual outside the workspace |
|---|---|---|---|
| Fixtures, SQL scripts, comparison results | `C:\Medreich-MIS-Dev\test-output\…` | written by host Python/PowerShell | none |
| `sqlcmd` output | workspace | `docker exec -i … > file` from the host | none |
| Python caches | `…\pycache` | `PYTHONPYCACHEPREFIX` | none |
| Container stdout/stderr | Docker's log store | `--log-opt max-size=5m --log-opt max-file=2`; at the end `docker logs … > workspace file` | the capped Docker log until the container is removed |
| SQL **data** files | named volume `mis-sql-spike1-data` **inside Docker's VM disk** | `-v name:/var/opt/mssql` | **yes — outside the workspace**; removed by the teardown step (destructive, only the scratch data) |
| SQL error log / dumps | inside the volume | optional bind of log/dump dirs is **[U]** (SQL on Windows bind mounts is not recommended for data; logs may work) | volume (as above) |
| Image layers | none new | `--pull never`, image by ID | none |
| Secrets | `C:\Medreich-MIS-Dev\secrets` (ACL-restricted, git-ignored) | read-only bind of single files | none |
Honest limit: **the database files cannot be placed in the workspace** (named volume required). Everything we *produce* stays in the workspace; the volume is a labelled, removable MIS-only resource.

## 7. Revised command plan (NOT executed; for approval)
`$Root='C:\Medreich-MIS-Dev'`. Every step is preceded by the memory gate (§1) and the baseline snapshot, and followed by a baseline comparison; Inventory/n8n/Google objects must show no difference.
| # | Command (summary) | Expected side effects | Rollback | Destroys data? |
|---|---|---|---|---|
| 1 | create `secrets\` with restricted ACL; generate `mssql_sa_password`, `mis_spike_dev_password` with `RandomNumberGenerator` (values never printed) | 2 files | delete the two files | only the credentials (regenerable **only if no volume exists**) |
| 2 | write LF scripts `bin\sql\mssql-entrypoint.sh`, `sqlrun.sh`, `init-spike.sh` (non-secret) | 3 files | delete | no |
| 3 | **Pre-test P1 (ephemeral)**: `docker run --rm --network none --user 10001 --entrypoint /bin/bash <image-id> -c "id; wc -c < /run/secrets/dummy"` with a **dummy non-secret file** mounted read-only | one auto-removed container; proves uid-10001 readability | none needed (`--rm`) | no |
| 4 | **Pre-test P2 (ephemeral)**: `docker run --rm --network none --entrypoint /opt/mssql-tools18/bin/sqlcmd <image-id> -?` | auto-removed; confirms `-C`, tools version | none | no |
| 5 | `docker volume create --label com.medreich.project=mis-onprem mis-sql-spike1-data` | 1 empty volume | `docker volume rm` | **yes once data exists** |
| 6 | `docker run -d --name mis-sqlserver-spike1 --pull never --network none --label com.medreich.project=mis-onprem --memory 2g --memory-swap 2g --cpus 2 --restart no --log-opt max-size=5m --log-opt max-file=2 -e ACCEPT_EULA=Y -e MSSQL_PID=Developer -e MSSQL_MEMORY_LIMIT_MB=1280 -v mis-sql-spike1-data:/var/opt/mssql -v "$Root\bin\sql:/mis/bin:ro" -v "$Root\secrets\mssql_sa_password:/run/secrets/mssql_sa_password:ro" -v "$Root\secrets\mis_spike_dev_password:/run/secrets/mis_spike_dev_password:ro" --entrypoint /bin/bash <image-id> /mis/bin/mssql-entrypoint.sh` | 1 container, ≤ 2 GiB, **no network, no port** | `docker rm -f` (container only; **volume survives**) | no |
| 7 | wait for "ready for client connections" in `docker logs`; verify `docker inspect`: `NetworkMode none`, no `PortBindings`, **no password variable name in Config.Env**, mounts as expected | none | — | no |
| 8 | init + fixtures + prototypes + queries via `Get-Content … \| docker exec -i … /mis/bin/sqlrun.sh <login> <secret-file>`; results to workspace; comparator | scratch database `MedreichMisSpike`, login `mis_spike_dev` | `DROP DATABASE/LOGIN` via the same wrapper | scratch data only |
| 9 | clean stop: `sqlrun.sh sa … -Q "SHUTDOWN"` (container exits itself); `docker logs > workspace`; verify exit | container stopped | `docker start` | no |
| 10 | teardown (on request): `docker rm mis-sqlserver-spike1`; `docker volume rm mis-sql-spike1-data`; secrets removed only after the volume | MIS objects removed | — | **YES — step 5/10 volume removal destroys the scratch database; secrets removal destroys access** |
**Container removal vs data-volume deletion:** `docker rm` / `docker rm -f` removes the container only; the named volume (database files) remains and the same secrets still open it. `docker volume rm` is the only step that deletes data. Never `prune`.

## 8. Resource and credential risk register
| ID | Risk | Likelihood / impact | Mitigation |
|---|---|---|---|
| R-1 | Host memory exhaustion → paging, Docker/WSL instability, effects on Inventory containers | **High now** / high | §1 gate, 700 MB abort, 2 GiB cap, owner frees memory or other host |
| R-2 | WSL VM keeps memory after stop | medium / low | record, do not alter `.wslconfig` |
| R-3 | Password visible in `docker inspect` / process list / logs | low by design / high | secret files + in-container read + stdin; verification step 7; never `-P`, `-e SECRET`, `--env-file`; logs grepped for the secret-file names only |
| R-4 | `/proc/1/environ` readable inside container | accepted | same-user inside container; anyone with Docker access is already trusted |
| R-5 | Secret files on host readable by other local users / backed up / synced | medium / medium | `C:\` root path outside OneDrive; ACL to the user; `.gitignore` + `git check-ignore`; Defender/backup exclusions are customer-side |
| R-6 | uid 10001 cannot read the mounted secret | low (S-7) / blocks run | pre-test P1 |
| R-7 | Non-graceful shutdown (`docker stop` vs bash PID 1) | medium / low (scratch DB) | T-SQL `SHUTDOWN` first |
| R-8 | Accidental commit of secrets/outputs | low / high | `.gitignore` covers `secrets/`, `test-output/`, `jobs/`; no commits are authorised |
| R-9 | Docker Desktop restart (updates/reboot) interrupts run | medium / low | idempotent scripts; baseline re-capture |
| R-10 | Parity ambiguity from rounding (OQ-T-5) | certain / medium | classify, do not force; decision required |
| R-11 | Oracle ≠ deployed JavaScript behaviour | medium / medium | B-03 Code-node diff before treating oracle as the final truth |

## 9. GO / NO-GO
**Recommendation: NO-GO for Spike 1 now.**
**GO conditions (all required):**
1. **G1 memory:** min(Available) ≥ 3,000 MB over ≥ 6 samples / 60 s immediately before start (owner frees memory, or another host is approved).
2. **G2 approval of the exact §7 steps** — including creating `secrets\` files, one named volume, one container (`--network none`), two ephemeral pre-test containers.
3. **G3 baseline:** a fresh pre-snapshot at the start; any unexplained difference stops the run.
4. **G4 comparator rule:** the owner acknowledges that half-case rounding differences will be *classified* (OQ-T-5 remains open), not treated as defects.
5. **G5 scope fence:** synthetic fixtures only; no Docker network, no published port, no Inventory/shared-n8n access, no commit.
6. **G6 pre-tests P1/P2 pass** (uid 10001 reads a dummy mounted file; `sqlcmd` tools present).
If G1 cannot be met on this host, run Spike 1 on a separate host/VM (same plan) or defer.
