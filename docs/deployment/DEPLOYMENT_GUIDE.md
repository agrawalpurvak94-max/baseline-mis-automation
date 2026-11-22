# MIS On-Prem Deployment Guide (Phase B2)

This guide covers installing and operating the two MIS-managed Docker services (Workbook Builder,
File Service) on a customer's own infrastructure. It does **not** cover installing SQL Server or
n8n themselves -- those are the customer's own existing infrastructure (or, for n8n, an optional
minimal instance this project can also start -- see §5).

**Customer responsibilities** (not provided by this repository): SQL Server itself (any edition
that supports the project's T-SQL; migrations are applied via `sql/migrate/Invoke-MisMigrate.ps1`
-- not run as part of this guide, a separate DBA step), the host/VM that runs Docker, network
access between that host and SQL Server, and -- unless using the optional minimal n8n (§5) --
their own existing n8n instance and its network reachability to the MIS services.

**MIS application responsibilities**: the two Docker services and their `docker-compose.yml`
(`deploy/docker-compose.yml`), the Finance UI (a local Python process, not containerized), the
n8n workflow JSON files to import (`n8n/workflows/*.json`), and this documentation.

## 1. Prerequisites

- Docker Engine + Docker Compose v2 (`docker compose version`) on the host that will run the two
  MIS services.
- Network connectivity from that host to the customer's SQL Server (for the Finance UI and for
  n8n's own SQL credential, not for the two Docker services -- neither talks to SQL directly).
- An existing n8n instance reachable from that same Docker host, **or** the decision to use the
  optional minimal n8n instead (§5) -- not both.
- Two TLS certificate/key pairs (self-signed is fine for an internal on-prem link) and two
  API-key files, one pair/key per service -- generate these once at install time; never reuse a
  key across services or environments.
- Python 3.12+ and the project's own dependencies on one workstation, for the Finance UI
  (`tools/mis_tester_ui`), which stays outside Docker (§6).

## 2. Required environment variables

Copy `.env.example` (repo root) to `.env` and fill in every placeholder. Summary (full detail and
comments are in the file itself):

| Variable | Purpose |
|---|---|
| `WBB_IMAGE`, `FAS_IMAGE` | Explicit, versioned image tags (never `latest`) -- see `docs/deployment/IMAGE_VERSIONING.md`. |
| `FILES_ROOT_HOST` | The customer's real Input/Output/Intermediate file tree (a host directory). |
| `CERTS_DIR` | Directory holding `workbook-builder.crt/.key` and `file-service.crt/.key`. |
| `WBB_API_KEY_FILE`, `FAS_API_KEY_FILE` | Per-service API-key files. |
| `WBB_HOST_PORT`, `FAS_HOST_PORT` | Host ports the two services are published on (default 18444/18443). |
| `N8N_IMAGE`, `N8N_HOST`, `N8N_PROTOCOL`, `N8N_TIMEZONE`, `N8N_HOST_PORT`, `N8N_ENCRYPTION_KEY` | Only consumed with `--profile with-n8n` (§5); irrelevant if using an existing n8n. |
| `BUILD_COMMIT`, `BUILD_DATE` | Optional traceability labels baked into the image at build time (§4 of `IMAGE_VERSIONING.md`). |

`.env` itself is git-ignored -- never commit it.

## 3. SQL Server connection configuration

SQL Server is **not** part of `docker-compose.yml` -- it is the customer's own existing instance,
and neither MIS Docker service connects to it directly (the Workbook Builder is stateless; the
File Service only moves files). SQL connectivity is needed by:
- **n8n's own credential store** (a standard n8n "Microsoft SQL Server" or generic ODBC credential,
  configured inside n8n itself when importing the workflows -- not a file in this repository).
- **The Finance UI and admin PowerShell tooling**, which read a connection-details file following
  this project's existing convention (see `sql/tools/MisSqlClient.psm1`'s `New-MisConnection`) --
  create that file at install time with the customer's real server/database/login, and point the
  relevant script's `-SecretsFile` parameter at it. **Do not** rely on that script's own default
  path (`C:\Medreich-MIS-Dev\repo\secrets\...`) on a customer machine -- it is a leftover
  development-laptop default and will not exist; always pass the real path explicitly.
