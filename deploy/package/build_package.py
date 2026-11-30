"""Build a self-contained, offline MIS customer installation package.

Assembles the exact artifacts needed to install the On-Prem MIS Automation stack on a customer's
own Windows Server, with NO internet access required at install time: the two real, live-tested
Docker images (not a rebuild -- `docker save` of what is actually running and has been verified,
`medreich-workbook-builder:mis-v16` + `medreich-file-service:mis-v3`), and n8n -- MANDATORY, not
optional, for this package: the customer (Medreich) has no existing n8n instance of their own, so
the bundled n8n image is always included. Pinned to **2.29.10** -- corrected 2026-11-27 from a
stale, never-tested `1.70.3` default in `deploy/docker-compose.yml`/`.env.example` to the version
this project's own 8 live workflows were actually built and live-verified against (confirmed via
`docker exec n8n n8n --version` on the real pilot container; independently corroborated by
`docs/migration/mis-infrastructure-sizing-assessment.md`). Also includes the SQL bootstrap + every
versioned/repeatable migration, all 12 n8n workflow JSON files (with the package's own INSTALL.md
stating plainly which 8 are live/import-worthy and which 4 are superseded/legacy and must NOT be
imported), the Finance UI, configuration templates, startup/shutdown scripts, documentation, and a
SHA-256 manifest of every file in the package (images included).

Deliberately does NOT invoke `docker build` -- every image shipped is the exact image already
running and verified in this project's own live pilot, identified by tag AND image ID so the
package's own verification step can catch a silent re-tag. Deliberately does NOT build an EXE
(a later, separate step once this installation process itself is proven).

Usage (from the repo root):
    python deploy/package/build_package.py --version 1.0.0 --out-dir <dir> [--skip-images]
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

WBB_IMAGE = "medreich-workbook-builder:mis-v16"
FAS_IMAGE = "medreich-file-service:mis-v3"
# 2026-11-27: 2.29.10, not the stale 1.70.3 docker-compose.yml/.env.example used to default to --
# the version this project's n8n workflows were actually built and live-verified against.
N8N_IMAGE = "docker.n8n.io/n8nio/n8n:2.29.10"

# n8n is MANDATORY for this package (the customer has no existing n8n of their own) -- the 12
# workflow files under n8n/workflows/ split into 8 LIVE ones (import these) and 4 superseded/
# legacy ones (do NOT import -- 2 are a dead v1 design, confirmed incompatible with n8n's
# N8N_BLOCK_ENV_ACCESS_IN_NODE guard; 2 are an earlier OPMIS-* generation, unrelated).
LIVE_WORKFLOWS_IMPORT_ORDER = [
    "MIS-WF-0.1 v2 - SAP Input Processing.json",
    "MIS-WF-0.2 v2 - RAW TB Build, Reconciliation & Release.json",
    "MIS-WF-1 - Inputs.json",
    "MIS-WF-2 - TB Current Month.json",
    "MIS-WF-3 - Mapping Currency Budget.json",
    "MIS-WF-4 - Aggregation Report Generation.json",
    "MIS-WF-5 - Plant-Level Reporting.json",
    "MIS-WF-6 - Master Orchestrator.json",   # import LAST; it Executes WF-1..WF-5 by reference
]
LEGACY_DO_NOT_IMPORT = [
    "MIS-WF-0.1 - SAP Input Processing.json",   # v1, superseded by the v2 file above; still uses
    "MIS-WF-0.2 - RAW TB Build, Reconciliation & Release.json",   # the $env pattern n8n 2.29.10 blocks
    "OPMIS-WF-0.1 - SAP Input Processing.json",   # earlier generation, unrelated to MIS service URLs
    "OPMIS-WF-0.2 - RAW TB Build, Reconciliation & Release.json",
]
N8N_CREDENTIALS_NEEDED = [
    ("Medreich MIS File Service API Key", "httpHeaderAuth", "Header name X-API-Key, value = the trimmed contents of FAS_API_KEY_FILE"),
    ("Medreich MIS Workbook Builder API Key", "httpHeaderAuth", "Header name X-API-Key, value = the trimmed contents of WBB_API_KEY_FILE"),
    ("Medreich MIS – Dev", "Microsoft SQL Server", "Server/database/login/password = the mis_n8n_app connection -- see sql/bootstrap output"),
]

# Deliberately excluded from the Finance UI copy: transient run state and dev artefacts, never
# customer-package content (a fresh customer install starts with none of this).
UI_EXCLUDE_NAMES = {"__pycache__", "results", "logs", "app_server.log", "app_server.err.log", "mis-ui.pid"}

# The Finance UI is NOT self-contained, and packaging only `tools/mis_tester_ui` shipped a UI that
# could not even start. `pipeline.py` derives the repo root from its own location (three levels up)
# and puts `<repo>/tools` and `<repo>/services/mis_workbook_builder` on sys.path, then imports from
# both; it also launches two scripts BY PATH under that root, with cwd=<repo>
# (`tools/run_five_month_e2e_live.py` for WF-1..WF-6, `tests/live_n8n/mis_wf0_live.py` for WF-0).
#
# Found 2026-11-30 by extracting the shipped 1.0.0 package and simply importing it:
#     ModuleNotFoundError: No module named 'input_layout'
# -- 16 modules short. No check had ever started the packaged UI; verify_package.py compared file
# lists and hashes against the manifest the build itself wrote, so a missing dependency was
# invisible to it. verify_package.py now imports the packaged UI (see IMPORT SMOKE TEST there).
#
# The package therefore MIRRORS THE REPO LAYOUT for exactly the modules the UI needs at runtime,
# so pipeline.py's own path derivation resolves with no environment variable and no code change.
# The list is the transitive import closure of the UI plus those two subprocess entry points; if a
# module is added to that graph later, the build FAILS LOUDLY here rather than shipping it broken.
UI_RUNTIME_MODULES = {
    "tools": ["input_layout.py", "raw_tb_assembly.py", "sap_tb_normalise.py", "splice_budget_sheet.py",
              "run_five_month_e2e_live.py", "run_ui_job_headless.py"],
    os.path.join("services", "mis_workbook_builder"): [
        "mis_format_profile.py", "mis_sap_stream.py", "mis_wf0_raw_tb.py", "mis_wf1_inputs.py",
        "mis_wf4_workbook.py", "mis_wf5_workbook.py", "mis_wf6a_manual_entries.py",
        "mis_wf6a_mapping.py", "mis_wf6a_pl_bs.py", "mis_wf6a_pl_statements.py",
        "mis_wf6a_plant_sheets.py", "mis_wf6a_tb_current_month.py"],
    os.path.join("tests", "live_n8n"): ["mis_wf0_live.py", "n8n_live.py"],
    # mis_wf0_live.py (the WF-0 driver the UI launches for Phase 0) imports these at MODULE level,
    # and n8n_live.py imports build_opmis. Missed on the first pass because the closure was computed
    # without n8n/ on the search path, so they looked like third-party packages. Without them Phase 0
    # dies with ModuleNotFoundError on the customer's very first Full MIS run -- found 2026-11-30 by
    # listing the UI's real third-party imports and noticing three that were nothing of the kind.
    "n8n": ["build_mis_wf0.py", "build_mis_wf0_v2.py", "build_opmis.py"],
}
# Data those modules read at runtime, relative to services/mis_workbook_builder/ (the style profiles
# and report configs the workbook writers load from beside their own __file__).
UI_RUNTIME_DATA = ["format_profiles", "wf4_report_config.json", "wf5_report_config.json",
                   "pl_inr_row_map.json"]


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def copytree_filtered(src: str, dst: str, exclude_names: set[str] = frozenset()) -> None:
    def ignore(dirpath, names):
        return [n for n in names if n in exclude_names]
    shutil.copytree(src, dst, ignore=ignore, dirs_exist_ok=True)


def docker_image_id(tag: str) -> str | None:
    out = subprocess.run(["docker", "images", "--no-trunc", "--format", "{{.ID}}", tag],
                          capture_output=True, text=True, check=True).stdout.strip()
    return out.splitlines()[0] if out else None


def docker_save(tag: str, out_path: str) -> None:
    print(f"  docker save {tag} -> {os.path.basename(out_path)}")
    subprocess.run(["docker", "save", "-o", out_path, tag], check=True)


def build(version: str, out_root: str, skip_images: bool) -> str:
    pkg_name = f"mis-install-{version}"
    pkg_dir = os.path.join(out_root, pkg_name)
    if os.path.exists(pkg_dir):
        shutil.rmtree(pkg_dir)
    os.makedirs(pkg_dir)

    git_commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO,
                                 capture_output=True, text=True).stdout.strip() or "unknown"
    build_date = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    print("1. SQL: bootstrap, migrations, repeatables, migration runner")
    sql_dst = os.path.join(pkg_dir, "sql")
    for sub in ("bootstrap", "migrations", "repeatable", "migrate", "tools"):
        copytree_filtered(os.path.join(REPO, "sql", sub), os.path.join(sql_dst, sub))

    print("2. n8n: workflow JSON files")
    n8n_dst = os.path.join(pkg_dir, "n8n", "workflows")
    os.makedirs(n8n_dst)
    for fn in sorted(os.listdir(os.path.join(REPO, "n8n", "workflows"))):
        if fn.endswith(".json"):
            shutil.copy2(os.path.join(REPO, "n8n", "workflows", fn), os.path.join(n8n_dst, fn))

    print("3. Finance UI + every module it imports or launches at runtime (repo layout preserved)")
    ui_dst = os.path.join(pkg_dir, "tools", "mis_tester_ui")
    copytree_filtered(os.path.join(REPO, "tools", "mis_tester_ui"), ui_dst, UI_EXCLUDE_NAMES)
    for rel, files in UI_RUNTIME_MODULES.items():
        dst = os.path.join(pkg_dir, rel)
        os.makedirs(dst, exist_ok=True)
        for fn in files:
            src = os.path.join(REPO, rel, fn)
            if not os.path.exists(src):
                raise SystemExit(f"build_package: required runtime module is missing from the repo: {rel}/{fn}")
            shutil.copy2(src, os.path.join(dst, fn))
        print(f"   {rel}: {len(files)} module(s)")
    wbb_dst = os.path.join(pkg_dir, "services", "mis_workbook_builder")
    for name in UI_RUNTIME_DATA:
        src = os.path.join(REPO, "services", "mis_workbook_builder", name)
        if os.path.isdir(src):
            copytree_filtered(src, os.path.join(wbb_dst, name))
        elif os.path.exists(src):
            shutil.copy2(src, os.path.join(wbb_dst, name))
        else:
            raise SystemExit(f"build_package: required runtime data is missing from the repo: {name}")
    print(f"   services/mis_workbook_builder: {len(UI_RUNTIME_DATA)} data item(s)")
    # pipeline.py's default SQL connection file is <repo>/secrets/mis_dev_app.connection.txt; the
    # directory ships EMPTY (never a credential) and INSTALL.md says what to put in it.
    os.makedirs(os.path.join(pkg_dir, "secrets"), exist_ok=True)
    with open(os.path.join(pkg_dir, "secrets", "README.txt"), "w", encoding="utf-8") as f:
        f.write("Put mis_dev_app.connection.txt here (see INSTALL.md step 4).\n"
                "No credential is shipped in this package.\n")

    print("4. Deploy scripts + configuration templates")
    deploy_dst = os.path.join(pkg_dir, "deploy")
    os.makedirs(deploy_dst)
    for fn in ("docker-compose.yml", "Start-MIS-Pilot.ps1", "Stop-MIS-Pilot.ps1", "Test-MisDeploymentPaths.ps1"):
        src = os.path.join(REPO, "deploy", fn)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(deploy_dst, fn))
    shutil.copy2(os.path.join(REPO, ".env.example"), os.path.join(pkg_dir, ".env.example"))
    # Start-MisServices.ps1 is deliberately NOT packaged: it is pilot-only/legacy (recreates
    # containers, pins stale mis-v2/mis-v3 workbook-builder tags) and CLAUDE.md says do not run it.

    print("5. Documentation")
    docs_dst = os.path.join(pkg_dir, "docs")
    os.makedirs(docs_dst)
    for fn in ("DEPLOYMENT_GUIDE.md", "DEPLOYMENT_CHECKLIST.md", "IMAGE_VERSIONING.md", "N8N_URL_CENTRALIZATION.md"):
        shutil.copy2(os.path.join(REPO, "docs", "deployment", fn), os.path.join(docs_dst, fn))

    manifest = {
        "package": pkg_name, "version": version, "built_utc": build_date, "git_commit": git_commit,
        "images": {},
        "n8n_mandatory": True,
        "live_workflows_import_order": LIVE_WORKFLOWS_IMPORT_ORDER,
        "legacy_do_not_import": LEGACY_DO_NOT_IMPORT,
        "n8n_credentials_needed": [{"name": n, "type": t, "value": v} for n, t, v in N8N_CREDENTIALS_NEEDED],
        "notes": [
            "WBB_IMAGE/FAS_IMAGE here are the exact live, tested tags (mis-v16/mis-v3) -- NOT the "
            "aspirational standalone-1.0.0 tags docker-compose.yml/.env.example default to, which "
            "have never been built. Set WBB_IMAGE/FAS_IMAGE in .env to these exact tags at install.",
            "n8n is MANDATORY for this package (the customer has no existing n8n of their own); "
            "always install with --profile with-n8n. Image pinned to 2.29.10 -- corrected "
            "2026-11-27 from a stale, never-tested 1.70.3 default to the version this project's "
            "workflows were actually built and live-verified against.",
            "Only the 8 files in live_workflows_import_order should be imported, in that order "
            "(WF-6 last -- it Executes WF-1..WF-5 by reference). The 4 files in "
            "legacy_do_not_import are superseded/dead and must not be imported.",
            "Start-MisServices.ps1 is intentionally NOT included: pilot-only/legacy, recreates "
            "containers and pins stale image tags -- see CLAUDE.md.",
        ],
    }

    print("6. Docker images (n8n is mandatory for this package)" + (" (SKIPPED, --skip-images)" if skip_images else ""))
    images_dst = os.path.join(pkg_dir, "images")
    os.makedirs(images_dst, exist_ok=True)
    wanted = [(WBB_IMAGE, "workbook-builder_mis-v16.tar"), (FAS_IMAGE, "file-service_mis-v3.tar"),
              (N8N_IMAGE, "n8n_2.29.10.tar")]
    for tag, fname in wanted:
        img_id = docker_image_id(tag)
        if img_id is None:
            raise SystemExit(f"Image {tag} is not present locally (docker images). Pull/build it first.")
        manifest["images"][tag] = {"image_id": img_id, "file": "images/" + fname}
        if not skip_images:
            docker_save(tag, os.path.join(images_dst, fname))

    with open(os.path.join(pkg_dir, "MANIFEST.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)

    _write_install_doc(pkg_dir, manifest)
    _write_rollback_doc(pkg_dir)

    print("7. SHA-256 checksums (SHA256SUMS.txt)")
    _write_checksums(pkg_dir)

    return pkg_dir


def _write_checksums(pkg_dir: str) -> None:
    lines = []
    for root, _dirs, files in os.walk(pkg_dir):
        for fn in sorted(files):
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, pkg_dir).replace(os.sep, "/")
            if rel == "SHA256SUMS.txt":
                continue
            lines.append(f"{sha256_file(full)}  {rel}")
    lines.sort(key=lambda l: l.split("  ", 1)[1])
    with open(os.path.join(pkg_dir, "SHA256SUMS.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def _write_install_doc(pkg_dir: str, manifest: dict) -> None:
    txt = f"""# MIS On-Prem Automation -- Offline Installation Package {manifest['version']}

