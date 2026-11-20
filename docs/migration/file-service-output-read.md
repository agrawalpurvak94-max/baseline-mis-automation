# File Service — Output-Zone Read Access (fixed 2026-10-29)

> Closes the gap WF-5 disclosed and worked around in `phase-7-wf5-offline.md` §2: the File
> Service's `Output` zone could be published to and probed for metadata, but never read back as
> content. This is a prerequisite for a clean WF-6 orchestration (CLAUDE.md §11 item 3).

## 1. Root cause

`medreich-file-service` is a small, zero-dependency Node HTTPS service (`server.js`, Node core
only — `https`/`fs`/`path`/`crypto`). **Its source was never committed to any repo this project
could find** — it existed only inside the already-built `medreich-file-service:local` image
(`docker cp medreich-mis-file-service:/app .`, confirmed against `docker history`: the image is a
standard Node-on-Alpine base plus one final layer that `COPY`s in `server.js` + `package.json` and
creates a `fileservice` user — there is no Dockerfile anywhere on disk or in git). That gap is
itself now closed: the recovered source lives at `services/mis_file_service/` in this repo,
version-controlled for the first time.

Reading the recovered `server.js`, the router (`async function router(req, res)`) had, before this
fix, exactly these routes:

| Method | Path | Behaviour |
|---|---|---|
| GET | `/healthz` | unauthenticated health check |
| GET | `/files/input` | list Input |
| GET | `/files/input/:name` | **content** download |
| GET | `/files/input/:name/metadata` | size/mtime/sha256, no body |
| PUT | `/files/output/:name` | publish (atomic, no-overwrite) |
| GET | `/files/output/:name/metadata` | size/mtime/sha256, no body |

