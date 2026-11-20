<#
(Re)creates the two MIS service containers with their memory limits (DL-035). Idempotent: removes and recreates ONLY `medreich-mis-file-service` and
`medreich-mis-workbook-builder`; touches no Inventory container, image, network or file. Secrets are mounted from key FILES (never passed as values, never printed).
Prerequisites: network `mis-net` (docker network create mis-net; the shared n8n container is connected to it), images medreich-file-service:mis-v2 and
medreich-workbook-builder:mis-v3 (docker build -f services/mis_workbook_builder/Dockerfile.mis -t medreich-workbook-builder:mis-v3 services/mis_workbook_builder).
Measured (real 2026-08 workload): builder idle 47 MiB, peak 86 MiB (3x year-end intake 170 MiB); file service 21-32 MiB.

File-service cutover (2026-10-29): medreich-file-service:local -> medreich-file-service:mis-v2, adding the
GET /files/output/:name content read-back route (docs/migration/file-service-output-read.md). Built via
`docker build -f services/mis_file_service/Dockerfile.mis-overlay -t medreich-file-service:mis-v2 services/mis_file_service`
-- an overlay FROM the existing :local image (whose own Dockerfile was never committed to any repo; see that
doc §1), so this is MIS-only: the shared `:local` tag that Inventory Automation's own file-service
containers still reference is never rebuilt or retagged. Rollback: `medreich-file-service:local` unchanged.

File-service cutover (2026-11-04): medreich-file-service:mis-v2 -> medreich-file-service:mis-v3, adding the
Intermediate zone (PUT/GET/metadata) WF-4/WF-5 now publish their own diagnostic workbooks to, so they no
longer share the customer-visible Output zone with WF-6's final deliverable
(docs/migration/unified-final-workbook-design.md). Same overlay Dockerfile, no changes needed, just a new
tag. Rollback: `medreich-mis-file-service-v2-rollback` (stopped, preserved, image mis-v2).
#>
[CmdletBinding()]
param([string]$FilesRoot = 'C:\Medreich-Replica\files\MedreichMIS', [string]$Certs = 'C:\Medreich-Replica\certs', [string]$Secrets = 'C:\Medreich-Replica\secrets')
$ErrorActionPreference = 'Stop'
foreach ($n in 'medreich-mis-file-service', 'medreich-mis-workbook-builder') { docker rm -f $n 2>$null | Out-Null }
# File Service: 128 MiB (no swap), V8 old-space 48 MiB. Streams files; never holds one in memory.
docker run -d --name medreich-mis-file-service --network mis-net --memory 128m --memory-swap 128m `
    -e NODE_OPTIONS=--max-old-space-size=48 -e FILES_ROOT=/data -e PORT=8443 -e API_KEY_FILE=/run/secrets/fas_api_key -e TLS_CERT=/certs/file-service.crt -e TLS_KEY=/certs/file-service.key `
    -v "${FilesRoot}:/data" -v "${Certs}:/certs:ro" -v "${Secrets}\mis_fas_api_key.txt:/run/secrets/fas_api_key:ro" `
    -p 127.0.0.1:18443:8443 --label project=medreich-mis medreich-file-service:mis-v3 | Out-Null
# Workbook Builder: 1 GiB (no swap); ONE gunicorn worker (see Dockerfile.mis) + MALLOC_ARENA_MAX=2 baked into the image.
docker run -d --name medreich-mis-workbook-builder --network mis-net --memory 1g --memory-swap 1g `
    -e PORT=8443 -e API_KEY_FILE=/run/secrets/wbb_api_key -e TLS_CERT=/certs/workbook-builder.crt -e TLS_KEY=/certs/workbook-builder.key -e IH_CONFIG_DIR=/app/config `
    -v "${Certs}:/certs:ro" -v "${Secrets}\mis_wbb_api_key.txt:/run/secrets/wbb_api_key:ro" `
    -p 127.0.0.1:18444:8443 --label project=medreich-mis medreich-workbook-builder:mis-v3 | Out-Null
docker ps --filter label=project=medreich-mis --format '{{.Names}} {{.Status}}'
