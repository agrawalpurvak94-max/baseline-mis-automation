# Workbook Builder image — rollback record (2026-11-19, 18:22 IST)

Written before any further change in the pilot-stabilisation task. **No rollback was executed.** Nothing here deletes anything.

## 1. What is running and what is protected

| Item | Value |
|---|---|
| Container | `medreich-mis-workbook-builder` (id `e59c7308bbc0c84b9486c9d7f20dc6e374c6c72dea77cff902bc9a7dceb65d70`), created 2026-11-19T12:26:35Z |
| **Image ID the container actually runs** | `sha256:7a1822823c79d506dc40e263b7433c4eb7bfd231e66eca160d8d1421874c71ee` |
| Repository / created | `medreich-workbook-builder`, image created 2026-11-19T12:26:30Z (17:56:30 IST), 270 MB |
| Mutable tag | `medreich-workbook-builder:mis-v9` (re-pointed by every in-place rebuild) |
| **Protected rollback tag (new)** | **`medreich-workbook-builder:mis-v9-rollback-20261119-1822`** |
| Verified | both tags resolve to the identical image ID above (`docker image inspect`); the image lists exactly those two tags |
| Contains the latest code | yes — checked inside the running container: `forward_hidden_columns`, `component_from_mapping`, `getpivotdata_terms`, `_item_visible`, `force_hidden` are present, and `format_profiles/pl_inr.json` / `bs_pl_format.json` have the same MD5 as the repository copies (`79b94f4d…`, `ba2ae67f…`) |

This is the state delivered to the customer files `679bbc91` / `3a714ec9` / `3b8705d1`: round 5 (GETPIVOTDATA `AT`, solid Actuals grey, BS PL Format lines, `PT_Mapping3` filter) **plus** the hidden forward-looking columns.
It does **not** contain the Manual Entries persistence work of this task (see `pilot-environment-and-manual-entries.md` §D) — that is source and SQL only; no image was built.

### Running container configuration (values are paths / numbers, no secrets)

* Restart policy `no` (unchanged). Memory limit 1 GiB. User `wbbuilder`. Network `mis-net`. Port `127.0.0.1:18444 -> 8443`.
* Mounts (read-only): `C:\Medreich-Replica\certs -> /certs`, `C:\Medreich-Replica\secrets\mis_wbb_api_key.txt -> /run/secrets/wbb_api_key`.
* Environment: `PORT=8443`, `API_KEY_FILE=/run/secrets/wbb_api_key`, `TLS_CERT=/certs/workbook-builder.crt`, `TLS_KEY=/certs/workbook-builder.key`, `IH_CONFIG_DIR=/app/config`, `MALLOC_ARENA_MAX=2` (baked into the image).

## 2. Can the image used immediately BEFORE the latest rebuild be recovered?

**No — and this is a limitation, not a claim of recovery.**

Searched: all images including untagged/intermediate (`docker images -a`), the dangling filter, the build cache, the containers that were created from builder images, and local build artefacts.

* Today's rebuilds produced (in order) `84bed52ac9b3` (first rebuild, round-5 fixes) and `7a1822823c79` (second rebuild, hidden columns). `84bed52ac9b3` **no longer exists** in Docker (`No such image`; there are no `<none>` images at all).
* The image from before today (round-4 state of `mis-v9`) is likewise gone: the redeploy tool rebuilt `mis-v9` in place and replaced the container, and the old layers were not kept under any tag.
* The Docker build cache (1.94 GB total, 157 MB private) holds layers, not a runnable image tag; no exact image ID can be identified from it, so none is claimed.
* **What does remain** (preserved, untouched): `mis-v9-pre-round2` (`sha256:61be82f78c31…`, created 2026-11-18 17:07 IST — it predates rounds 2–5), `mis-v8` (`sha256:60aeea979cc1…`), and every older `mis-v*` tag, each with its stopped `…-rollback` container.
* Source-level recovery is only partial: the previous **format profiles** are preserved at `services/mis_workbook_builder/format_profiles_prev_2026-11-19/`, but the Python files edited during round 5 (`mis_wf6a_mapping.py`, `mis_wf6a_pl_statements.py`, `mis_sheet_style.py`) were not copied before editing, so a byte-exact pre-round-5 rebuild from source is **not** available. Dated copies of the files changed in *this* task are in `rollback/2026-11-19_pilot_manual_entries/` with `MANIFEST_sha256.txt`.

Going forward the rule is: **never rely on the mutable `mis-v9` tag.** Tag the running image (as above) before every rebuild.

## 3. Exact rollback procedure (NOT executed)

Use only if the running builder misbehaves and you want today's protected build back. Rolling back to the rollback tag replaces a *different* image only if `mis-v9` has been rebuilt since; if nothing was rebuilt, the running container already is this image.

```powershell
# 1. stop MIS first (or: docker stop medreich-mis-workbook-builder)
.\deploy\Stop-MIS-Pilot.ps1

# 2. keep the current container, do not delete it
docker rename medreich-mis-workbook-builder medreich-mis-workbook-builder-superseded-<yyyymmdd-hhmm>

# 3. recreate from the protected tag with the SAME configuration
docker run -d --name medreich-mis-workbook-builder --network mis-net --memory 1g `
  -p 127.0.0.1:18444:8443 --user wbbuilder --label project=medreich-mis `
  -e PORT=8443 -e API_KEY_FILE=/run/secrets/wbb_api_key -e TLS_CERT=/certs/workbook-builder.crt `
  -e TLS_KEY=/certs/workbook-builder.key -e IH_CONFIG_DIR=/app/config `
  -v C:\Medreich-Replica\certs:/certs:ro `
  -v C:\Medreich-Replica\secrets\mis_wbb_api_key.txt:/run/secrets/wbb_api_key:ro `
  medreich-workbook-builder:mis-v9-rollback-20261119-1822

# 4. verify
docker inspect -f '{{.Image}}' medreich-mis-workbook-builder     # must print sha256:7a1822823c79d506dc40e263b7433c4eb7bfd231e66eca160d8d1421874c71ee
.\deploy\Start-MIS-Pilot.ps1                                     # readiness check
```

`docker run` is used here only for this manual recovery; the pilot scripts themselves never create containers.

## 4. Limitations

* Only the **current** build is protected by an exact ID; the pre-rebuild builds of 2026-11-19 are unrecoverable (§2).
* The `mis-v9-rollback-…` tag and its image are never removed by any script in this repository.