Built {manifest['built_utc']} from commit `{manifest['git_commit']}`. Self-contained: no internet
access is required on the target Windows Server once this package is copied there.

## Contents

| Path | What |
|---|---|
| `images/*.tar` | `docker load` these -- Workbook Builder, File Service, AND n8n (MANDATORY for this install -- Medreich has no existing n8n of their own) |
| `sql/bootstrap/` | ONE-TIME: `Initialize-MisDatabase.ps1` -- creates the database, logins, schemas, grants on a blank SQL Server |
| `sql/migrations/`, `sql/repeatable/` | Every V0001-V0036 + R__01-R__30 file -- applied by `sql/migrate/Invoke-MisMigrate.ps1` |
| `sql/migrate/`, `sql/tools/` | The migration runner and its SQL client helper module |
| `n8n/workflows/*.json` | 12 files -- only 8 are live (see "Workflow import" below); 4 are superseded and must NOT be imported |
| `tools/mis_tester_ui/` | The Flask app (now served via waitress), `requirements.txt`, templates |
| `tools/*.py`, `services/mis_workbook_builder/`, `tests/live_n8n/` | The modules the Finance UI imports and the two scripts it launches. The repo layout is preserved on purpose: `pipeline.py` derives its root from its own location, so these must sit exactly here |
| `secrets/` | Ships EMPTY. Put `mis_dev_app.connection.txt` here (step 4) |
| `deploy/docker-compose.yml`, `.env.example` | Orchestration + the configuration template to copy to `.env` |
| `deploy/Start-MIS-Pilot.ps1`, `Stop-MIS-Pilot.ps1`, `Test-MisDeploymentPaths.ps1` | Start/stop/pre-flight scripts |
| `docs/*.md` | Deployment guide, checklist, image-versioning convention, n8n URL centralisation (superseded notice included) |
| `MANIFEST.json` | Image tags/IDs, build metadata, workflow import order, n8n credentials needed |
| `SHA256SUMS.txt` | SHA-256 of every file in this package (see Verification below) |
| `ROLLBACK.md` | How to undo/roll back each install step |

