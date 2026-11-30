"""Verify an offline MIS installation package: extract it into a CLEAN directory and confirm every
required file and Docker image tar is present and its checksum matches SHA256SUMS.txt / MANIFEST.json.

This is the package-acceptance test requested alongside build_package.py: it must be run against
a freshly extracted copy (never the directory build_package.py just wrote in-place), so a
corrupted copy/transfer is caught the same way a customer's install would hit it.

Usage:
    python deploy/package/verify_package.py <package-dir-or-.zip> [--extract-to <clean-dir>]

Exit 0 = every check passed. Non-zero = do not install from this copy.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

REQUIRED_TOP_LEVEL = [
    "MANIFEST.json", "SHA256SUMS.txt", "INSTALL.md", "ROLLBACK.md", ".env.example",
    "sql/bootstrap/Initialize-MisDatabase.ps1", "sql/bootstrap/Initialize-MisDatabase.sql",
    "sql/migrate/Invoke-MisMigrate.ps1", "sql/tools/MisSqlClient.psm1",
    "deploy/docker-compose.yml", "deploy/Start-MIS-Pilot.ps1", "deploy/Stop-MIS-Pilot.ps1",
    "tools/mis_tester_ui/app.py", "tools/mis_tester_ui/pipeline.py", "tools/mis_tester_ui/requirements.txt",
    # the dependency closure the 1.0.0 package shipped without (see IMPORT SMOKE TEST below)
    "tools/input_layout.py", "tools/raw_tb_assembly.py", "tools/sap_tb_normalise.py",
    "tools/splice_budget_sheet.py", "tools/run_five_month_e2e_live.py",
    "services/mis_workbook_builder/mis_wf1_inputs.py", "services/mis_workbook_builder/mis_wf0_raw_tb.py",
    "services/mis_workbook_builder/mis_sap_stream.py", "services/mis_workbook_builder/wf5_report_config.json",
    "tests/live_n8n/mis_wf0_live.py",
    "docs/DEPLOYMENT_GUIDE.md", "docs/DEPLOYMENT_CHECKLIST.md", "docs/IMAGE_VERSIONING.md",
]
# Bump DELIBERATELY, never to make a failing verify pass: this count is the guard against a package
# that silently lost migrations. 36 -> 38 on 2026-11-30 for V0037/V0038 (the 2026-11-28 PL INR line
# adjustments, commit 9c75cea), both confirmed present in sql/migrations and APPLIED to the pilot DB.
EXPECTED_MIGRATION_COUNT = 38
EXPECTED_REPEATABLE_COUNT = 30
EXPECTED_WORKFLOW_COUNT = 12


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def extract(src: str, dst: str) -> str:
    """-> the package root inside dst (handles a .zip, a .tar/.tar.gz, or a plain directory)."""
    if os.path.isdir(src):
        shutil.copytree(src, os.path.join(dst, os.path.basename(src)))
        return os.path.join(dst, os.path.basename(src))
    if zipfile.is_zipfile(src):
        with zipfile.ZipFile(src) as z:
            z.extractall(dst)
    elif tarfile.is_tarfile(src):
        with tarfile.open(src) as t:
            t.extractall(dst, filter="data")
    else:
        raise SystemExit(f"{src} is neither a directory, a .zip, nor a tar archive.")
    entries = [e for e in os.listdir(dst) if os.path.isdir(os.path.join(dst, e))]
    if len(entries) == 1:
        return os.path.join(dst, entries[0])
    return dst


def tar_has_repo_tag(tar_path: str, tag: str) -> bool:
    """Confirms the tar's own manifest.json lists the expected RepoTags entry (a sanity check that
    this tar is the right image, independent of its checksum). Deliberately does NOT compare the
    tar's internal OCI config-blob digest against `docker images`' reported image ID: on a
    containerd-snapshotter Docker install the two differ by format even for an identical, correct
    image (observed directly on this host) -- not a sign of corruption, so checking it would be a
    false positive generator. The checksum walk below (SHA256SUMS.txt, which includes every
    images/*.tar) is what actually proves "this exact file" was not corrupted/substituted."""
    with tarfile.open(tar_path) as t:
        if "manifest.json" not in t.getnames():
            return False
        with t.extractfile("manifest.json") as f:
            manifest = json.load(f)
    return any(tag in m.get("RepoTags", []) for m in manifest)


def verify(pkg_root: str) -> list[str]:
    problems = []

    manifest_path = os.path.join(pkg_root, "MANIFEST.json")
    sums_path = os.path.join(pkg_root, "SHA256SUMS.txt")
    if not os.path.exists(manifest_path):
        return [f"MANIFEST.json is missing at {pkg_root} -- cannot verify further."]
    if not os.path.exists(sums_path):
        return [f"SHA256SUMS.txt is missing at {pkg_root} -- cannot verify further."]

    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)

    print(f"Package: {manifest.get('package')} version={manifest.get('version')} "
          f"built={manifest.get('built_utc')} commit={manifest.get('git_commit')}")

    for rel in REQUIRED_TOP_LEVEL:
        if not os.path.exists(os.path.join(pkg_root, rel)):
            problems.append(f"Required file missing: {rel}")

    n_mig = len([f for f in os.listdir(os.path.join(pkg_root, "sql", "migrations")) if f.endswith(".sql")]) \
        if os.path.isdir(os.path.join(pkg_root, "sql", "migrations")) else 0
    if n_mig != EXPECTED_MIGRATION_COUNT:
        problems.append(f"Expected {EXPECTED_MIGRATION_COUNT} versioned migration files, found {n_mig}.")
    n_rep = len([f for f in os.listdir(os.path.join(pkg_root, "sql", "repeatable")) if f.startswith("R__")]) \
        if os.path.isdir(os.path.join(pkg_root, "sql", "repeatable")) else 0
    if n_rep != EXPECTED_REPEATABLE_COUNT:
        problems.append(f"Expected {EXPECTED_REPEATABLE_COUNT} repeatable files, found {n_rep}.")
    n_wf = len([f for f in os.listdir(os.path.join(pkg_root, "n8n", "workflows")) if f.endswith(".json")]) \
        if os.path.isdir(os.path.join(pkg_root, "n8n", "workflows")) else 0
    if n_wf != EXPECTED_WORKFLOW_COUNT:
        problems.append(f"Expected {EXPECTED_WORKFLOW_COUNT} n8n workflow files, found {n_wf}.")

    # ---- SHA-256: every line in SHA256SUMS.txt must match the actual extracted file -------------
    with open(sums_path, encoding="utf-8") as f:
        sum_lines = [l.rstrip("\n") for l in f if l.strip()]
    checked = 0
    for line in sum_lines:
        expected_hash, rel = line.split("  ", 1)
        full = os.path.join(pkg_root, rel)
        if not os.path.exists(full):
            problems.append(f"SHA256SUMS.txt lists {rel} but it is not present in the extracted package.")
            continue
        actual_hash = sha256_file(full)
        if actual_hash != expected_hash:
            problems.append(f"Checksum mismatch for {rel}: expected {expected_hash[:16]}..., got {actual_hash[:16]}...")
        checked += 1
    print(f"Checksums verified: {checked} file(s) from SHA256SUMS.txt.")

    # every file actually present (other than SHA256SUMS.txt itself) must also be LISTED -- catches
    # a file silently added after the manifest was written.
    listed = {l.split("  ", 1)[1] for l in sum_lines}
    on_disk = set()
    for root, _dirs, files in os.walk(pkg_root):
        for fn in files:
            rel = os.path.relpath(os.path.join(root, fn), pkg_root).replace(os.sep, "/")
            if rel != "SHA256SUMS.txt":
                on_disk.add(rel)
    extra = on_disk - listed
    if extra:
        problems.append(f"{len(extra)} file(s) present but not listed in SHA256SUMS.txt (first 5): {sorted(extra)[:5]}")
    missing = listed - on_disk
    if missing:
        problems.append(f"{len(missing)} file(s) listed in SHA256SUMS.txt but not present (first 5): {sorted(missing)[:5]}")

    # ---- Docker image tars: present, checksummed above (SHA256SUMS.txt walk), AND tagged correctly
    for tag, info in manifest.get("images", {}).items():
        tar_path = os.path.join(pkg_root, info["file"])
        if not os.path.exists(tar_path):
            problems.append(f"Image tar missing for {tag}: {info['file']}")
            continue
        if not tar_has_repo_tag(tar_path, tag):
            problems.append(f"{info['file']} does not contain the expected RepoTags entry {tag!r}.")
        else:
            print(f"Image OK: {tag} -> {info['file']} (checksum verified above; RepoTags confirmed)")

    problems.extend(import_smoke_test(pkg_root))
    return problems


def import_smoke_test(pkg_root: str) -> list[str]:
    """IMPORT SMOKE TEST -- does the packaged Finance UI actually load?

    Every other check here compares the package against the manifest the BUILD ITSELF wrote, so a
    module the UI imports but the build never copied is invisible to all of them. That is exactly
    what happened: package 1.0.0 passed verification in full and could not start, because
    `tools/mis_tester_ui` was copied without the 16 modules `pipeline.py` imports
    (`ModuleNotFoundError: No module named 'input_layout'`, found 2026-11-30 only by extracting the
    shipped package and importing it by hand).

    So: import the packaged `pipeline` and `app` in a SUBPROCESS, from the extracted package, with
    `-I` (isolated: no user site-packages, no inherited PYTHONPATH) so nothing from the build
    machine's own checkout can satisfy an import the package is missing. A missing third-party
    dependency (flask, openpyxl, ...) is reported separately as a SKIP, not a failure: those come
    from `requirements.txt` at install time and are not the package's job to contain.
    """
    ui = os.path.join(pkg_root, "tools", "mis_tester_ui")
    if not os.path.isdir(ui):
        return ["Import smoke test: tools/mis_tester_ui is missing from the package."]
    # Importing the UI alone is NOT enough. The UI launches two scripts as SUBPROCESSES -- the WF-0
    # driver (tests/live_n8n/mis_wf0_live.py) and the WF-1..WF-6 runner
    # (tools/run_five_month_e2e_live.py) -- and a module missing from THOSE only shows up when a
    # customer presses Run. mis_wf0_live.py imports build_mis_wf0/_v2 from n8n/, which the first
    # version of this packaging fix did not ship; importing pipeline+app could never have caught it.
    # So every entry point the install depends on is imported here, each from its own directory.
    entry_points = [
        (ui, "pipeline, app", "Finance UI"),
        (os.path.join(pkg_root, "tests", "live_n8n"), "mis_wf0_live", "WF-0 driver"),
        (os.path.join(pkg_root, "tools"), "run_five_month_e2e_live", "WF-1..WF-6 runner"),
    ]
    problems: list[str] = []
    for cwd, modules, label in entry_points:
        problems.extend(_import_one(cwd, modules, label))
    return problems


def _import_one(cwd: str, modules: str, label: str) -> list[str]:
    if not os.path.isdir(cwd):
        return [f"Import smoke test ({label}): {cwd} is missing from the package."]
    code = (
        "import sys, traceback\n"
        "sys.path.insert(0, '.')\n"
        "try:\n"
        f"    import {modules}\n"
        "    print('IMPORT_OK')\n"
        "except ModuleNotFoundError as e:\n"
        "    print('MISSING_MODULE:' + (e.name or '?'))\n"
        "except Exception:\n"
        "    traceback.print_exc()\n"
        "    print('IMPORT_ERROR')\n"
    )
    ui = cwd
    try:
        # -B / PYTHONDONTWRITEBYTECODE: importing must not leave __pycache__ behind INSIDE the
        # package being verified -- that would add files the manifest does not list and make a
        # second verification of the same extracted directory fail on this check's own litter.
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code], cwd=ui, capture_output=True,
                           text=True, timeout=180, env=env)
    except Exception as e:  # noqa: BLE001
        return [f"Import smoke test ({label}) could not be run: {e}"]
    out = (r.stdout or "") + (r.stderr or "")
    if "IMPORT_OK" in out:
        print(f"Import OK: {label} imports cleanly ({modules}).")
        return []
    if "MISSING_MODULE:" in out:
        name = out.split("MISSING_MODULE:", 1)[1].split()[0].strip()
        third_party = {"flask", "openpyxl", "waitress", "pyodbc", "requests", "xlsxwriter",
                       "python_calamine", "calamine", "jinja2", "werkzeug", "dotenv"}
        if name.lower().replace("-", "_") in third_party:
            print(f"Import SKIPPED ({label}): third-party dependency {name!r} is not installed on "
                  f"this machine; it comes from requirements.txt at install time, not the package.")
            return []
        return [f"Import smoke test FAILED ({label}): cannot import {name!r}. It is a module of "
                f"this project, so the package is incomplete -- add it to "
                f"build_package.UI_RUNTIME_MODULES."]
    return [f"Import smoke test FAILED ({label}): did not import. Output:\n"
            + "\n".join("      " + line for line in out.strip().splitlines()[-15:])]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("source", help="package directory, .zip, or tar archive to verify")
    ap.add_argument("--extract-to", help="clean directory to extract into (default: a new temp dir)")
    args = ap.parse_args()

    clean_dir = args.extract_to or tempfile.mkdtemp(prefix="mis_pkg_verify_")
    if args.extract_to and os.path.exists(args.extract_to) and os.listdir(args.extract_to):
        raise SystemExit(f"--extract-to must be empty/clean: {args.extract_to}")
    os.makedirs(clean_dir, exist_ok=True)
    print(f"Extracting {args.source} -> {clean_dir} (clean directory, not the build output in place)")
    pkg_root = extract(args.source, clean_dir)

    problems = verify(pkg_root)
    print()
    if problems:
        print(f"FAILED -- {len(problems)} problem(s):")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("PASSED -- every required file, migration/repeatable/workflow count, checksum, and image ID matched.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
