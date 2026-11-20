# Migration: `C:\Medreich-MIS-Dev` → `C:\Medreich-Replica\Medreich-MIS-Dev`

**Date:** 2026-10-25
**Status:** **Copy complete and verified. Code/test cutover complete. File Service mount
deliberately NOT changed (owner decision).** Old location preserved, not retired.

---

## 1. Source and destination

| | Path |
|---|---|
| Source (pre-migration, preserved) | `C:\Medreich-MIS-Dev` |
| Destination (now authoritative for code/tests) | `C:\Medreich-Replica\Medreich-MIS-Dev` |

`C:\Medreich-Replica` is the same NTFS volume (`C:`) already used by the File Service and
Workbook Builder for their mounted certs/files/secrets. Moving the workspace under it does
**not** change filesystem type, mount behaviour or timestamp precision — confirmed (§5).

## 2. Pre-migration inventory and collision check

```
Destination existed before copy?  NO  (Test-Path C:\Medreich-Replica\Medreich-MIS-Dev -> False)
```

No collision was possible since the destination did not exist. Full inventory was taken before
any copy:

| | Source | Destination (after copy) |
|---|---:|---:|
| Directories | 858 | 858 |
| Files | 3,951 | 3,951 |
| Total bytes | 692,547,547 | 692,547,547 |

Includes `Input\` (the owner-supplied `Raw TB 2.xlsx`), `Output\`, `jobs\` (in/out/work), `bin\`,
`Project Files\` (the stale pre-migration duplicate from the 2026-10-25 reorganisation — copied
as-is, not touched), `pycache\`, `repo\` (the entire code/test tree including `repo\secrets\`),
and `test-output\` (all recorded evidence).

## 3. Copy method and verification

```powershell
robocopy C:\Medreich-MIS-Dev C:\Medreich-Replica\Medreich-MIS-Dev /E /COPY:DAT /DCOPY:DAT /R:2 /W:2
```

`/COPY:DAT` preserves Data, Attributes and Timestamps. `/E` copies all subdirectories including
empty ones. **No `/MOVE`, no deletion** — the source was never at risk.

Result: `Dirs 858/858 copied, Files 3951/3951 copied, 0 Mismatch, 0 FAILED, 0 Extras` in 12 seconds.

**Verification performed** (not merely the robocopy summary):
- Full recursive file **count** and **byte-size** sum on both sides — exact match.
- **SHA-256** on 5 key files (`repo\CLAUDE.md`, `repo\SESSION_HANDOVER_2026-10-25.md`,
  `Input\Raw TB 2.xlsx`, `Input\README.md`, `repo\secrets\mis_dev_app.connection.txt`) — all MATCH.
- **SHA-256** on 20 randomly sampled files from the full tree — 0 mismatches.

## 4. File Service mount — confirmed NOT to follow the move (owner decision: leave it)

Checked live, not assumed:

```
docker inspect medreich-mis-file-service --format '{{json .Mounts}}'
  C:\Medreich-Replica\files\MedreichMIS  ->  /data
docker exec medreich-mis-file-service sh -lc "ls /data"
  Input  Output  Reference        <- unchanged; does NOT include Medreich-MIS-Dev
