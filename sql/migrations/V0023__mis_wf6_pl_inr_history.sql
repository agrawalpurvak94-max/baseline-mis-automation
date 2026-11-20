-- V0023: board-workbook enhancement -- PL USD's per-period frozen exchange rate.
-- Implements the owner-confirmed decision (board-workbook enhancement session, 2026-11-05):
-- PL USD's monthly Actual columns freeze each closed month's USD conversion at the rate in effect
-- when that month closed (matching the reference workbook `Medreich India - June 26.xlsx`'s own
-- observed convention: historical PL USD actuals are pasted/frozen, never restated against a
-- later rate; only Budget-column conversions and the CURRENT open period stay rate-formula-linked
-- to the one authoritative, editable rate cell). This table is the SQL-side memory of which rate
-- was actually in effect for each closed period -- NOT the derived USD amount itself (the USD
-- amount is always recomputed, deterministically, from the already-frozen INR actual x this
-- period's own recorded rate; storing only the rate avoids a second, redundant frozen value that
-- could drift from its own formula if the conversion logic ever changes).
--
-- No existing table, procedure, business rule or classification is touched by this migration --
-- purely additive, new table + new procedure (R__23), matching the project's own standing
-- "offline first" convention (CLAUDE.md Sec.2): authored and offline-reviewed first, THEN
-- applied (owner go-ahead, 2026-11-05 board-workbook enhancement session).

CREATE TABLE ref.wf4_usd_rate_history (
    reporting_period   nvarchar(40)   NOT NULL CONSTRAINT PK_wf4_usd_rate_history PRIMARY KEY,
    -- INR per 1 USD, matching the reference workbook's own PL USD!$AT$1 convention (a plain
    -- divisor: inr_lakh / rate * 100 -> usd '000) -- never stored pre-divided or pre-multiplied.
    usd_rate            decimal(19,6)  NOT NULL CONSTRAINT CK_wf4_usd_rate_positive CHECK (usd_rate > 0),
    -- the WF-4 (or WF-6 Finalize) run whose PL USD build actually used/recorded this rate, for
    -- traceability -- never a bare number with no provenance, matching every other disclosed
    -- manual-input convention this project already uses (Mapping!B29, the nine WF-4 POC constants).
    recorded_run_id      nvarchar(40)   NOT NULL CONSTRAINT FK_wf4_usd_rate_run REFERENCES run.run (run_id),
    recorded_utc         datetime2(3)   NOT NULL CONSTRAINT DF_wf4_usd_rate_utc DEFAULT SYSUTCDATETIME()
) WITH (DATA_COMPRESSION = ROW);

-- The CURRENT reporting period's own authoritative USD rate -- same disclosed, manually-
-- maintained convention as every wf4_* POC parameter (V0017), read by
-- mis.usp_wf6_prepare_workbook_payload (R__22) and surfaced in the workbook as PL USD's own
-- editable top cell for the open period. Owner-supplied value (board-workbook enhancement
-- session, 2026-11-05): 93 (INR per 1 USD). Historical months' own rates (April 87, May 89, also
-- owner-supplied the same session) are recorded into ref.wf4_usd_rate_history above instead, each
-- tied to the real run_id that used it -- not seeded here, since that table's own FK requires a
-- genuine run.run row, which only exists once each historical month's own live re-run executes.
INSERT ref.parameter (param_name, param_value, source, approved_by, note) VALUES
 (N'wf6_pl_usd_current_rate', N'93', N'Board-workbook enhancement session, 2026-11-05', N'Owner-supplied',
  N'INR per 1 USD for the CURRENT open reporting period only -- PL USD''s own top-cell convention freezes every closed month at its own separately-recorded rate instead (ref.wf4_usd_rate_history); update this row directly to change the current period''s rate going forward.');
