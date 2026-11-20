# MIS Automation

Automated monthly MIS (Management Information System) reporting: ingests SAP exports or a
pre-built Raw Trial Balance plus a Budget workbook, runs the consolidation/reconciliation/mapping
logic in SQL Server, and publishes a formula-traced, pivot-table-backed Excel workbook — the same
10-tab report format the business has used by hand, now generated deterministically and
auditably. n8n orchestrates each stage; no business logic lives in n8n itself.

## What it does

- **Two operating modes.** *Full SAP mode*: FBL3N + KE5Z + a SAP Trial Balance (A:M) + Budget are
  validated and assembled into a Raw Trial Balance first (WF-0.1 → WF-0.2). *Direct mode*: a
  customer already holds a Raw TB + Budget workbook and skips straight to the main pipeline.
- **The main pipeline (WF-1 → WF-6)**: input validation → TB classification → GL mapping,
  currency and budget ingestion → the consolidated PL INR report → plant-level reporting → a
  master orchestrator that reconciles every stage and assembles/publishes the final workbook.
- **Manual Entries live inside the generated workbook.** Nothing is uploaded back into the
  system — the customer types this month's few manual adjustment values directly into the
  workbook's own `Manual Entries` tab, and every dependent sheet's formulas pick them up live.
  Carry-forward from the prior month is explicit and visible, never silent.
- **Every reported number is a live Excel formula or a genuine native PivotTable** — never a
  pasted value — so the business can trace any figure back to its source rows.

## Main components

| Component | What it is | Where |
|---|---|---|
| Workbook Builder | Stateless Flask service that builds/validates each phase's Excel content | `services/mis_workbook_builder/` |
| File Service | Thin HTTPS file-transfer service (Input/Output/Intermediate zones) | `services/mis_file_service/` |
| n8n workflows | Orchestration only — calls SQL procedures and the two services above, no business logic in any node | `n8n/workflows/*.json` (+ deterministic generators in `n8n/build_mis_wf*.py`) |
| SQL Server | The actual business-processing engine — deterministic, auditable calculations | `sql/migrations/`, `sql/repeatable/` |
| Finance UI | A local, single-workstation operator UI driving the same pipeline (no auth, binds to `127.0.0.1` by design) | `tools/mis_tester_ui/` |

Architecture: **n8n as a thin orchestrator, SQL Server as the business-processing engine, a
dedicated workbook-builder service for Excel output** — no business logic in n8n Code nodes, and
every number traceable to a formula or a real pivot, never a pasted constant.

## Supported deployment model

- **SQL Server**: the customer's own existing instance. Not bundled, not run in Docker by this
  project. SQL-login authentication only (see "SQL Server requirements" below).
- **n8n**: either the customer's own existing instance (workflows are imported into it), or, only
  if they have none, a minimal n8n container this project can start alongside its own services
  behind an opt-in Compose profile.
- **Workbook Builder + File Service**: the two services this project owns, run as Docker
  containers via `deploy/docker-compose.yml`, started only when a monthly run is needed — nothing
  here is designed to run 24/7.
- **Finance UI**: a local Python process on whichever single workstation drives the monthly run;
  not containerized.

See `docs/deployment/DEPLOYMENT_GUIDE.md` for the full guide and
`docs/deployment/DEPLOYMENT_CHECKLIST.md` for a step-by-step customer IT checklist.

## Customer infrastructure prerequisites

- Docker Engine + Docker Compose v2 on one host for the two MIS services.
- Network reachability from that host to the customer's SQL Server, and from the customer's n8n
  (existing or bundled) to the two MIS services.
- An existing n8n instance, **or** the decision to use the bundled one (not both).
- Two self-signed (or internal-CA) TLS cert/key pairs and two API keys, generated once at install
  time.
- Python 3.12+ on one workstation, for the Finance UI.

## Configuring `.env`

Copy `.env.example` (repo root) to `.env` and fill in every placeholder — image tags, the file-tree
root, cert/key-file paths, service ports, and (only if using the bundled n8n profile) its image,
host, timezone and encryption key. `.env` itself is git-ignored and must never be committed; only
`.env.example` is tracked. Full field-by-field detail: `docs/deployment/DEPLOYMENT_GUIDE.md` §2.

## Using an existing file server

The File Service only needs a single host directory (`FILES_ROOT_HOST` in `.env`) containing
`Input/`, `Output/`, and `Intermediate/` subfolders — it does not care whether that directory sits
on a Windows SMB share, a Linux NFS/CIFS mount, or a local disk; mounting the customer's existing
share onto the Docker host OS is an OS-level step done once, outside Docker, and
`FILES_ROOT_HOST` then just points at the already-mounted path. See
`docs/deployment/DEPLOYMENT_GUIDE.md` §1/§9 and `deploy/Test-MisDeploymentPaths.ps1` (a
verification script that checks the configured root and its three zones exist and are writable).

