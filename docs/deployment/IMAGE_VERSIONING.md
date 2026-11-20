# MIS Image Versioning (Phase B2)

Scope: the two MIS-managed Docker images built from this repository --
`medreich-mis-workbook-builder` (`services/mis_workbook_builder/Dockerfile.mis`) and
`medreich-mis-file-service` (`services/mis_file_service/Dockerfile.mis`). Neither depends on, nor
shares a tag series with, any Inventory Automation image.

## Tag scheme

`<image-name>:standalone-<semver>`, e.g. `medreich-mis-workbook-builder:standalone-1.0.0`.

- `standalone-` marks this as the Phase B1/B2 self-contained build line -- distinct from every
  prior tag (`mis-v1`...`mis-v9` for the Workbook Builder, `mis-v2`/`mis-v3` for the File Service),
  which depended on Inventory Automation's shared base image or an unreproducible base. A customer
  installation should never pull or reference any `mis-vN` tag.
- Semver (`MAJOR.MINOR.PATCH`): PATCH for a bug fix with no contract change, MINOR for an additive
  change (a new route, a new optional field), MAJOR for a breaking change to an existing route's
  request/response shape or removal of a route. `1.0.0` is the first standalone release (this
  phase); it has not yet been cut over to any running production container.

**Never `latest`.** Every compose/deploy reference pins an explicit tag (`.env`'s `WBB_IMAGE`/
`FAS_IMAGE`), so a customer's running stack never silently changes version on a rebuild.

## How a future approved release gets a new version

1. A code change is reviewed and approved (same approval discipline as every other phase in this
   project -- no silent business-logic change, see CLAUDE.md §6/§8).
2. Bump the version per the semver rule above and update `WBB_IMAGE`/`FAS_IMAGE` in the customer's
   `.env` (or the release's documented default).
3. Build with traceability labels set from the real commit:
   ```
   docker compose -f deploy/docker-compose.yml --env-file .env build \
     --build-arg BUILD_COMMIT=$(git rev-parse --short HEAD) \
     --build-arg BUILD_DATE=$(date -u +%Y-%m-%dT%H:%M:%SZ)
   ```
   (Compose also reads `BUILD_COMMIT`/`BUILD_DATE` directly from `.env` if set there instead --
   either way works; see `deploy/docker-compose.yml`'s `build.args`.)
4. Both Dockerfiles bake these into OCI labels (`org.opencontainers.image.version`,
   `.revision`, `.created`) on the built image -- `docker inspect <image> --format
   '{{json .Config.Labels}}'` on any running container always answers "which commit, built when,
   produced this image" without consulting any external log.
5. Keep the prior image tag on disk (do not `docker rmi` it) as the rollback, matching this
   project's existing cutover convention (CLAUDE.md §8's running list of preserved rollback tags)
   -- e.g. keep `standalone-1.0.0` available after cutting `standalone-1.1.0`.
6. Document in the customer's own change log (or this project's `docs/deployment/` folder) which
   version is live and when it was cut over, so "which image produced this month's workbook" is
   always answerable from the compose `.env` alone.

## Identifying which image version produced a specific monthly run

- The running container's image tag is visible via `docker ps --format '{{.Names}} {{.Image}}'` at
  the time of the run.
- The image's OCI labels (`org.opencontainers.image.revision`) pin that tag to an exact git commit,
  once a release is cut with `BUILD_COMMIT` set (step 3 above) -- for a routine local rebuild where
  `BUILD_COMMIT` is left as `unknown`, only the tag itself (not a specific commit) is traceable;
  set `BUILD_COMMIT` whenever traceability actually matters (any customer-facing release).
- No image is ever pushed to a registry in this phase -- these are build-time-only, local-image
  concerns. A future registry-based release process is a separate decision, not implemented here.