```

**Confirmed: Docker bind mounts are exact host-path-to-container-path mappings, not inherited
from a parent directory.** Moving files under `C:\Medreich-Replica` does not make them visible to
any container unless its own mount is repointed.

**Owner decision (2026-10-25):** keep the File Service mount exactly as-is
(`C:\Medreich-Replica\files\MedreichMIS` → `/data`), unchanged. The newly-copied
`C:\Medreich-Replica\Medreich-MIS-Dev` is the **dev workspace** (code, tests, evidence) — a
separate concept from the File Service's served root, which was already true even before this
migration. **No container was recreated.** This avoids an unverified redeploy of the service
WF-0.1/WF-0.2/WF-1 all depend on (per the standing constraint against rebuilding/redeploying a
shared service without a separate, verified compatibility and rollback plan).

Practical effect: the owner-supplied `C:\Medreich-MIS-Dev\Input\Raw TB 2.xlsx` (and its copy at
the new location) remain **customer drop-zone files**, distinct from the File Service's own served
copy at `C:\Medreich-Replica\files\MedreichMIS\Input\MIS_RAWTB_2026-07.xlsx` (staged during the
WF-1 integration work, documented in `phase-3-wf1-offline.md` INT-01/INT-02). That separation is
unchanged by this migration.

## 5. Code, test and configuration updates

### 5.1 The isolation guard — made tolerant, not hard-cut

`tests/test_isolation_and_determinism.py::test_suite_runs_inside_the_isolated_workspace` hard-coded
`ROOT == Path(r"C:\Medreich-MIS-Dev")`. Updated to accept **either** location (both are a folder
literally named `Medreich-MIS-Dev`):

```python
_ALLOWED_ROOTS = (
    pathlib.Path(r"C:\Medreich-Replica\Medreich-MIS-Dev"),  # authoritative since this migration
    pathlib.Path(r"C:\Medreich-MIS-Dev"),                     # pre-migration, kept intact and runnable
)
```

This was a deliberate departure from a strict single-path cutover: the mandate's own instruction
("keep the original source intact... do not delete it as part of an unverified migration") implies
the old location should keep working, not be broken by the same change that makes the new location
authoritative. `conftest.py`'s own `ROOT.name == "Medreich-MIS-Dev"` check already tolerated either
parent directory, since it only checks the leaf folder name — only this one test hard-coded the
full path.

### 5.2 An independent, previously-undiscovered hardcoded root

`spike0/spike0_common.py` defined its own `ROOT = r"C:\Medreich-MIS-Dev"`, **completely
independently of `conftest.py`** — it is imported directly by `spike0/result_guard.py`'s
`inside_workspace()` safety guard, which the freshness-detection tests
(`test_s0_1_appended_rows.py`, `test_s0_2_header_rename_and_freshness.py`) depend on to validate
that generated fixtures stay inside the sandboxed workspace.

**This was found only by running the full suite from the new location** — it surfaced as 8 test
failures (`fresh=False`, reason `PATH_OUTSIDE_WORKSPACE`) that do not occur from the old location,
because every freshly-generated fixture's path legitimately starts with
`C:\Medreich-Replica\Medreich-MIS-Dev\...`, which the hardcoded check rejected.

Fixed by deriving `ROOT` the same way `conftest.py` does (walking up from `__file__`), with an
assertion on the leaf folder name, so it is correct at either location without a second hardcoded
path:

```python
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
assert os.path.basename(ROOT) == "Medreich-MIS-Dev", f"unexpected workspace root: {ROOT}"
```

Confirmed not pinned in any recorded evidence file before editing (`grep` across
`tests/fixtures/*.json`).

### 5.3 Other references updated (defaults in actively-used scripts)

| File | Change |
|---|---|
| `sql\migrate\Invoke-MisMigrate.ps1` | `$EvidenceRoot` default → new path |
| `tests\real_dev\Invoke-Wf1SqlParity.ps1` | `$Repo`/`$Workbook` defaults → new path; embedded Python heredoc now resolves the builder path from `$Repo` via a safe literal-heredoc + string-replace (avoids PowerShell string-interpolation risk inside an embedded script) |
| `tests\test_mis_wf1_inputs.py` | `REAL_INPUT` now resolves via `ROOT / "Input" / "Raw TB 2.xlsx"` instead of a hardcoded path |
| `tests\tools\make_provenance.py` | `ROOT` constant updated (one-off tool, already run once; not re-run) |
| `tests\conftest.py` | docstring updated to describe both locations |
| `CLAUDE.md`, `SESSION_HANDOVER_2026-10-25.md` | authoritative-path table updated |

### 5.4 Deliberately NOT edited — evidence-pinned files

Two files were initially edited, then **reverted**, after discovering their exact byte content is
pinned by hash in recorded evidence:

| File | Why reverted |
|---|---|
| `sql\migrations\V0014__mis_wf1_client_workbook_provenance.sql` | already applied and journalled in `ctl.schema_migration` by SHA-256 (`695c05cf200b…`); any byte change invalidates the migration-journal integrity check |
| `tests\sqlharness\Run-Wf0Suite.ps1` | its hash is pinned inside `tests/fixtures/wf0_sql_evidence.json`'s recorded evidence bundle; editing it broke `test_evidence_is_bound_to_the_current_sql_objects_and_harness` |

Both were caught by the **existing** test suite (not by manual inspection) and corrected before
proceeding — exactly the kind of regression the directive's "run the full suite, don't declare
success until it's green" requirement is for.

## 6. Spike0/spike1/sql-draft tooling — not updated

`spike0/*.py` (except the `spike0_common.py` fix above), `spike1_plan/*.py`, `spike1_prep/*.py`,
`sql/draft/create_db/*.ps1`, and `sql/readonly/*.ps1` still contain literal `C:\Medreich-MIS-Dev`
references. These are **one-off, already-executed** tools (DB-creation drafts that created the
now-live `MedreichMIS_Dev` database weeks ago; parity-fixture generators already run; comparison
scratch scripts) — not imported by the pytest suite and not re-run as part of normal operation.
Left untouched rather than risk invalidating their own historical evidence trail for no operational
benefit. If any of these needs to be re-run from the new location, update its path default first.

## 7. Documentation updated

- `CLAUDE.md` — authoritative-paths table now lists both locations, with
  `C:\Medreich-Replica\Medreich-MIS-Dev` as primary.
- `SESSION_HANDOVER_2026-10-25.md` — this migration recorded in Part A.
- This file.

## 8. Test results

| Run | Location | Result |
|---|---|---|
| Before any fix | `C:\Medreich-Replica\Medreich-MIS-Dev\repo` | 9 failed (evidence-pin break), 943 passed |
| After reverting `Run-Wf0Suite.ps1` | same | 8 failed (`spike0_common.py` hardcode), 944 passed |
| After fixing `spike0_common.py` | same | **952 passed, 7 skipped, 1 xfailed, 0 failed** (171.2 s) |
| Regression check | `C:\Medreich-MIS-Dev\repo` (old location, untouched) | **952 passed, 7 skipped, 1 xfailed, 0 failed** (157.4 s) |

Both locations now produce an identical, fully green baseline.

## 9. Output-file upload — status (see mandate §3)

**Not applicable yet.** WF-1 is the only implemented workflow, and it validates inputs — it does
not generate an MIS output workbook (confirmed in `phase-3-wf1-offline.md` §6: *"WF-1's
output-workbook writing... is not implemented"*). There is currently no deliverable file for an
upload/publish step to apply to. The requirement is recorded in `CLAUDE.md` and
`SESSION_HANDOVER_2026-10-25.md` as a binding requirement for whichever workflow (WF-4/WF-5/WF-6)
first produces a real output artifact: generate into `Output\`, publish through the File Service,
verify the published copy's SHA-256 against the generated file, record the result in run evidence,
and never report success without that verification. No code currently violates this because no
code currently publishes anything.

## 10. Can the old directory be retired?

**Not yet, and this report does not recommend it.** Per the directive: retirement is a decision to
make only after "the destination and all dependent services are verified." Verified so far: the
copy (byte-for-byte) and the code/test suite (952/0 at both locations). **Not yet verified:**
whether anything outside this repository (a scheduled task, a shortcut, an operator's muscle
memory, the stale `Project Files\` copy inside the old tree) still points at
`C:\Medreich-MIS-Dev` specifically. Recommend leaving both in place for at least one further
working session before considering retirement, and retiring by archiving (rename/move), never by
deletion.
