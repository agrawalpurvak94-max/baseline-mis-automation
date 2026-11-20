# MIS — Infrastructure Sizing Assessment (against the Inventory reference specification)

Date: 2026-11-14 · Scope: infrastructure assessment only. No workflow, SQL procedure, financial rule, Docker
resource limit or production configuration was changed. No Inventory container, image, database or file was
touched, stopped, restarted or measured by name (the dev host also runs Inventory containers; they were not
sampled and are excluded from every MIS figure below).

**Evidence directory (new, nothing overwritten):**
`test-output/evidence/infra_sizing/20261114T154534Z/` — `docker_stats.csv` (1 sample / ~2 s per container),
`host_counters.csv` (1 sample / s), `run_markers.txt`, `e2e/` (driver evidence).

How to read this document: **[M]** measured in this session · **[H]** historical evidence from earlier runs ·
**[E]** estimate · **[A]** assumption · **[G]** gap (not measured).

---

## 1. Verdict

| Question | Answer |
|---|---|
| Can MIS run within the Inventory **application server** spec (4 vCPU / 8 GB / 100 GB OS / 60 GB data)? | **Yes.** MIS app tier peaks at ≈ 0.9 GB RAM and ≈ 1–1.5 cores. |
| Within the Inventory **n8n server** spec (4 vCPU / 6 GB / 80 GB / 30 GB)? | **Yes.** n8n peaked at 619 MiB and ≈ 2.1 cores for seconds. |
| Can application + n8n be **combined** into the 4 vCPU / 12 GB / 80 GB VM? | **Yes.** Combined peak ≈ 0.9 GB + OS/Docker ≈ 2–3 GB; > 7 GB headroom. Confirm Full-SAP mode during the customer's monitored run (§3, G1). |
| Can the existing **SQL Server 2022** be reused? | **Yes**, if ≥ 4 vCPU and ≥ 6 GB are free for a **3–5 minute window per submission** (not 2 minutes). MIS needs ≈ 1–2 GB of buffer-pool RAM. |
| Can the existing **File Server** be reused? | **Yes.** < 1 GB/year including evidence; the 20 GB allocation is > 20× the need. |
| Is any **additional VM** necessary? | **No, on the evidence.** Only if Medreich IT's answers (§9 checklist) show the target servers lack the stated free capacity, a Linux Docker host, or SQL Server 2022. |

---

## 2. Actual MIS architecture and container inventory

Inspected with `docker ps -a`, `docker inspect`, `docker system df`, the deploy script and image Dockerfiles.

| Component | Container / process | Image (all `linux/amd64`) | Limit set | Restart policy | Needed in production? |
|---|---|---|---|---|---|
| Workbook Builder | `medreich-mis-workbook-builder` | `medreich-workbook-builder:mis-v8` (269 MB) | 1 GiB, 1 gunicorn worker × 2 threads | **no** | **Yes** — one shared service |
| File Service | `medreich-mis-file-service` | `medreich-file-service:mis-v3` (242 MB) | 128 MiB | **no** | **Yes** — one shared service |
| n8n | `n8n` | `n8nio/n8n` 2.29.10 (2.47 GB) | none | **no** | **Yes** — orchestrator |
| SQL Server | `medreich-sqlserver` (dev only) | `mssql/server:2022` (2.35 GB), **Developer edition** | 4 GiB, `max server memory` 2,560 MB | unless-stopped | **Replaced by the customer's SQL Server 2022** |
| Finance UI + backend | Flask process `tools/mis_tester_ui` (not a container; not running at inspection) | Python 3.12 + pyodbc / ODBC Driver 18 | n/a | n/a | **Yes** — see §7 |
| Rollback containers (`…-v3…v7-rollback`, `…-v2-rollback`, `…-local-rollback`) | 9 stopped containers | same layers as above | n/a | n/a | **No** — preserved rollback evidence only; 20 kB writable layer each; never part of a production count |

Dev-host facts that matter for reading the numbers: Docker Desktop on Windows 11 with WSL2 (`.wslconfig`
memory = 10 GB, 16 logical CPUs), n8n bind-mounted from a Windows folder, host RAM 15.3 GB with Chrome/VS Code
running. **A shared dev n8n and SQL instance also serve Inventory**, so their container-level memory is not
MIS-attributable (see §3 notes).

---

## 3. Measured resource consumption

### 3.1 The monitored run [M]

One monitored **Direct RAW TB** run, period 2026-08 (same RAW TB + Budget bytes as the 14 Nov UI job `d2491d5e`,
SHA-256 `bd3893f3…1f5d`), through the production chain WF-4 (standalone pre-stage) → WF-6 → WF-1…WF-5 → Finalize.
Start 15:46:03 UTC, end 15:46:54 UTC → **51.5 s** wall clock.