- Never put SQL credentials in `.env` or any file this guide has you commit.
- **Only SQL-login authentication (username + password) is implemented anywhere in this codebase**
  (`sql/tools/MisSqlClient.psm1`'s `New-MisConnection` builds a `SqlCredential` from `Login`/
  `Password`; `tools/mis_tester_ui/pipeline.py` builds a `UID=...;PWD=...` ODBC string the same
  way). **Windows/integrated authentication is not supported** -- do not configure for it.
- **Fixed in Phase B2.2:** `MisSqlClient.psm1`'s `New-MisConnection` (and
  `sql/migrate/Invoke-MisMigrate.ps1`'s own separate check) previously hard-refused any database
  name other than the literal `MedreichMIS_Dev` -- a development-laptop assumption, not a real
  constraint of the SQL schema. Both now validate against a configurable `$DatabaseName`, sourced
  from `$env:MIS_SQL_DATABASE` if set, else the backward-compatible `MedreichMIS_Dev` default. Set
  `MIS_SQL_DATABASE` in the environment (or pass `-DatabaseName` directly) to point at a
  differently-named customer database; every connection this module builds, and the migration
  runner's own post-connect check, uses the same configured value consistently. The secrets file's
  own `Database=` line must still match whatever value is configured -- the check now confirms the
  two agree on the *configured* name, not an inability to be anything but one specific dev name.

## 4. Existing n8n connection configuration

The two MIS services are passive HTTP servers: **n8n calls into them**, they never call n8n. So
"connecting an existing n8n" means pointing that n8n's HTTP-request nodes at the two services'
real URLs -- nothing in `docker-compose.yml` needs to know about n8n's existence in this case.

**Phase B2.2 (implemented):** every shipped workflow JSON (`n8n/workflows/*.json`)'s one config/Set
node per workflow (named e.g. `Load WF-1 Config`) now reads both service URLs from the environment,
with a fallback that preserves the exact prior Docker-DNS literal when nothing is overridden:

```
={{ $env.MIS_BUILDER_URL || 'https://medreich-mis-workbook-builder:8443' }}
={{ $env.MIS_FILE_SERVICE_URL || 'https://medreich-mis-file-service:8443' }}
```

- **Mode B (bundled n8n)**: `deploy/docker-compose.yml`'s `n8n` service and `.env.example` already
  set `MIS_BUILDER_URL`/`MIS_FILE_SERVICE_URL` to these exact same literals, so nothing changes --
  the fallback is what fires either way.