**Image tags actually shipped here are `mis-v16` (Workbook Builder) and `mis-v3` (File Service)
-- the real, live-tested production tags, not the aspirational `standalone-1.0.0` names
`docker-compose.yml`/`.env.example` default to (that image line has never been built; do not
expect it). Set `WBB_IMAGE=medreich-workbook-builder:mis-v16` and
`FAS_IMAGE=medreich-file-service:mis-v3` in `.env` at install time.**

**n8n is MANDATORY for this installation, not optional** -- Medreich has no existing n8n instance,
so every command below uses `--profile with-n8n`. The image is pinned to **2.29.10** (corrected
2026-11-27 from a stale, never-tested `1.70.3` default -- see `docs/DEPLOYMENT_GUIDE.md` §4 and
`docs/N8N_URL_CENTRALIZATION.md`'s superseded-notice for why, and the live confirmation that all
8 live workflows are compatible with 2.29.10 -- they were built and fixed specifically against it).

## Install order

1. **Verify the package first** -- see "Package verification" below. Do not proceed on a package
   that fails verification.
2. **Load the Docker images** (no `docker build` needed -- these are pre-built, already verified):
   ```
   docker load -i images/workbook-builder_mis-v16.tar
   docker load -i images/file-service_mis-v3.tar
   docker load -i images/n8n_2.29.10.tar
   ```
   Confirm `docker images` lists each expected tag afterward (`medreich-workbook-builder:mis-v16`,
   `medreich-file-service:mis-v3`, `docker.n8n.io/n8nio/n8n:2.29.10`). The package's own checksum
   (`SHA256SUMS.txt`, confirmed by `verify_package.py`) is what proves these tar files were not
   corrupted in transfer -- a `docker images` ID comparison is not used for this because it can
   differ by Docker storage-backend format even for a correct, unmodified image.