Result: master `MED-MIS-20261114-154624-33cd0c`, `status=REVIEW`, `chain_completed=True`, `failure_count=0`,
`review_count=33`, output published, File Service / SQL / n8n hashes all matching (`MED_INDIA_MIS_August-2026_0beecea7.xlsx`,
288,288 bytes). WF-6 HTTP 29 s (SQL: 23 s). All six MIS workflows were `active=false` again afterwards. This re-run
reproduces an existing month's inputs, so no financial figure changed.

### 3.2 Per-container results [M]

CPU % is Docker's per-core figure (100 % = one core). 25 samples per container inside the run window (≈ 2 s apart),
9 idle samples before it.

| Container | Idle RAM | Idle CPU (avg / max) | **Run peak RAM** | **Run peak CPU** | Run avg CPU | CPU-seconds used in the run | Limit (headroom) |
|---|---:|---:|---:|---:|---:|---:|---|
| Workbook Builder | 105 MiB | 0.05 / 0.06 % | **109 MiB** | **105 % (≈ 1.0 core)** | 32 % | ≈ 16 | 1 GiB (≈ 9×) |
| File Service | 23 MiB | 0.00 / 0.02 % | **25 MiB** | 17 % | 1.7 % | ≈ 1 | 128 MiB (≈ 5×) |
| n8n | 510 MiB | 3.3 / 24.5 % | **619 MiB** | **208 % (≈ 2.1 cores)** | 33 % | ≈ 17 | none set |
| SQL Server (container) | 2.91 GiB | 3.8 / 4.6 % | **2.96 GiB** (+ 51 MiB) | **373 % (≈ 3.7 cores)** | 47 % | ≈ 24 | 4 GiB |
| **MIS total** | | | | | | **≈ 58 core-seconds** | |

Timeline (4 s bins): SQL bursts at t+4 s (112 %), t+32 s (373 %) and t+40 s (171 %); the builder runs
≈ 1 core in three short bursts; n8n stays ≤ 70 % between bursts. Builder + n8n together never exceeded ≈ 1.5 cores
in any bin. A 58 core-second job over 51 s is therefore **bursty and mostly waiting on sequential steps**, not CPU-bound.

Host (dev laptop, shared with Chrome/VS Code): CPU 39 % idle-state average / 37 % during the run / peak 82 %;
available RAM fell from ≈ 2.1 GB to a minimum of 0.9 GB (dev tools, not MIS); Docker VM (vmmemWSL) 1.6 → 2.05 GB.

### 3.3 Idle consumption (nothing running) [M]

Builder 105 MiB, File Service 23 MiB, n8n ≈ 470–510 MiB (0.3–3 % CPU; the 24 % idle maximum is a background poll
of unrelated dev workflows), SQL instance ≈ 2.9 GiB (buffer-pool cache, **shared with Inventory's database on
the dev instance**). The Flask UI was not running; two Python processes of 40–60 MB RSS were present but not
identified as the UI, so no UI figure is claimed.

### 3.4 Run durations [H, from the 14 Nov UI jobs]

| Mode | End-to-end | Stage detail |
|---|---|---|
| Direct RAW TB (2026-07 / 06 / 08) | 56 s / 155 s / 66 s | calculation 44–119 s, publication 10–16 s |
| Full SAP (2026-04, WF-0 reused) | 137 s | WF-0 9 s, assembly 20 s, calculation 73 s, publication 13 s |
| Full SAP with a fresh WF-0 | ≈ 3.2 min [E] | fresh WF-0.1 → 0.2 took 88 s on 14 Nov (attempt 2) + the same stages as above |

### 3.5 Gaps in the measurements [G]

| # | Gap | Why / how handled |
|---|---|---|
| G1 | **Full SAP mode (WF-0) was not resource-monitored.** | You chose the Direct run. Earlier documented builder intake peaks were 86 MiB (normal) and 170 MiB (3× year-end volume) [H, `deploy/Start-MisServices.ps1` header]. I treat Full SAP as ≤ 200 MiB builder / ≈ 700 MiB n8n [E]; confirm at the customer's monitored run. |
| G2 | **UI/backend memory not measured** (not started). | Estimated 100 MB [E] — a single-threaded Flask process plus pyodbc. |
| G3 | CPU peaks are **lower bounds**: sampling ≈ 2 s, so a burst shorter than that is under-read. | The 373 % SQL figure is therefore the minimum the burst reached. |
| G4 | Docker Desktop/WSL2 on a busy dev laptop, not the target Linux server. | Native Linux with no desktop apps should be no worse. |
| G5 | SQL RAM cannot be isolated per project on the dev instance. | MIS's own need is inferred from its database size (§5), not from the container's 2.9 GiB. |
| G6 | Before this session **no CPU/RAM peak had ever been recorded for any MIS run** (the 2026-11-03 memory report says so) and Docker logs hold no resource data. | The one monitored run above is the first measurement; the customer's run on their servers is the confirmation. |

