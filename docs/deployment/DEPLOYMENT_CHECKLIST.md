# MIS Deployment Checklist (Phase B2.1)

For a customer IT engineer with no prior context on this project. Each step links to the detailed
section in `DEPLOYMENT_GUIDE.md` that explains it.

- [ ] **1. Repository access.** Obtain access to the private GitHub repository and the approved
      release/tag to deploy (not yet created -- a later phase; for now, the authoritative source is
      the reviewed working tree).
- [ ] **2. Download/clone.** Clone (or extract) the approved release onto the Docker host.
- [ ] **3. Copy the example configuration.** `cp .env.example .env` (repo root). `.env` is
      git-ignored -- never commit it. (`DEPLOYMENT_GUIDE.md` §2)
- [ ] **4. Enter server details and file paths.** Fill in `.env`: `FILES_ROOT_HOST` (your Input/
      Output/Intermediate file tree -- see §1 below if it lives on a Windows or Linux file server),
      `CERTS_DIR`, `WBB_API_KEY_FILE`/`FAS_API_KEY_FILE` (generate fresh random keys), host ports.
      SQL Server connection details go in a separate file-based secret, never in `.env`
      (`DEPLOYMENT_GUIDE.md` §3).
- [ ] **5. Configure n8n.** Decide Mode A (your own existing n8n) or Mode B (bundled minimal n8n,
      `--profile with-n8n`) -- not both. For Mode A today, note the Docker-network-join constraint
      in `DEPLOYMENT_GUIDE.md` §4 (a centralization fix is designed but not yet implemented -- see
      `N8N_URL_CENTRALIZATION.md`). Import the 12 workflow JSON files either way.
- [ ] **6. Start the services.** `docker compose --env-file .env up -d` (add `--profile with-n8n`
      for Mode B). Confirm both MIS services report `healthy`: `docker compose ps`.
- [ ] **7. Verify connectivity.**
      - File-server path reachable and writable from the Docker host: run
        `deploy/Test-MisDeploymentPaths.ps1` (new in this phase -- see §6 of
        `TESTING_STRATEGY.md`).
      - Both services' `/healthz` respond (the healthcheck in `docker compose ps` already proves
        this, or curl directly with the API key).
      - If Mode A: confirm your n8n can actually reach `https://medreich-mis-workbook-builder:8443`
        and `https://medreich-mis-file-service:8443` -- by network join, hosts-file + port-forward,
        or (if approved) the env-var centralization fix.
- [ ] **8. Execute a controlled test run.** Run a single period through Direct RAW TB mode first
      (fewer upstream dependencies than Full SAP mode) with a non-production test workbook, confirm
      a final workbook is published to `FILES_ROOT_HOST/Output/`, and confirm the Finance UI
      (`tools/mis_tester_ui`, started separately per `DEPLOYMENT_GUIDE.md` §6) reports the run
      correctly before relying on the installation for a real monthly close.

## What this checklist deliberately does not include

- SQL Server installation/migration (a DBA-owned step, `sql/migrate/Invoke-MisMigrate.ps1`, run
  separately -- not part of this Docker deployment).
- Creating the private GitHub repository or an approved release (a later phase of this project,
  not yet done).
- Editing any n8n workflow JSON file to change its service URLs (intentionally not implemented in
  this phase -- see `N8N_URL_CENTRALIZATION.md`).