3. **Bootstrap the database** (once, on a blank/new SQL Server instance, by a DBA with sysadmin):
   ```
   $env:MIS_ADMIN_PASSWORD = '...'; $env:MIS_DEV_PASSWORD = '...'; $env:MIS_N8N_PASSWORD = '...'
   sql\\bootstrap\\Initialize-MisDatabase.ps1 -Server <host> -Database MedreichMIS `
       -AdminLogin <admin> -OutSecretsFile <path-to-write-the-connection-file>
   ```
4. **Run migrations**:
   ```
   sql\\migrate\\Invoke-MisMigrate.ps1 -Mode Apply -SecretsFile <path-from-step-3>
   ```
5. **Configure**: copy `.env.example` to `.env`, fill in `WBB_IMAGE`/`FAS_IMAGE` (see above),
   `N8N_ENCRYPTION_KEY` (generate once, never change), `FILES_ROOT_HOST`, `CERTS_DIR`, API-key file
   paths, host ports. See `docs/DEPLOYMENT_GUIDE.md`.
6. **Start services, INCLUDING n8n (mandatory, not optional for this install)**:
   ```
   docker compose -f deploy\\docker-compose.yml --env-file ..\\.env --profile with-n8n up -d
   docker compose -f deploy\\docker-compose.yml --env-file ..\\.env ps      # confirm all three are healthy
   ```
   No build happens -- the loaded images are used directly.
7. **Create 3 n8n credentials** (n8n UI -> Credentials -> New), matching these names EXACTLY
   (each workflow's placeholder `"id": "REPLACE_AT_IMPORT"` resolves by matching credential NAME
   on import, per this project's established convention):

   | Credential name | Type | Value |
   |---|---|---|
   | `Medreich MIS File Service API Key` | Header Auth | Header name `X-API-Key`, value = the trimmed contents of the `FAS_API_KEY_FILE` from step 5 |
   | `Medreich MIS Workbook Builder API Key` | Header Auth | Header name `X-API-Key`, value = the trimmed contents of `WBB_API_KEY_FILE` from step 5 |
   | `Medreich MIS – Dev` | Microsoft SQL Server | Server/database = the `MIS_SQL_DATABASE`/server from step 3; login = `mis_n8n_app`, password = the `MIS_N8N_PASSWORD` set in step 3 (n8n connects to SQL directly for its own staging/control calls -- NOT through the Workbook Builder or File Service) |

8. **Import the 8 LIVE n8n workflows, in this exact order** (n8n UI -> Workflows -> Import from
   File, or the n8n CLI) -- WF-6 Executes WF-1 through WF-5 by reference, so it must be imported
   (and activated) LAST:
   ```
   MIS-WF-0.1 v2 - SAP Input Processing.json
   MIS-WF-0.2 v2 - RAW TB Build, Reconciliation & Release.json
   MIS-WF-1 - Inputs.json
   MIS-WF-2 - TB Current Month.json
   MIS-WF-3 - Mapping Currency Budget.json
   MIS-WF-4 - Aggregation Report Generation.json
   MIS-WF-5 - Plant-Level Reporting.json
   MIS-WF-6 - Master Orchestrator.json
   ```
   **Do NOT import these 4 files** -- they are superseded/legacy, confirmed NOT compatible with
   n8n 2.29.10 (the two `MIS-WF-0.*` v1 files below still use a `$env` expression this n8n version
   blocks; the two `OPMIS-*` files are an unrelated earlier generation):
   ```
   MIS-WF-0.1 - SAP Input Processing.json          (v1, NOT v2 -- do not import)
   MIS-WF-0.2 - RAW TB Build, Reconciliation & Release.json   (v1, NOT v2 -- do not import)
   OPMIS-WF-0.1 - SAP Input Processing.json
   OPMIS-WF-0.2 - RAW TB Build, Reconciliation & Release.json
   ```
   During each import, n8n will ask you to map the `REPLACE_AT_IMPORT` credential placeholders --
   select the matching credential created in step 7 by name. Activate WF-1 through WF-5 first,
   then WF-6 last (an Execute-Workflow caller must be activated after the workflow it calls, per
   this project's own documented n8n behaviour).
9. **Finance UI**: `tools\\mis_tester_ui\\Run MIS Tester.bat` (now served by waitress; `GET /healthz` reports
   File Service/Builder/n8n/SQL reachability). Point `MIS_SQL_CONN_FILE` at the step-3 file (the
   Finance UI connects as `mis_dev_app`, a different login from n8n's own `mis_n8n_app`).
10. **Smoke test**: `curl http://127.0.0.1:5151/healthz` (expect `{{"status":"ok"}}`), then run one
    period end-to-end per `docs/DEPLOYMENT_GUIDE.md` §7.