---

## 4. Storage footprint and projected growth

### 4.1 Current footprint [M]

| Item | Size | Notes |
|---|---:|---|
| MIS images (builder + file service) | 269 MB + 242 MB | share base layers; rollback tags add no meaningful space |
| Container writable layers (MIS) | **≈ 20 kB each after the run** | builder and file service are stateless — peak temporary disk use during a run is negligible |
| n8n data directory | 2.5 GB | dev instance, **unpruned and shared with Inventory** — not MIS-attributable; enable execution pruning in production |
| File Service Input / Output / Intermediate / Reference | 11.6 / 4.4 / 5.5 / 3.0 MB | 56 / 23 / 68 / 3 files; Reference is a dev artefact, not needed in production |
| Repo evidence (`test-output`) / UI job results | 42 MB / 52 MB | 7–9 MB per UI job (copies of uploads + evidence JSON) |

### 4.2 Per-submission size [M/E]

| Mode | Input | Intermediate | Output | Evidence | Total |
|---|---:|---:|---:|---:|---:|
| Direct RAW TB | 0.24 MB RAW TB + 0.11 MB hand-off | 0.27 MB | 0.28 MB | ≈ 7 MB | **≈ 8 MB** |
| Full SAP | + FBL3N 1.6 MB, KE5Z 0.1 MB, TB 0.3 MB, WF-0.2 output | same | same | ≈ 9 MB | **≈ 13 MB** |

### 4.3 Projection [E]

Monthly close = 1 submission + up to 2 re-runs → **≤ 40 MB/month ≈ 0.5 GB/year** on the file server including
evidence (≈ 1 GB/year with backup copy). Ten years ≈ 5–10 GB. File Server: the proposed **+20 GB is sufficient**.

---

## 5. SQL Server assessment

| Item | Finding |
|---|---|
| Version / edition required | **SQL Server 2022** (tested 16.0.4305.5, compatibility level 160). Tests used **Developer edition — not licensed for production**. A licensed Standard is expected to be sufficient: a static scan of `sql/` found no Enterprise-only features (no CLR, linked servers, Agent jobs, partitioning, in-memory tables); the code does use ROW/PAGE data compression, `OPENJSON`, `STRING_AGG`, sequences — **[G] not yet proven by installing on Standard; do this at the first customer install.** |
| Existing customer SQL Server 2022 reusable? | **Yes**: one separate database (`MedreichMIS`), schemas `ref/run/stg/calc/ctl/out/mis`, two least-privilege logins. No other database or instance setting is touched. |
| MIS database size [M] | data file 576 MB allocated, **227.8 MB used** (197.7 MB in 97 tables); log 256 MB allocated, **10.3 MB used**. Recovery model SIMPLE in dev. |
| Growth [M/E] | **+3.9 MB per Direct run** (223.9 → 227.8 MB). After the 5 Nov retention clean-up (134.7 MB used) the database grew to 223.9 MB by 14 Nov through ≈ 11 submissions plus WF-0 loads and failed attempts. Expected production: ≤ 25 MB/month → **< 0.3 GB/year**. Provision **5 GB data + 2 GB log**; Inventory's 80 GB data/log volume is far more than needed. |
| Memory | The whole MIS working set (≈ 230 MB) fits in cache; **≈ 1–2 GB of buffer pool is enough**. The 6 GB assumption in the Inventory proposal is more than MIS needs. |
| CPU / window [M] | ≈ 24 core-seconds per Direct run, bursting to ≥ 3.7 cores for a few seconds. Total run: 51 s (Direct) to ≈ 3.2 min (Full SAP, fresh WF-0). **Request a 5-minute window per submission, not the 2 minutes assumed for Inventory**, plus an allowance for one re-run. MIS keeps default `MAXDOP = 0`; if contention matters, set database-scoped MAXDOP 4 (works in Standard). |
| Transaction log / backup | Log use is tiny (10 MB peak). The customer's standard — **FULL recovery with 15-minute log backups** — is compatible. **There is no SQL backup of the dev database today** (`msdb` empty) — a customer obligation, not an MIS defect. |
| Contention with other databases | Low and short: seconds-long CPU bursts, small I/O, a single sequential run. Run outside business hours, never concurrently with Inventory's monthly run. |

