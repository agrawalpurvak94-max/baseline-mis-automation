# MIS File Service — build and runtime configuration

Standalone, source-based build (2026-11-20 isolation refactor). Builds entirely from this
directory (`services/mis_file_service/`) using only this project's own `server.js`/`package.json`
and the public `node:24.21.0-alpine3.24` base image. No Inventory Automation image, path, or
source file is referenced by the build.

## Build

```
docker build -f Dockerfile.mis -t medreich-file-service:<next-tag> .
```

Build context is this directory only. **Pick `<next-tag>` against `docker images`/`docker ps` at
build/cutover time** — at the time this document was written (2026-11-20), the live production
container was already running `medreich-file-service:mis-v3`; this document's own build/test runs
used the distinct tag `isolation-test` to avoid any collision.

## Runtime configuration

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `FILES_ROOT` | no | `/data` | Root of the three zone directories: `Input/`, `Output/`, `Intermediate/` |
| `PORT` | no | `8443` | HTTPS listen port |
| `NODE_ENV` | no | `production` (set in image) | Standard Node env flag |
| `TLS_CERT` | **yes** | — | Path to a PEM certificate file for HTTPS |
| `TLS_KEY` | **yes** | — | Path to the matching PEM private key file |
| `API_KEY_FILE` | **yes** | — | Path to a file whose trimmed contents is the required `X-API-Key` header value for every route except `/healthz` |

`server.js` refuses to start if `TLS_CERT`, `TLS_KEY`, or `API_KEY_FILE` are unset (`requireEnv`).

## Mounts

| Container path | Purpose |
|---|---|
| `/data` (or wherever `FILES_ROOT` points) | Bind mount to the host's files root. Must contain (or be writable to create) `Input/`, `Output/`, `Intermediate/` |
| Path named by `TLS_CERT` / `TLS_KEY` | Mount the host's certificate/key files read-only |
| Path named by `API_KEY_FILE` | Mount the host's API-key file read-only |

## User / permissions

Runs as a non-root user `fileservice` (created at build time), matching the image this replaces.
`/data` and `/app` are chowned to `fileservice` at build time; the three zone directories are also
created lazily at runtime via `fs.mkdir(..., { recursive: true })` if missing.

## Ports

`8443` (HTTPS only — the service has no plain-HTTP listener).

## Dependencies

`package.json` declares zero npm dependencies. `server.js` uses only Node.js core modules
(`http`, `https`, `fs`, `crypto`, etc.) — no `npm install`/`npm ci` step is required or run.