## Package verification

Run `python deploy\\package\\verify_package.py <this-package-directory-or-archive>` (ships
alongside this package's own build tooling in the source repo; also summarised here): it extracts
the package into a CLEAN temporary directory, recomputes the SHA-256 of every file, compares
against `SHA256SUMS.txt`, confirms every required file is present and the migration/repeatable/
workflow counts match (36/30/12), and confirms each `images/*.tar` is present, checksummed, and
carries the expected image tag in its own internal manifest. A non-zero exit means do not install
from this copy -- re-download/re-copy it.
"""
    with open(os.path.join(pkg_dir, "INSTALL.md"), "w", encoding="utf-8") as f:
        f.write(txt)


def _write_rollback_doc(pkg_dir: str) -> None:
    txt = """# Rollback instructions

Each install step below is independently reversible. Nothing in this package deletes customer
data; every rollback here stops/removes containers or reverts config, never touches
`FILES_ROOT_HOST` (the customer's real Input/Output/Intermediate files) or SQL data.

## Services (Workbook Builder / File Service / n8n -- n8n is mandatory for this install, not optional)

```
docker compose -f deploy\\docker-compose.yml --env-file ..\\.env --profile with-n8n down
```
Stops and removes the containers. `FILES_ROOT_HOST` (a host directory, never a Docker volume) and
n8n's own named volume `medreich-mis-n8n-data` both survive a plain `down` -- only an explicit
`down -v` would remove the n8n volume (and with it every imported workflow/credential/execution
history), and that is never run against a real installation.

To revert to a previously installed image version: `docker load` the earlier version's tar (kept
from a prior package, if any), set `WBB_IMAGE`/`FAS_IMAGE` in `.env` back to that tag, then
`docker compose up -d` again -- the project's own established convention (tag and keep the
predecessor image/container rather than deleting it; see `docs/IMAGE_VERSIONING.md`).