---

## 6. Comparison with the Inventory specification

| Tier | Inventory reference | MIS measured / estimated need | Headroom |
|---|---|---|---|
| Application server | 4 vCPU, 8 GB, 100 GB OS, 60 GB data | Builder 109 MiB peak + File Service 25 MiB + UI ≈ 100 MB [E] ≈ **0.25 GB** (limits set sum 1.3 GB); ≈ 1–1.5 cores; ≈ 0.5 GB images; < 1 GB/yr data | RAM > 30×, disk > 50× |
| n8n server | 4 vCPU, 6 GB, 80 GB OS, 30 GB data | n8n 619 MiB peak (Full SAP ≈ 700 MiB [E]); ≈ 2.1 cores for seconds; ≈ 2.5 GB image + data (pruned) | RAM ≈ 9×, CPU 2× |
| Combined VM | 4 vCPU, 12 GB, 80 GB data | ≈ 0.9 GB app + n8n; OS + Docker ≈ 2–3 GB [E]; CPU peak ≤ ≈ 3 cores if n8n and builder spiked together (never observed together) | RAM ≈ 3×; CPU adequate for a one-at-a-time job |
| SQL Server | existing; 4 vCPU + 6 GB free ≈ 2 min/month | ≈ 4 cores for seconds; ≈ 1–2 GB RAM; **3–5 min** per submission | fits; widen the window |
| File Server | existing + 20 GB | < 1 GB/yr (8–13 MB per submission) | > 20× |

---

## 7. Operational and infrastructure considerations

| Topic | Finding |
|---|---|
| Services that must stay running | SQL Server (shared), File Service, Workbook Builder, n8n and the Finance UI — all small at idle (§3.3). MIS workflows are `active=false` between runs and are activated/restored by the run driver. |
| Safe restart | Run state lives in SQL (`run.run`, `calc.wf6_*`) and per-job `job.json`; builder and File Service are stateless. A restart mid-run leaves that run RUNNING/INTERRUPTED — it is never auto-resumed or overwritten, and publication is exclusive-create/no-overwrite. |
| One concurrent run | **Enforced only in the Finance UI** (in-process lock + refusal if a WF-6 master started < 30 min ago is still RUNNING). Not enforced at n8n/SQL level, so two separate drivers could collide (global `ref.parameter` USD-rate update). [G] Operational rule: Finance runs only through the UI. |
| Docker limits | Builder 1 GiB (peak 109 MiB) and File Service 128 MiB (peak 25 MiB) are appropriate; builder could drop to 512 MiB. **n8n has no limit** → set ≈ 2 GiB. **No MIS container has a restart policy** → set `unless-stopped`. Do not use `deploy/Start-MisServices.ps1` (pins builder `mis-v3`; would downgrade `mis-v8`). |
| Windows dependency | **None at run time.** All images are `linux/amd64`. Excel COM / pywin32 appears only in `tools/verify/*` QA audits, never in the production path. The Finance UI/backend is Python (Flask + pyodbc, ODBC Driver 18) with **Windows paths hard-coded in one `CFG` dict** (`C:\Medreich-Replica\…`, `pipeline.py` lines 59–77; endpoints are all local `127.0.0.1`/`localhost`) and shells out to repo scripts; deploying it needs those paths edited and the ODBC driver on the app server (a configuration task, not extra infrastructure). |
| Internet access | **Not needed at run time.** No outbound HTTP in the builder, File Service or UI (local calls only); FX/USD rate is a manual parameter, not fetched. n8n's own telemetry/version checks fail with `ENOTFOUND` in the logs — disable them (`N8N_DIAGNOSTICS_ENABLED=false`). Ship images as an offline bundle. |
| AD authentication / reverse proxy | The UI has **no authentication** and binds `127.0.0.1`. Put it behind the customer's existing reverse proxy with AD sign-in (same as the Inventory proposal). No new server is required; the UI needs to accept proxy-forwarded identity — [G] application change to schedule. |
| Known inefficiency | WF-4 runs twice per submission (open item 1 in `ui-dual-mode-execution.md` §6). Included in the measured figures; fixing it would reduce run time and CPU. |

---

## 8. Options A, B and C

