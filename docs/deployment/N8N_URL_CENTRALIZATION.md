# n8n service-URL centralization -- SUPERSEDED 2026-11-27

> **This entire mechanism was reverted on 2026-11-27 and is kept below only as historical record.**
> Live testing against the project's actual n8n instance (version 2.29.10, confirmed via
> `docker exec n8n n8n --version`) showed `N8N_BLOCK_ENV_ACCESS_IN_NODE` blocks ANY `$env` read
> inside a node expression -- including one guarded by `||` as this phase built -- *before* the
> fallback is ever evaluated. Every WF-0.1/WF-0.2 v2 submission against the real instance failed
> at its own Config node as a direct result. The fix (same day): every live generator script
> (`n8n/build_mis_wf1.py` through `wf6.py`, and the already-fixed `build_mis_wf0_v2.py`) now emits
> a **plain literal** (`=https://medreich-mis-workbook-builder:8443`, no `$env` anywhere) instead
> of the expression below -- byte-identical in effect when the bundled n8n sits on `mis-net`
> (Docker DNS resolves the literal directly), but with no `$env`-permission dependency at all. See
> `tests/test_mis_n8n_url_config.py`'s module docstring for the live evidence trail. **The 8 live
> workflow files (v2 WF-0.1/0.2 + WF-1..WF-6) do NOT use the mechanism this document describes.**
> Only the confirmed-dead legacy v1 `MIS-WF-0.1`/`MIS-WF-0.2` files (superseded by v2, never
> imported for live use) still carry the `$env` expression below -- disclosed, not a live risk.
>
> **Practical consequence for a customer install:** nothing needs configuring for a bundled n8n on
> `mis-net` (Mode B) -- the literal already resolves correctly. A customer's own, separate n8n
> (Mode A, not joined to `mis-net`) must hand-edit each of the 8 live workflows' one config/Set
> node to its real reachable URL (10 edits total) -- this was always the documented fallback below
> ("Supported alternative"), it is now simply the ONLY mechanism, not a fallback from one that
> works by default.

## (Historical) Status as originally written: implemented (Phase B2.2)

Phase B2.1 investigated and recommended this change without making it;
Phase B2.2 applied it, after explicit approval, to all 10 current workflow files (the two
`OPMIS-*` files remain superseded, 0 hits, untouched).

## What changed

Each workflow's one config/Set node (never scattered across HTTP-request nodes -- see "what
existed before" below) had its two literal `value` fields replaced with an expression that falls
back to the exact prior literal when the environment variable is unset:

```
={{ $env.MIS_FILE_SERVICE_URL || 'https://medreich-mis-file-service:8443' }}
={{ $env.MIS_BUILDER_URL || 'https://medreich-mis-workbook-builder:8443' }}
```

| File | Line(s) edited | Field(s) |
|---|---|---|
| `MIS-WF-0.1 - SAP Input Processing.json` | 96, 102 | `file_service_base_url`, `builder_base_url` |
| `MIS-WF-0.1 v2 - SAP Input Processing.json` | 67, 73 | same |
| `MIS-WF-0.2 - RAW TB Build, Reconciliation & Release.json` | 96, 102 | same |
| `MIS-WF-0.2 v2 - RAW TB Build, Reconciliation & Release.json` | 67, 73 | same |
| `MIS-WF-1 - Inputs.json` | 87, 93 | same |
| `MIS-WF-2 - TB Current Month.json` | 81, 87 | same |
| `MIS-WF-3 - Mapping Currency Budget.json` | 87, 93 | same |
| `MIS-WF-4 - Aggregation Report Generation.json` | 76, 82 | same |
| `MIS-WF-5 - Plant-Level Reporting.json` | 46, 52 | same |
| `MIS-WF-6 - Master Orchestrator.json` | 75, 81 | same |

Exactly 20 `value` fields across 10 files -- nothing else in any file was touched. Verified after
the edit: all 10 files still parse as valid JSON; node count and the full sorted set of node `id`
values are byte-identical before and after the edit, per file (confirmed programmatically, not by
inspection); `MIS-WF-6 - Master Orchestrator.json` still has exactly 21 nodes, matching CLAUDE.md.
No business logic, node wiring/connection, node ID, or any other workflow field changed. No
credential or secret value was introduced into any workflow JSON -- only a `$env` variable
*reference* (a name, not a value) was added, and the two variables it references
(`MIS_BUILDER_URL`, `MIS_FILE_SERVICE_URL`) are non-secret service URLs, never credentials.

## What existed before (Phase B2.1 finding, unchanged)

