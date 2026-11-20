# WF-6 Post-Run Requirement: Dormant/Disputed Profit-Centre Audit Report

> **Status (2026-10-29, updated): requirement recorded, content logic STILL NOT implemented.**
> WF-6 itself now exists (`docs/migration/phase-8-wf6-offline.md`) and its SQL recording hook,
> `mis.usp_wf6_record_audit_report` (R__19), is live — it correctly THROWs (50634) if called
> before a WF-6 run reaches a terminal `PASS`/`REVIEW`/`FAIL` status, enforcing §2's trigger rule
> below. No WF-6 run has yet reached a terminal state with a real final workbook to audit against
> (phase-8 doc §9), so the audit's own content logic — the actual source/output comparison, the
> report rows, the disposition classification — is correctly still not built. Building it now
> would still be premature.

## 1. Purpose

Every WF-1…WF-5 run to date carries at least one disclosed, unresolved classification question
(OQ-P2-02: whether the five "dormant" profit centres — 1120/1150/1460/1715/1799 — belong in the
Manufacturing function split or should be dropped, per CLAUDE.md §3/§7). WF-4 and WF-5 both
default to the GOOGLE_CONFIG (dormant-dropped) variant and disclose the alternative, never forcing
a resolution. This is the right call for the TECHNICAL gate (neither phase's `status`/reconciliation
is blocked by it), but it means a profit centre currently treated as dormant could have real,
non-zero activity silently excluded from — or wrongly included in — the final report, with nothing
in the normal run output calling attention to it.

WF-6, once it exists and produces the final consolidated MIS output, must therefore run a SEPARATE,
dedicated audit pass whose only job is to surface exactly this: **any dormant or disputed profit
centre that actually has non-zero activity in the source or in what the report chose to print**,
so a human (Finance/owner) can see and rule on it — never silently decided by the automation.

## 2. Trigger

**After** a WF-6 run reaches a terminal state and its final output workbook has been generated and
published (same publication-verification rule as every other phase, CLAUDE.md §6). This audit is
never run speculatively, never per-upstream-phase, and never substitutes for WF-6's own
reconciliation — it is an ADDITIONAL, separate report, the same relationship the already-existing
"audit workbook" has to the main 8-tab deliverable (CLAUDE.md §3/§6 item 7: "generated only after
the full WF-1…WF-6 chain reaches a terminal state — never speculatively, never per-workflow").

## 3. Authority and inputs

- **Source and mapping authority:** whatever WF-6 itself used for its final run — currently
  BS_PL_WORKBOOK per OQ-P2-01's resolution (CLAUDE.md §3/§7, adopted 2026-10-29). This audit does
  NOT re-derive classification independently; it reads the SAME authority WF-6's own run already
  applied, so its findings are about WHICH rows that authority marks dormant/disputed — not a
  second, competing classification.
- **Profit-centre dormant/disputed status:** `ref.function_unit`'s two recorded variants
  (GOOGLE_CONFIG dormant-dropped vs. the client-workbook variant that includes them), plus any
  other profit centre the business has separately disputed (a free-text disposition field, not a
  fixed enum — new disputes will arise that this schema cannot predict in advance).
- **Exact values and signs preserved** — this is an audit of real monetary activity; no rounding,
  no sign-flipping, no lakh conversion collapsing a non-zero amount into an apparently-zero display
  value. Report at the same precision the underlying `decimal` SQL columns already carry
  (`decimal(38,10)`, per V0013).

## 4. Required report fields (one row per flagged profit centre × GL, or a rolled-up net per
profit centre — both levels, per §5)

| Field | Description |
|---|---|
| Profit centre | the code (e.g. `1150`) |
| GL / account | the specific account(s) carrying the activity, where traceable to that level |
| Source value | the amount as it appears in the authoritative source (RAW TB / the mapping authority's own figures) |
| Output value | the amount as it appears (or is absent) in WF-6's final published report |
| Net variance | source minus output, signed |
| Individual variance(s) | per-GL breakdown where the net is an aggregate of more than one line |
| Source workbook/report | filename and, where applicable, sheet/tab |
| Run ID | the WF-6 `run_id` (and, where traceable, the contributing upstream WF-4/WF-5 `run_id`s) that produced the figures being compared |
| Disposition | one of: `EXPECTED` (dormant and genuinely zero/immaterial — not actually a finding), `DORMANT_WITH_ACTIVITY` (classified dormant but has non-zero real activity), `DISPUTED` (client and automation authorities disagree on treatment), `UNRESOLVED` (neither authority has ruled) |
| Evidence required | what a reviewer would need to check before signing off (e.g. "confirm against RAW TB GL 4015000 for period X") |
| Business disposition required | explicit Yes/No — does this finding require a Finance/owner ruling before the figure can be treated as final |

## 5. Rollup

Report BOTH:
- the **net** figure per profit centre (matching the shape of the already-measured OQ-P2-02
  regression example, §6), AND
- the **individual** GL-level variances that compose that net,

so a reviewer can see both "does this matter in aggregate" and "where exactly does it come from" —
a net of zero can still hide two large, offsetting individual variances that are each independently
worth a Finance ruling.

## 6. Regression example (verification target, NOT a hardcoded rule)

The already-measured OQ-P2-02 finding — profit centres **1150 and 1799**, net discrepancy
**−₹6,448.87** (64× the project's INR 100 tolerance), measured when WF-4 built its function split
under the two competing `ref.function_unit` variants (CLAUDE.md §7) — is the regression example
this future audit report's own test suite should reproduce exactly, to prove the report-building
logic is correct BEFORE it is trusted on a real WF-6 run.

**This is a verification target, not an assumption about future discrepancies.** The actual
discrepancy on any given WF-6 run may be a different amount, involve different profit centres
(including 1120/1460/1715, the other three recorded as dormant, or any newly-disputed one), or be
exactly zero. The audit logic must compute whatever the real source/output comparison produces for
that run — never assume, cap, or default to the ₹6,448.87 figure.

## 7. What this document deliberately does NOT do

- It does not build the report. No SQL migration, no builder phase, no n8n node exists yet for
  this.
- It does not pick which of the two `ref.function_unit` variants is "right" — that is OQ-P2-02,
  still an open owner/Finance decision (CLAUDE.md §7).
- It does not run against any current WF-5 (or earlier) output — this is explicitly a WF-6,
  post-final-output requirement, per the task that created this document.