## Database

The SQL bootstrap (`Initialize-MisDatabase.ps1`) and every migration file are additive --
`CREATE ... IF NOT EXISTS` / idempotent `CREATE OR ALTER` -- they never drop a prior object. There
is deliberately no "uninstall" script for the database: the migration runner's own journal
(`ctl.schema_migration`) is the authoritative record of what was applied and when. To roll back a
database to a pre-install state, restore from the customer's own SQL Server backup taken before
step 3 of `INSTALL.md` -- this package does not and should not attempt to automate that (SQL
backup/restore is explicitly the customer's own existing process; see `docs/DEPLOYMENT_GUIDE.md`
§10).

## Finance UI

Stop the waitress process (close its console window, or `Stop-Process` the Python process bound to
the configured port) and remove the package directory. No persistent state outside
`tools\\mis_tester_ui\\results\\` (local job history, safe to keep or delete) and the log files
under `tools\\mis_tester_ui\\logs\\`.

## Configuration

`.env` and any generated secrets/certificate files are the only files this install process writes
outside the package directory and the `tools\\mis_tester_ui` folder; delete them to fully remove the
configuration. The package directory itself (`sql/`, `n8n/`, `deploy/`, `docs/`) is read-only
source material and can simply be deleted.
"""
    with open(os.path.join(pkg_dir, "ROLLBACK.md"), "w", encoding="utf-8") as f:
        f.write(txt)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--skip-images", action="store_true", help="build the tree/manifest but skip the slow docker save step (dev iteration only)")
    args = ap.parse_args()
    pkg_dir = build(args.version, args.out_dir, args.skip_images)
    print(f"\nPackage built: {pkg_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