| | A — Separate app + n8n VMs | **B — Combined VM (recommended)** | C — Reuse existing servers |
|---|---|---|---|
| Spec | App 4/8/100/60 + n8n 4/6/80/30 | 4 vCPU / 12 GB / 80 GB data | Existing Inventory VMs, or other Medreich servers, hosting MIS as separate containers |
| Fits MIS? | Yes — heavily over-provisioned | **Yes** — ≈ 0.9 GB app+n8n peak in 12 GB | **Technically yes** if the VM has the free capacity: MIS adds ≈ 0.25 GB (app tier) and ≈ 0.7 GB (its own n8n) |
| Pros | Mirrors Inventory exactly | One VM, one backup, least cost | No new VM at all |
| Cons / conditions | Two extra VMs for a 51-second monthly job | Combined CPU peaks rely on sequential runs | Requires separate MIS containers, ports, volumes, Docker network, secrets and **its own n8n instance** (no shared n8n with Inventory); schedule MIS and Inventory runs **not at the same time**; Linux Docker host and SQL 2022 confirmed first |
| Verdict | Not needed | **Minimum if a new VM is requested** | **Preferred if Medreich IT confirms capacity** — no additional infrastructure |

Option C cannot be finalised from this repository: I have no inventory of Medreich's servers. It is decided by
the answers in §9.

---

## 9. Gaps, risks and what Medreich IT must confirm

| # | Item | Risk / action |
|---|---|---|
| R1 | Full SAP mode and UI memory not measured (G1, G2) | Low — do one monitored month-end run on the customer servers (same sampling method) and record it. |
| R2 | Peaks under-read at 2 s sampling (G3) | Low — SQL could reach all 4 cores briefly; do not co-schedule other heavy jobs. |
| R3 | Standard edition untested | Run all migrations and one full run on the customer's Standard instance before sign-off. |
| R4 | UI has no authentication and hard-coded Windows paths | Medium — application task: proxy/AD integration and path config. |
| R5 | No MIS container restart policy; n8n unlimited | Low — set at deployment. |
| R6 | One-run-at-a-time enforced only by the UI | Low — operational rule + UI-only access. |
| R7 | n8n data growth (dev 2.5 GB unpruned) | Low — enable execution pruning; dedicated MIS n8n instance. |
| R8 | No SQL backup in dev | Customer standard backup (FULL + 15-min log) covers it. |
| R9 | Time window | Ask SQL owner for **5 minutes** (not 2) of 4 vCPU / ≥ 2 GB per submission. |

---

## 10. Final table for Medreich IT confirmation

**Recommendation: no additional VM. Host MIS on the existing infrastructure.**

| Component | MIS requirement | Where it runs | Confirm |
|---|---|---|---|
| Application tier (Finance UI + backend, Workbook Builder, File Service) | ≈ 0.25 GB RAM, ≤ 1.5 vCPU, ≈ 1 GB disk; Linux Docker + Python 3.12 + ODBC Driver 18 | Existing application server (4 vCPU / 8 GB / 100 GB OS / 60 GB data) **or** the combined VM | ☐ Linux (or Docker-capable) host and Docker allowed |
| n8n (dedicated MIS instance) | ≈ 0.7 GB RAM, ≤ 2 vCPU peak; 2 GiB limit; pruning on; telemetry off | Existing n8n server (4 vCPU / 6 GB) **or** the combined VM (4 vCPU / 12 GB / 80 GB) | ☐ separate MIS n8n instance, ports and credentials |
| SQL Server | **SQL Server 2022**, licensed edition (not Developer); new database `MedreichMIS`; 5 GB data + 2 GB log; ≈ 1–2 GB buffer pool; 4 vCPU for ≈ 5 min per submission | Existing customer SQL Server 2022 | ☐ version/edition ☐ window ☐ backup (FULL + 15-min log) |
| File Server | Separate MIS Input / Output / Intermediate folders; < 1 GB/year; +20 GB is ample; backup | Existing File Server | ☐ share + service account |
| Network / access | HTTPS to the UI via reverse proxy with AD sign-in; internal ports between app tier, n8n, SQL (1433) and the file share; **no internet at run time** | Existing reverse proxy | ☐ proxy/AD ☐ firewall rules |
| Scheduling | One MIS run at a time; not concurrent with Inventory's monthly run | — | ☐ agreed monthly window |
| Monitoring | One monitored month-end run (CPU/RAM per container, SQL window) on the customer servers | — | ☐ date |

**Evidence summary:** one monitored end-to-end run (51.5 s, REVIEW, 0 failures) measured builder 109 MiB / 1 core,
File Service 25 MiB, n8n 619 MiB / 2.1 cores, SQL ≈ 24 core-seconds with ≥ 3.7-core bursts; MIS database 228 MB used,
+3.9 MB per run; files < 1 GB/year. Full SAP mode and the UI process remain estimated until the customer run.