- **Mode A (customer's existing n8n)**: set the same two variables in that n8n's **own** environment
  to its real reachable URL for each service (e.g. the Docker host's LAN address plus the services'
  published ports `WBB_HOST_PORT`/`FAS_HOST_PORT` from `.env`, or a reverse-proxied hostname) -- no
  Docker-network join, no `/etc/hosts` hack, no per-node edit required.

**Security caveat -- a customer-administrator decision, not something this package does
automatically:** this mechanism depends on the customer's n8n permitting `$env` access inside node
expressions. Self-hosted n8n has long supported `{{ $env.VAR }}` in any expression field, but the
environment variable `N8N_BLOCK_ENV_ACCESS_IN_NODE` can disable it -- `false` (allowed) is the
common self-hosted default, but a security-hardened install, n8n Cloud, or (per the customer's own
policy) an n8n 2.x instance may set it to `true`. **This project never sets or recommends setting
`N8N_BLOCK_ENV_ACCESS_IN_NODE=false`** on a customer's existing n8n -- that remains the customer
administrator's own call, made against their own security policy, and was not and could not be
verified against a real customer n8n instance in this work (flag it as a pre-cutover check with the
customer's IT team).

**Supported alternative, if `$env` access is blocked or declined:** because each workflow's URL
configuration is already isolated to its one Set node, a customer who cannot permit `$env` access
simply edits that **one node's** two literal values per workflow to their real service URL --
**10 edits total** (one node x 10 workflows), not a search through every HTTP-request node. This is
a documented manual-configuration fallback, not a new mechanism to build or maintain. **This
env-var mechanism is the default/recommended path, conditional on the customer's n8n security
policy -- it is not claimed to be universally compatible; the per-workflow Set-node edit above is
the fallback that always works regardless of that policy.**

## 5. Optional n8n setup

Only if the customer has no existing n8n:

```
docker compose -f deploy/docker-compose.yml --env-file .env --profile with-n8n up -d
```

This starts a minimal, pinned-version n8n (`N8N_IMAGE`) alongside the two MIS services, already
on the same `mis-net` network (so the container-DNS names in §4 resolve without any extra step).
Set `N8N_ENCRYPTION_KEY` once at install time and never change it afterward (changing it makes
every stored credential unreadable). Its data (workflows, credentials, execution history) lives in
the named Docker volume `medreich-mis-n8n-data`, which survives `docker compose down` (only an
explicit `down -v` would remove it -- never run that against a real installation). Import the 12
workflow JSON files via n8n's own UI or CLI after first start.

## 6. Starting MIS services

```
cd deploy
docker compose --env-file ../.env up -d                      # Workbook Builder + File Service
docker compose --env-file ../.env --profile with-n8n up -d   # + optional n8n, if used
docker compose --env-file ../.env ps                          # confirm both show "healthy"
```

Start the Finance UI separately, on whichever workstation will run the monthly job (it is a local
process, not a container): `Run MIS Tester.bat` under `tools/mis_tester_ui/` (binds to
`127.0.0.1:5151` by design -- see §9).

The Finance UI finds its own checkout from the location of `pipeline.py`. Its defaults match the pilot
workstation (`C:\Medreich-Replica\...`); on any other machine set these environment variables before
starting it (all optional):

| Variable | Meaning |
|---|---|
| `MIS_REPO_DIR` | the checkout (default: derived from the file's own location) |
| `MIS_INPUT_DIR` | the File Service `Input` folder the UI stages uploads into |
| `MIS_FAS_BASE_URL`, `MIS_WBB_BASE_URL` | File Service / Workbook Builder URLs as seen from the UI host |
| `MIS_FAS_KEY_FILE`, `MIS_FAS_CERT_FILE` | File Service API key file and CA certificate |
| `MIS_N8N_KEY_FILE`, `N8N_BASE_URL` | n8n API key file and base URL |

The SQL connection comes from `secrets/mis_dev_app.connection.txt` (never committed). Database objects are
created and updated with `sql/migrate/Invoke-MisMigrate.ps1` (**keep the `.sql` files' line endings as
committed: the migration journal hashes the raw bytes**). The Workbook Builder image is built from
`services/mis_workbook_builder/Dockerfile.mis`; `deploy/docker-compose.yml` takes the image tags from `WBB_IMAGE` / `FAS_IMAGE` in `.env`, so a customer install
uses the release's own tag, not the pilot's `mis-v*` tags. `deploy/Start-MisServices.ps1` is a **pilot-only,
legacy** script (it recreates the containers and pins old `mis-v2`/`mis-v3` tags): do not use it on a customer
install, and do not run it on the pilot either; use `deploy/Start-MIS-Pilot.ps1` there.

## 7. Running the monthly MIS process

1. Confirm both MIS services report healthy (`docker compose ps`).
2. Either run the process from n8n directly (trigger `MIS-WF-0.1`/`MIS-WF-0.2` for Full-SAP mode,
   or `MIS-WF-1` directly for Direct-RAW-TB mode, then `MIS-WF-6` to finalize), or drive it from
   the Finance UI, which wraps the same n8n calls with a guided workflow and the dual operating
   modes documented in CLAUDE.md §5.1-§5.6.
3. Manual Entries: in both run forms of the Finance UI there is an optional **Manual Entries file** field
   (with a template download beside it) for the **current month only**. It is checked at "Check files" and
   stored in SQL as a new immutable input set when the run starts. With no file, the previous month's
   values are carried forward and the review page asks Finance to acknowledge that. The generated
   workbook's `Manual Entries` tab shows the values that were used.
4. Run control: **one active run and one current report per reporting period**. Starting a period that
   already has a published report is refused until Finance uses **Delete / supersede...** in Run History
   (a reason is required; nothing is erased, the old workbook is simply no longer offered). The same rule
   is enforced in SQL, so a direct call to the n8n workflows cannot bypass it
   (`docs/migration/run-control-webhook-guard-2026-11-22.md`).
5. Confirm the final workbook was published to the File Service's `Output` zone
   (`FILES_ROOT_HOST/Output/`) before considering the run complete.

## 8. Stopping services safely

```
docker compose --env-file ../.env down
```

This stops and removes the containers but **keeps** `FILES_ROOT_HOST` (a host directory, never
touched by `down`) and the optional n8n's named volume (unless `-v` is explicitly added -- never
do that against a real installation). Stopping is safe between monthly runs; nothing here is
configured to restart automatically (no `restart: always`), matching the project's documented
pilot operating model.

## 9. Persistent data locations

| What | Where | Survives `docker compose down`? | Survives `down -v`? |
|---|---|---|---|
| Input/Output/Intermediate workbooks | `FILES_ROOT_HOST` (host directory, bind-mounted) | Yes -- not a Docker volume at all | Yes |
| TLS certs / API keys | `CERTS_DIR`, `WBB_API_KEY_FILE`, `FAS_API_KEY_FILE` (host files, read-only mounts) | Yes | Yes |
| SQL data (all run history, manual-entry sets, reference tables) | The customer's own SQL Server, entirely outside Docker | Always (not a container at all) | Always |
| Optional n8n workflows/credentials/execution history | Named volume `medreich-mis-n8n-data` | Yes | **No -- `down -v` deletes it** |
| Workbook Builder's own state | None -- stateless, nothing to persist | N/A | N/A |

Finance UI access: `http://127.0.0.1:5151` on whichever single workstation runs it, no
authentication, by explicit design (its own module docstring: "Local use only... has no login").
This is the shipped default; binding it to a shared network address or adding authentication is a
deliberate customer decision this guide does not make for them (see §10 if a customer's security
team asks why local-only was chosen as the default).

## 10. Backup and restore

- **SQL Server**: use the customer's own existing backup/restore process for the `MedreichMIS`
  database -- nothing in this repository replaces it. A fresh install applies
  `sql/migrate/Invoke-MisMigrate.ps1 -Mode Apply` against an empty database (migrations V0001
  through the latest are sequential with no gaps, confirmed in this phase).
- **MIS files**: back up `FILES_ROOT_HOST` with the customer's standard file-server backup
  process (it is an ordinary directory tree).
- **Optional n8n**: back up the `medreich-mis-n8n-data` volume (`docker run --rm -v
  medreich-mis-n8n-data:/data -v $(pwd):/backup alpine tar czf /backup/n8n-data.tgz /data`, or the
  customer's own volume-backup tooling) before any n8n version upgrade or `down -v`.
- **Certs/API keys**: back up `CERTS_DIR` and the two key files alongside normal secrets-management
  practice; rotating an API key requires updating both the key file and nothing else (services
  re-read it per request, no restart needed for the File Service's/Workbook Builder's own routes
  -- confirm this per the actual code path before relying on it operationally, since both guard()
  implementations do read the file fresh each request, but verify no caching layer was added
  later).

## 11. Basic troubleshooting and recovery

- **Service shows unhealthy**: `docker compose logs workbook-builder` / `file-service` -- most
  commonly a missing/misnamed cert file (`CERTS_DIR` must contain exactly
  `workbook-builder.crt/.key` and `file-service.crt/.key`) or a wrong `*_API_KEY_FILE` path.
- **n8n can't reach a MIS service**: see §4's networking constraint -- check `mis-net` membership
  first.
- **A monthly run is interrupted (container stopped mid-run, host rebooted)**: the project's
  existing idempotent SQL design already handles this -- each phase's run row
  (`calc.wfN_result`/`run.run`) stays at its last terminal state; re-running the same period's
  workflow resumes safely rather than duplicating or corrupting data (CLAUDE.md's documented
  "idempotent-finish pattern"). Restart the two Docker services (§6) and re-trigger the workflow;
  no manual SQL cleanup is expected to be needed.
- **"Which image produced this month's report?"**: `docker inspect
  medreich-mis-workbook-builder --format '{{.Config.Image}}'` plus the OCI labels described in
  `docs/deployment/IMAGE_VERSIONING.md`.