**Input has a GET-content route; Output never did.** Every other request — including
`GET /files/output/:name` itself — fell through to the router's final `return sendError(res, 404,
'NO_SUCH_ROUTE', ...)`. This was not a bug in path-matching or auth; the route simply did not
exist. It was not an oversight discoverable by reading `/metadata`'s 200 response either — metadata
and content are two independent `if` branches in the router, so one working told nothing about the
other.

## 2. The fix

`services/mis_file_service/server.js`, router section: one new branch —

```js
if (req.method === 'GET' && parts.length === 3 && parts[0] === 'files' && parts[1] === 'output') {
  return await handleGetFile(req, res, OUTPUT_DIR, parts[2], rid);
}
```

`handleGetFile(req, res, rootDir, name, rid)` is a small refactor extracted from the previous
`handleGetInputFile` (which is now just `handleGetFile(req, res, INPUT_DIR, name, rid)`) — same
`resolveSafeTarget` call, same `streamFile` body, parameterized only by which directory constant is
passed in. **`rootDir` is always one of the two fixed module-level constants (`INPUT_DIR` /
`OUTPUT_DIR`), never derived from request input** — this is what makes the new route provably
unable to serve anything outside `Output`, by the same construction every existing route already
relies on.

### New route

| Method | Path | Auth | Success | Failure |
|---|---|---|---|---|
| GET | `/files/output/:name` | `X-API-Key` (required — same as every other `/files/*` route) | `200`, `Content-Type: application/octet-stream`, `Content-Length`, `Content-Disposition: attachment; filename="<name>"`, streamed body | `400 INVALID_PATH` (bad filename/traversal), `404 NOT_FOUND` (not published), `401 UNAUTHORIZED` (missing/wrong key) |

Response shape, headers, error codes and body conventions are **identical** to the pre-existing
`GET /files/input/:name` route — no new conventions were invented.

### Path containment (unchanged mechanism, now also guarding the new route)

`resolveSafeTarget(rootDir, rawName)` — unmodified by this fix — already:
- rejects empty names, null bytes, `/` or `\` in the name, and anything not matching
  `FILENAME_RE` (alnum start, alnum/`.`/`-`/`_` body, max 120 chars, one allowed extension —
  `xlsx`/`xls`/`csv`);
- re-verifies `path.dirname(candidate) === resolvedRoot` after `path.resolve`, even though the
  separator check above already makes escaping impossible — belt-and-suspenders against the
  construction ever changing;
- for anything that already exists, resolves through symlinks and re-checks the REAL path is
  still inside `resolvedRoot`, rejecting a pre-planted symlink pointing outside `FILES_ROOT`.

Because the new route calls this exact function with `OUTPUT_DIR` as `rootDir`, it inherits every
one of these guarantees for free, and — critically — **can never resolve into `Input`,
`Reference`, or any other host directory**, because `rootDir` is a literal constant, not something
a request can influence.

### What did NOT change

- No new env var, no new mount, no Docker network or port change.
- `Input` and the existing `Output` metadata/publish routes: byte-for-byte unchanged behaviour
  (confirmed by regression evidence, §4).
- No `Reference` route was added — it still doesn't exist (`GET/PUT /files/reference/*` were
  already probed and confirmed unexposed, `phase-7-wf5-offline.md` §2; out of scope for this fix,
  which only closes the Output-read gap WF-5 actually hit).
- No listing route was added for `Output` (`GET /files/output` with no name) — not requested, and
  not needed for a WF-6 read-back of a specific, already-known published filename.
- TLS, the API-key file mechanism, and `timingSafeEqual` comparison: untouched.

## 3. Build and rollout — kept isolated from Inventory Automation

**Finding, not assumed:** `medreich-file-service:local` is a **shared image tag**, referenced by
containers from both projects — `medreich-mis-file-service` (this project) and at least
`medreich-file-service` / `medreich-file-service-v2` / `medreich-file-service-v3` (no `-mis-`
prefix; Inventory Automation's own instances, per its `CLAUDE.md`'s "File Service retrieval" step
and its own separate `inv_root` bind mount, confirmed by `tests/live_services/mis_file_service_live.py`
already parameterizing an Inventory root distinct from the MIS one). The root `CLAUDE.md`'s
project-isolation rule forbids touching Inventory's containers or images.

So this fix **never rebuilds or retags `medreich-file-service:local`**. Instead:

1. Source recovered into `services/mis_file_service/{server.js,package.json}` (version-controlled
   for the first time).
2. `services/mis_file_service/Dockerfile.mis-overlay` — `FROM medreich-file-service:local` +
   `COPY server.js /app/server.js` only. Everything else (Node/Alpine version, the `fileservice`
   user, `WORKDIR`, `ENTRYPOINT`, default `ENV`) is inherited unchanged from the exact
   already-running base; reconstructing a Dockerfile from scratch from `docker history` was
   deliberately avoided (risk of a subtly different Node patch level or UID/GID from the
   already-validated, Inventory-shared base).
3. Built as a **new, MIS-only tag**: `medreich-file-service:mis-v2`
   (`docker build -f services/mis_file_service/Dockerfile.mis-overlay -t medreich-file-service:mis-v2 services/mis_file_service`).
4. The running `medreich-mis-file-service` container was renamed to
   `medreich-mis-file-service-local-rollback` (stopped, preserved — same rollback convention
   already used for every `mis-workbook-builder` cutover) and a fresh container recreated under the
   original name `medreich-mis-file-service`, from `medreich-file-service:mis-v2`, with every other
   flag (`--network mis-net`, `--memory 128m --memory-swap 128m`, the same `-e`/`-v`/`-p` set)
   unchanged from `deploy/Start-MisServices.ps1`.
5. `deploy/Start-MisServices.ps1` updated to default to `medreich-file-service:mis-v2` going
   forward, with the cutover and its rollback recorded in the script's own header comment.

`medreich-file-service:local` itself, and every non-`mis`-prefixed container built from it, were
never touched by any command in this fix.

## 4. Verification evidence

### 4.1 Offline (new, no Docker needed) — `services/mis_file_service/test/server.test.js`

Spins up the **real, unmodified `server.js` module** (not a mock) as a live HTTPS listener on an
ephemeral port, against a throwaway temp `FILES_ROOT` and a throwaway self-signed cert/key/API-key
generated at test start. Run: `node --test test/*.test.js` from `services/mis_file_service/`.

**Result: 26 passed, 0 failed** (one additional symlink-escape test is guarded `if
(process.platform !== 'win32')` and does not run on this Windows dev host — Windows file symlinks
need elevated privilege/Developer Mode; the identical check already exists and is exercised for
`Input` by this same `resolveSafeTarget` function, which the new Output route calls unmodified).

Covers: `resolveSafeTarget` traversal/null-byte/separator/extension rejection and acceptance;
`healthz`; 401 with no/wrong API key on every non-healthz route; Input list/download/metadata
regression; Output publish/metadata regression; the no-overwrite 409; **the new
`GET /files/output/:name` route** — 200 + byte-identical content + matching sha256 + correct
`Content-Type`, 401 unauthenticated, 401 wrong key, 404 for a never-published name, 400 for an
invalid filename, 400/404 for three encoded-traversal variants, cross-zone isolation in both
directions (an Input-only name 404s via the Output route and vice versa), DELETE not routed, and an
unrelated path (`/files/reference/...`) still 404s `NO_SUCH_ROUTE`.

### 4.2 Live — real deployed container, real filesystem

Service recreated per §3, confirmed listening (`docker logs`: `{"level":"INFO","msg":"listening",...}`)
and healthy (`GET /healthz` → `{"status":"ok","input_dir_ok":true,"output_dir_ok":true}`).

**Pre-existing contract regression** — `tests/live_services/mis_file_service_live.py` (unmodified,
the same script that validated this container before this fix), run against the patched container:
**28 passed, 0 failed** — healthz, auth, Input list/metadata/download, traversal/extension
rejection, missing-file 404, Input immutability (PUT/DELETE not routed), Output publish + metadata
+ no-overwrite, cross-project isolation (no Inventory filename visible through the MIS service; the
test's uploaded Output file does **not** land in the Inventory Output folder), and Input files
unchanged (sha256 + mtime) after the whole run.

**New capability, live round trip** — `tests/live_services/mis_file_service_output_read_live.py`
(new), against the same real container and the real `C:\Medreich-Replica\files\MedreichMIS` host
directory: **14 passed, 0 failed**. Evidence file:
`test-output/mis_file_service_output_read_live_20261029T143649.json`.

| Check | Result |
|---|---|
| `PUT /files/output/MIS_FSOUTREADTEST_20261029T143649.xlsx` | `201`, sha256 `9f05ea94373a85e50bd7acc7f3b62a3282b8f88b2cd8dfb0af4c09c1e30c7f82` |
| `GET /files/output/<name>` without `X-API-Key` | `401` |
| `GET /files/output/<name>` with a wrong key | `401` |
| `GET /files/output/<name>` | `200`, body byte-identical to the uploaded payload |
| downloaded body sha256 | `9f05ea94373a85e50bd7acc7f3b62a3282b8f88b2cd8dfb0af4c09c1e30c7f82` — matches the upload |
| `Content-Type` | `application/octet-stream` |
| `GET /files/output/<name>/metadata` sha256 | `9f05ea94373a85e50bd7acc7f3b62a3282b8f88b2cd8dfb0af4c09c1e30c7f82` — matches download |
| host-filesystem copy sha256 (`C:\Medreich-Replica\files\MedreichMIS\Output\<name>`) | `9f05ea94373a85e50bd7acc7f3b62a3282b8f88b2cd8dfb0af4c09c1e30c7f82` — **download, metadata, and disk all agree** |
| `GET` a never-published name | `404 NOT_FOUND` |
| `GET` with an encoded-traversal name targeting the API-key secret | `400`/`404`, API key never appears in the body |
| `GET` with a disallowed extension | `400 INVALID_PATH` |
| re-`PUT` the same name | `409` (no-overwrite rule unaffected by the new route) |
| content after the rejected overwrite | unchanged |

The test file created by this verification
(`C:\Medreich-Replica\files\MedreichMIS\Output\MIS_FSOUTREADTEST_20261029T143649.xlsx`) is kept on
disk as evidence, per the project's no-deletion policy, exactly like every prior
`MIS_FSTEST_*`/`MIS_WF*_REPORT_*` artifact already there.

### 4.3 Regression — WF-1 through WF-5 / full offline suite

`pytest -q --tb=short` from the authoritative repo root: **1,326 passed, 7 skipped, 1 xfailed** —
identical to the pre-fix baseline recorded in `CLAUDE.md` §9 (2026-10-29). This change is additive
only (one new router branch, one extracted-but-behaviourally-identical helper); it touches no SQL,
no n8n workflow JSON, no Python builder code, so a fully green, unchanged offline suite is the
expected and observed outcome. The MIS workbook-builder container
(`medreich-mis-workbook-builder`, image `medreich-workbook-builder:mis-v6`) was found stopped at
session start (the same recurring Docker-Desktop-restart pattern already documented for WF-4/WF-5,
`CLAUDE.md` §5.4/§5.5) and was restarted; its own `/healthz` reports normally
(`{"status":"ok","phases":[...,"mis_wf4_reporting","mis_wf5_reporting"],...}`). No builder code was
modified by this fix, so no builder-specific live re-run was performed beyond this health check —
the File Service change is independent of and does not touch the builder's own HTTP contract.

## 5. Remaining prerequisites for WF-6 integration

This fix removes the ONE infrastructure blocker `phase-7-wf5-offline.md` §2 disclosed
(`docs/migration/phase-7-wf5-offline.md`'s own §8 open-questions list is updated accordingly). What
is still genuinely open, unchanged by this fix:

1. **No n8n node yet exercises the new route.** This fix is service-layer only — no n8n workflow
   JSON was built, generated, or validated against it. A future WF-6 workflow (or a revision of an
   existing one) that wants to read a published Output artifact back still needs its own HTTP
   Request node wired to `GET /files/output/:name`, following the same credential/error-handling
   conventions `CLAUDE.md` §6 already mandates for every other node.
2. **OQ-P2-01 is resolved (BS_PL_WORKBOOK); OQ-P2-02 (the five "dormant" units) is not** —
   unrelated to this fix, but still the thing that blocks WF-6's final report CONTENT, per
   `CLAUDE.md` §7/§11.
3. **WF-5's own live-validated run used the filesystem hand-off, not this new route** — that run
   remains valid, documented evidence of how WF-5 actually executed; it is not retroactively
   rewritten. A FUTURE WF-5 (or WF-6) run is free to use the new route instead.
4. **This fix was validated standalone (Node unit suite + live round trip against the real
   container), not through an actual n8n HTTP Request node call.** The route itself follows the
   exact same contract (method/path/headers/status codes/body) as the already n8n-proven
   `GET /files/input/:name`, so no new n8n-specific risk is expected — but that is an inference
   from an identical contract, not a live n8n execution of this exact route. A future WF-6 build
   should still include its own controlled live n8n test of the new route as part of that phase's
   own offline-first → live gate, per `CLAUDE.md` §2.
5. **No listing route exists for `Output`.** If a future phase needs to discover a published
   filename it doesn't already know (rather than being told it, e.g. via a prior phase's own
   `output_file_name` SQL column — WF-4/WF-5 already record this in `calc.wf{4,5}_result`), that
   would require a separate, not-yet-built `GET /files/output` route. Not needed for WF-6 as
   currently scoped (each upstream phase's run row already names its own output file).

## 6. Files touched by this fix

| File | Change |
|---|---|
| `services/mis_file_service/server.js` | **new** (recovered + patched source, version-controlled for the first time) |
| `services/mis_file_service/package.json` | **new** (recovered, `test` script pointed at the new suite) |
| `services/mis_file_service/Dockerfile.mis-overlay` | **new** (MIS-only overlay build) |
| `services/mis_file_service/test/server.test.js` | **new** (26 offline tests) |
| `tests/live_services/mis_file_service_output_read_live.py` | **new** (14 live round-trip checks) |
| `deploy/Start-MisServices.ps1` | updated: file-service image tag `local` → `mis-v2`, cutover documented in the header comment |
| `docs/migration/phase-7-wf5-offline.md` | amended §2 and §8: gap marked resolved, pointer added |
| `docs/migration/mis-workbook-builder-inventory.md` | amended: Output-read capability noted as now available to any phase |
| `CLAUDE.md` (this repo + its OneDrive mirror) | this fix summarized in §5.5/§6/§7/§11 |
| `docs/migration/wf6-dormant-profit-centre-audit-requirement.md` | **new**, unrelated to this fix — see that file |

Docker state changed (not a file, but worth recording here): `medreich-mis-file-service` container
recreated from `medreich-file-service:mis-v2`; prior container preserved, stopped, as
`medreich-mis-file-service-local-rollback`; `medreich-file-service:local` and every Inventory
Automation container/image left untouched; `medreich-mis-workbook-builder` restarted (found
stopped, unrelated to this fix, same recurring Docker-Desktop pattern already documented
elsewhere).