## Connecting an existing customer n8n

All 10 current workflows already centralize both MIS service URLs into one config node per
workflow, which reads `MIS_BUILDER_URL` / `MIS_FILE_SERVICE_URL` from the environment with a
fallback that preserves the bundled-n8n default exactly when unset. Point the customer's own n8n
environment at the two services' real reachable URLs — no Docker-network join, no per-node
editing, no `/etc/hosts` hack required, **provided** that n8n permits `$env` access inside node
expressions (a customer-administrator decision, governed by `N8N_BLOCK_ENV_ACCESS_IN_NODE` — this
project never sets or recommends setting it). If that access is blocked or declined, each
workflow's *one* config node can instead be edited directly with the real URLs (10 edits total,
not a search through every node) — a documented, always-works fallback. Full detail, including
the exact mechanism and its security caveat: `docs/deployment/N8N_URL_CENTRALIZATION.md` and
`DEPLOYMENT_GUIDE.md` §4.

## Deploying the optional bundled n8n

Only if the customer has no existing n8n:

```
docker compose -f deploy/docker-compose.yml --env-file .env --profile with-n8n up -d
```

A minimal, version-pinned n8n starts alongside the two MIS services on the same Docker network;
its workflows/credentials/execution history persist in a named volume that survives `down` (never
`down -v` against a real installation). Detail: `DEPLOYMENT_GUIDE.md` §5.

## SQL Server requirements

Any SQL Server edition that supports this project's T-SQL. **Only SQL-login (username/password)
authentication is implemented anywhere in this codebase — Windows/integrated authentication is
not supported.** The database name itself is configurable (`$env:MIS_SQL_DATABASE`, defaulting to
the development default `MedreichMIS_Dev` for backward compatibility) rather than hardcoded.
Migrations are applied in order (`sql/migrate/Invoke-MisMigrate.ps1 -Mode Apply`) against an empty
database — see `DEPLOYMENT_GUIDE.md` §3/§10.

## Running tests

```
pytest -q --tb=short
```

Runs the offline suite only (no SQL Server, Docker, or n8n connection required or attempted — a
guard in `tests/conftest.py`/the project's test convention keeps offline tests free of
`subprocess`/SQL/Docker imports). Tests under `tests/live_*` and `tests/real_dev/*` are separate,
on-demand live-integration suites that need a reachable SQL Server/Docker/n8n instance — never run
these against a customer's live environment without the customer's own knowledge, since they
exercise real connections.

## Deploying and updating a release

Image tags are explicit and versioned (`<image>:standalone-<semver>`, never `latest`) — see
`docs/deployment/IMAGE_VERSIONING.md` for the full tag scheme, how a new approved release gets a
version bump, and how to identify exactly which image (and git commit, via baked-in OCI labels)
produced a given monthly run's workbook.

## Backup and recovery basics

- **SQL Server**: the customer's own existing backup/restore process for the database — nothing
  here replaces it.
- **MIS files**: `FILES_ROOT_HOST` is an ordinary directory tree; back it up with the customer's
  standard file-server backup process.
- **Bundled n8n (if used)**: back up its named Docker volume before any upgrade.
- An interrupted monthly run is safe to resume — every stage's run row keeps its last terminal
  state in SQL, and re-running the same period picks up from there rather than duplicating or
  corrupting data.

Full detail: `docs/deployment/DEPLOYMENT_GUIDE.md` §10–§11.

## Developer / internal setup vs. customer deployment

This repository mixes two audiences:

- **Customer deployment** — everything above, `deploy/`, `docs/deployment/`, `.env.example`,
  `services/`, `n8n/workflows/`, `sql/`. This is what a customer's IT team actually installs and
  runs.
- **Internal engineering history** — `CLAUDE.md` and `docs/migration/*.md` are this project's own
  running engineering log (design decisions, defects found and fixed, live-validation evidence
  across every phase). They're kept for traceability and are not required reading to deploy or
  operate the product; a customer's IT team can safely ignore them.

No real credential, customer server name, or financial figure appears anywhere in this repository
— every example in `.env.example` and the deployment docs uses a clearly labeled placeholder.

## Project scope note

On-Prem MIS Automation is a strictly separate project from the Google-MIS Automation and
Inventory Automation projects it was developed alongside. Only three architectural principles are
shared across those projects (n8n as a thin orchestrator, SQL Server as the business-processing
engine, a dedicated workbook-builder service) — no workflow, SQL object, test fixture,
configuration, or business rule is shared, and none of this repository's history or content
originates from either of those other projects.
