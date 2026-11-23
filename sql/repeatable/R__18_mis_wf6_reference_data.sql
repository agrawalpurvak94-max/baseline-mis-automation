-- R__18: WF-6 disclosed-item catalog (ref.wf6_disclosed_item). The SQL equivalent of Google's
-- config/wf6-config.json "disclosed_poc_items" list -- every item that is known, documented, and
-- MUST surface as a REVIEW reason on every run touching it, never silently applied or resolved.
-- Hand-maintained (business-decision-driven; see docs/migration/phase-8-wf6-offline.md for the
-- provenance of each row), not generated.

-- UPSERT (MERGE), not DELETE + INSERT: calc.wf6_review references item_key (FK_wf6_review_item), so once any run exists a plain DELETE fails
-- (found 2026-11-23, the first time this file was re-applied after runs existed).
MERGE ref.wf6_disclosed_item AS t USING (VALUES
 ('OQ_P2_02_DORMANT_UNITS', 'WF-4', 'BUSINESS_RULE_DIFFERENCE',
  N'RESOLVED 2026-11-23 (owner: follow the client). The five profit centres 1120/1150/1460/1715/1799, which the Google config called dormant and dropped from the function split, are Manufacturing in the client workbook; WF-4 now uses the CLIENT_WORKBOOK variant, so nothing is dropped and PL INR AT101 (P&L per TB + Net PAT) closes. The GOOGLE_CONFIG variant stays in ref.function_unit for audit only.',
  N'none - resolved; ref.function_unit variant CLIENT_WORKBOOK is authoritative', N'CLAUDE.md Sec.7 OQ-P2-02'),
 ('OQ_P2_02_WF5_INHERITED', 'WF-5', 'BUSINESS_RULE_DIFFERENCE',
  N'RESOLVED 2026-11-23: WF-5 reads WF-4''s Current month PL, which now follows the CLIENT_WORKBOOK function split (dormant units in Manufacturing). Its reconciliation R2 on the dormant OTHER column is reported as measured on each run, never forced to zero.',
  N'none - resolved with OQ_P2_02_DORMANT_UNITS', N'CLAUDE.md Sec.7 OQ-P2-02 / Sec.5.5'),
 ('OQ_V1_PL_INR_VARIANCE', 'WF-4', 'EXTERNAL_DATA_DEPENDENCY',
  N'PL INR variance, Client Trial-4 vs the POC export: Total Expenses +INR 5,517, PBT/PAT -INR 4,695 -- root-caused to multiple GETPIVOTDATA calls in the client workbook pointing at stale pivot-cache instances. The automation/oracle figure is treated as authoritative (not a rule change, a confirmation).',
  N'client workbook formula hygiene -- not an on-prem defect', N'CLAUDE.md Sec.7 OQ-V-1'),
 ('OQ_P1_08_POC_HARDCODES', 'WF-4', 'POC_EXCLUSION',
  N'Nine disclosed, yellow-highlighted POC-configured constants are used in place of a live formula in WF-4''s PL INR tab, per the OQ-P1-08 convention -- every other numeric cell in every WF-4 tab is a live formula or genuine pivot.',
  N'replace each constant with its real production source once identified', N'CLAUDE.md Sec.5.4 / phase-6-wf4-offline.md'),
 ('PWA_MANUAL_ADJUSTMENT_REGISTER', 'WF-5', 'CLIENT_CONFIRMATION_REQUIRED',
  N'Every manual/external/unresolved item from the client''s own Plant wise / Plant wise P&L / Plant wise income and exp pivot tabs (export reallocation, per-plant RM-PM, the company-level COGS plug, the Hedging row, the Japan carve-out, CCPC/quantity, MTD/prior-period columns, the CO *0 difference, OBR-10/OBR-11 function-reclass) is disclosed in WF-5 Review, never applied.',
  N'client/business ruling on each item, tracked in WF-5 Review', N'CLAUDE.md Sec.5.5')
) AS s (item_key, workflow_code, category, description, future_production_source, owner_ref)
ON t.item_key = s.item_key
WHEN MATCHED THEN UPDATE SET t.workflow_code = s.workflow_code, t.category = s.category, t.description = s.description,
     t.future_production_source = s.future_production_source, t.owner_ref = s.owner_ref
WHEN NOT MATCHED BY TARGET THEN INSERT (item_key, workflow_code, category, description, future_production_source, owner_ref)
     VALUES (s.item_key, s.workflow_code, s.category, s.description, s.future_production_source, s.owner_ref)
WHEN NOT MATCHED BY SOURCE THEN DELETE;
