# PL Classification — which authority actually works (OQ-P2-01 evidence)

## The dispute (OQ-P2-01)

Two sources claim to govern PL classification (Main grouping / Grouping per GL):
- **D-062** (text): names the reference workbook's `PL ` tab (300 rows) as "the SINGLE AND FINAL
  authoritative source."
- **Phase 2 directive**: names the **BS_PL workbook** (`Medreich India - BS_PL.xlsx`, 299 PL rows
  + 553 BS rows) as the source.

They disagree on **80 `Grouping` values** plus 1 extra GL (5100450). `Main grouping` has 0
conflicts, so section rollups are unaffected — only sub-line detail.

## What actually works: BS_PL_WORKBOOK — confirmed by real, live executions

Despite D-062's text, every **executed** Google workflow — and every **on-prem live run** built
to reproduce it — actually uses the **BS_PL-workbook family** as the real operational authority,
and it works cleanly:

| Evidence | Finding |
|---|---|
| Executed Google **WF-2** (2026-08-31, LOCKED) | Used COA (= BS_PL family) exclusively for its mapping columns. PASS. |
| Executed Google **WF-3** (2026-10-21, execution `10113`) | `pl_operational_index_size=299`, `bs_operational_index_size=553` — **exact match to BS_PL row counts**, not the reference tab's 300. `authority_disagreement_count=2`, both whitespace-only (not genuine conflicts) — consistent with BS_PL, inconsistent with the reference tab (which has 80 genuine conflicts vs COA). GL 3104000 (Sales / Other Operational Income Toll) correctly mapped. `status=PASS_WITH_WARNINGS`. |
| On-Prem **WF-2** live run (`MED-MIS-20261026-160807-667f4b`) | Built on BS_PL_WORKBOOK (+ reference tab carried side-by-side, never merged). `status=WARN`, 0 unmapped PL GLs, GL 3104000 OK, `business_validated=1`. |
| On-Prem **WF-3** live run (`MED-MIS-20261027-150921-d471ce`) | Same BS_PL_WORKBOOK primary authority. `status=PASS_WITH_WARNINGS`, 0 unmapped PL GLs, 2 authority disagreements (matches Google exactly), GL 3104000 OK, `business_validated=1`. |

**The reference workbook's `PL ` tab (D-062's named source) is never actually consulted by any
executed workflow** — it sits loaded as a second, unused authority. When on-prem code compares
operational-vs-reference-tab directly (the `oq_p2_01_disagreement` check), it finds **40 real
disagreements** on the live 2026-07 period — the same figure independently measured by both WF-2
and WF-3's separate implementations.

## Bottom line

**BS_PL_WORKBOOK is the authority that is proven to work** — it is what the executed Google
pipeline actually ran on, it maps every real PL GL with no failures, and it passes GL 3104000's
named regression check. The reference `PL ` tab D-062 names in text has never been exercised by a
real, successful run; if activated, it would introduce 40 real reclassifications on the current
period's data (not just cosmetic ones).

**OQ-P2-01 is NOT resolved by this finding** — it is evidence for whoever rules on it, not a
decision. On-Prem code never silently picks a side: both authorities are loaded in
`ref.pl_bs_mapping`, compared, and logged as a non-blocking disagreement; `ref.ref_version.is_active`
stays 0 for both until the owner/Finance rules.

Full evidence trail: `M0-Baseline/WF6_EXECUTION_FORENSICS.md` (§4, executed WF-6 chain),
`docs/migration/phase-2-reference-foundation.md` §5 (the 80-conflict measurement), and the
authoritative repo's `docs/migration/phase-4-wf2-offline.md` §2 / `phase-5-wf3-offline.md` §1.3
and §6 (full WF-2/WF-3 writeups — not yet mirrored into this OneDrive copy of `docs/migration/`).
