-- V0035: Finance-authoritative force-supersede/delete (2026-11-26). PURELY ADDITIVE: two new nullable/defaulted
-- columns on ctl.run_supersession, no existing column, row or behaviour changed.
--
-- Why: mis.usp_run_supersede (R__25, V0027) refuses (THROW 50986) to record a decision while calc.wf6_result
-- shows the submission's WF-6 master as RUNNING and started within the last 30 minutes. That guard is correct
-- for a run that is genuinely still executing, but a chain that crashed before reaching mis.usp_wf6_finish can
-- leave that row stuck at RUNNING forever (documented 2026-11-21: exactly this happened to a September attempt,
-- and was only resolved by this team calling mis.usp_wf6_finish directly for the stuck run_id). Finance has no
-- way to clear that themselves today -- the delete/supersede action is not actually authoritative.
--
-- This migration only adds the audit columns R__25's amended procedure (same file, same migration round) writes
-- when a Finance user explicitly forces the decision through. The live "is this actually running right now"
-- signal -- n8n's own running-execution count -- is never bypassed by this; only the stale/stuck SQL-row check is.
-- Rollback: sql/rollback/V0035_rollback.sql (hand-run).

ALTER TABLE ctl.run_supersession ADD
    force_override bit           NOT NULL CONSTRAINT DF_run_supersession_force DEFAULT 0,
    force_note     nvarchar(400) NULL;
GO