Every one of the 10 workflow files already centralized both URLs into exactly ONE config/Set node
per workflow (e.g. `Load WF-6 Config`), with every downstream HTTP-request node reading it back via
a cross-node expression such as `={{ $('Load WF-6 Config').first().json.builder_base_url }}`. That
downstream-reference pattern is untouched -- only the two literal values the config node itself
sets were changed to the env-var-with-fallback expression above. This is why the fix is 20 lines,
not hundreds: the project already used the "controlled workflow configuration node" pattern, it
just hard-coded the literal inside that node.

## Security requirement -- a customer-administrator decision, never automatic

This project does **not** set, and does **not** recommend a customer set,
`N8N_BLOCK_ENV_ACCESS_IN_NODE=false` as a default anywhere. That variable's effective default on a
plain self-hosted n8n install has historically been "allowed" (`false`), but:

- A security-hardened self-hosted install, n8n Cloud, or a customer's own policy may set it to
  `true`, blocking `$env` access inside node expressions entirely.
- The user's own brief for this phase states this may be blocked **by default in n8n 2.x**
  specifically. **This could not be independently verified against a real n8n 2.x instance in this
  environment** (no such instance was reachable here) -- treat it as an assertion to confirm with
  the customer's own n8n documentation/admin for the exact version they run, not as something this
  project tested directly.
- Enabling or confirming this setting is **the customer administrator's decision**, made against
  their own security policy. This deployment package never changes it, silently or otherwise.

### Supported alternative when `$env` access is blocked or declined

Because the fix only touches each workflow's single config/Set node, the alternative needs no new
mechanism: **the customer (or their admin) edits that one node's two literal values, per workflow
-- 10 edits total**, to the real reachable URL for each service, instead of relying on the
environment-variable override. This is the documented, always-works fallback; it was not newly
built for this purpose, it is simply "don't use the `$env` path, type the real URL into the node
directly," exactly as the stock workflow did before this change, just pointed at the customer's
real service location instead of the Docker-DNS default.

**This mechanism is the default/recommended path and is conditional on the customer's n8n security
policy. It is not claimed to be universally compatible.** The per-workflow Set-node edit above is
the fallback that works regardless of that policy, and should be presented to a customer admin as
the equally-valid alternative, not a last resort.

## Testing performed

- **Docker-DNS fallback (no env var set):** verified structurally, not via a live n8n expression
  evaluator -- no n8n instance was reachable/startable as a throwaway test container in this
  environment (no n8n image was pulled/cached locally; starting one from this environment was not
  attempted to avoid an uncontrolled network pull mid-implementation). The fallback behavior relies
  on n8n's documented `||` short-circuit expression evaluation: when `$env.MIS_BUILDER_URL` is
  undefined, the expression evaluates to the string literal on the right of `||`, which is
  byte-for-byte the original hard-coded URL in every one of the 20 edited fields (confirmed by
  direct string comparison between the pre-edit literal and the post-edit fallback literal for all
  20 occurrences -- they match exactly). This is n8n's standard, long-documented JavaScript-style
  expression behavior, not a new-version feature; it was **reasoned from n8n's documented
  expression semantics and verified against the literal strings in this repository, not executed
  against a live n8n process**.
- **Env-var override path:** **not tested against a live n8n instance** for the same reason (none
  reachable/startable here without an uncontrolled external pull). What was verified instead: the
  edited expression syntax (`$env.VAR_NAME || 'literal'`) is syntactically identical to other
  existing expressions already present and working in these same workflow files (e.g.
  `={{ String($json.require_budget ?? '1').trim() }}` sits in the same Set node, same `type:
  "string"` field shape, immediately before the edited lines) -- the edit follows an established,
  already-functioning expression pattern in this exact node type, rather than introducing a new or
  unproven syntax. **A live-n8n confirmation of the override path remains a pre-cutover test item,
  not something this phase could execute.**

## Trade-offs considered and rejected (unchanged from Phase B2.1)

- **A single externally-reachable hostname/port by default** -- rejected: still requires a
  customer-side DNS/hosts entry per installation and doesn't help a customer whose n8n cannot
  resolve arbitrary hostnames at all.
- **n8n global `$vars` (Variables feature)** -- functionally similar, but stored inside n8n's own
  database/UI rather than this repository's `.env`, fragmenting the single source of truth.
- **A shared sub-workflow every HTTP node calls via `Execute Workflow`** -- centralizes config but
  adds an extra node/hop to every HTTP call across all 10 workflows, far more invasive than the
  20-line change actually made, for no benefit over the config-node pattern already in place.
