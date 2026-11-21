-- R__23: board-workbook enhancement -- PL INR/PL USD financial-year-progressive monthly history.
-- Read-only against EXISTING calc.wf4_pl_inr_result/calc.wf4_result (no new calc table): for
-- each closed month in the requested range, returns the LATEST run whose technical execution
-- reached PASS/PASS_WITH_WARNINGS for that period -- never recomputed, matching CLAUDE.md's own
-- settled convention that a closed month's figure is frozen, not retroactively re-derived.
-- content_audit_passed is returned alongside (NULL if never run, per V0019) so the workbook
-- builder can disclose which months are technical-execution-only vs fully content-audited,
-- without EXCLUDING a technically-valid month just because its content audit was never run (the
-- five real 2026-11-04 historical months have no content audit on file -- see
-- Test Run 4th Nov.md -- and would otherwise all silently disappear from the grid).
--
-- Companion: mis.usp_wf6_record_usd_rate records the PL USD exchange rate actually used when a
-- period's PL USD build runs, into ref.wf4_usd_rate_history (V0023) -- the frozen-rate memory a
-- LATER period's own PL USD build reads back for every ALREADY-CLOSED month, so a rate change
-- going forward never restates history (owner-confirmed decision, board-workbook enhancement,
-- 2026-11-05).
--
-- Purely additive: no existing table, procedure or business rule is touched. Authored and
-- offline-reviewable here; NOT yet applied to any SQL Server instance.

CREATE OR ALTER PROCEDURE mis.usp_wf6_get_pl_inr_history
    @fy_start_period   nvarchar(7),   -- e.g. '2026-04' -- first month of the fiscal year, inclusive
    @through_period    nvarchar(7)    -- e.g. '2026-10' -- last month to include, inclusive
AS
BEGIN
    SET NOCOUNT ON;

    IF @fy_start_period IS NULL OR @through_period IS NULL OR @fy_start_period > @through_period
        THROW 50910, N'mis.usp_wf6_get_pl_inr_history: @fy_start_period and @through_period must both be given, with @fy_start_period <= @through_period.', 1;

    ;WITH ranked_runs AS (
        SELECT r.run_id, r.reporting_period, r.status, r.content_audit_passed,
               ROW_NUMBER() OVER (PARTITION BY r.reporting_period ORDER BY r.created_utc DESC) AS rn
          FROM calc.wf4_result r
         WHERE r.reporting_period BETWEEN @fy_start_period AND @through_period
           AND r.status IN ('PASS', 'PASS_WITH_WARNINGS')
           AND NOT EXISTS (SELECT 1 FROM ctl.run_supersession_run sup WHERE sup.run_id = r.run_id)   -- a deleted/superseded run (R__25) is no longer history
    )
    SELECT rr.reporting_period, rr.run_id, rr.status, rr.content_audit_passed,
           p.line_key, p.actual_lakh, p.budget_lakh
      FROM ranked_runs rr
      JOIN calc.wf4_pl_inr_result p ON p.run_id = rr.run_id
     WHERE rr.rn = 1
     ORDER BY rr.reporting_period, p.line_key;
END
GO

-- ---- the per-period frozen USD rate, read back by every LATER period's own PL USD build -------
CREATE OR ALTER PROCEDURE mis.usp_wf6_get_usd_rate_history
    @fy_start_period   nvarchar(7),
    @through_period    nvarchar(7)
AS
BEGIN
    SET NOCOUNT ON;

    IF @fy_start_period IS NULL OR @through_period IS NULL OR @fy_start_period > @through_period
        THROW 50911, N'mis.usp_wf6_get_usd_rate_history: @fy_start_period and @through_period must both be given, with @fy_start_period <= @through_period.', 1;

    SELECT h.reporting_period, h.usd_rate, h.recorded_run_id, h.recorded_utc
      FROM ref.wf4_usd_rate_history h
     WHERE h.reporting_period BETWEEN @fy_start_period AND @through_period
     ORDER BY h.reporting_period;
END
GO

-- ---- records the rate a period's own PL USD build actually used, once, at build time ----------
-- Idempotent on the SAME run_id for the SAME period (an immutable-input re-run, e.g. a retry of
-- the same build, must not create a conflicting second row) -- but a DIFFERENT rate recorded
-- later for an ALREADY-recorded period is rejected: a closed period's frozen rate is never
-- silently overwritten (matching the same "a closed month's figure is frozen" rule this whole
-- feature exists to implement). An owner wanting to correct a wrongly-recorded historical rate
-- must do so as a disclosed, explicit action outside this procedure, not as a side effect of
-- re-running a later period's build.
CREATE OR ALTER PROCEDURE mis.usp_wf6_record_usd_rate
    @reporting_period nvarchar(7),
    @usd_rate         decimal(19,6),
    @run_id           nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF @usd_rate IS NULL OR @usd_rate <= 0
        THROW 50912, N'mis.usp_wf6_record_usd_rate: @usd_rate must be a positive number.', 1;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id)
        THROW 50913, N'mis.usp_wf6_record_usd_rate: unknown @run_id.', 1;

    DECLARE @existing_rate decimal(19,6);
    SELECT @existing_rate = usd_rate FROM ref.wf4_usd_rate_history WHERE reporting_period = @reporting_period;

    IF @existing_rate IS NULL
    BEGIN
        INSERT ref.wf4_usd_rate_history (reporting_period, usd_rate, recorded_run_id)
        VALUES (@reporting_period, @usd_rate, @run_id);
    END
    ELSE IF @existing_rate <> @usd_rate
        THROW 50914, N'mis.usp_wf6_record_usd_rate: this period already has a DIFFERENT frozen rate on file -- a closed period''s rate is never silently overwritten.', 1;
    -- else: same rate already recorded for this period -- idempotent no-op, not an error.
END
GO

-- ---- BS PL Format's own monthly history (added 2026-11-05, same session, owner direction:
-- "BS PL Format Sheet ... values for each month & Quarterly ... replicate that") -- the
-- Balance-Sheet-side point-in-time snapshot per period, by mis_format. Deliberately does NOT
-- reuse usp_wf6a_prepare_bs_payload (R__21): that proc returns per-GL rows for attach_expected_
-- balance() to join against a SEPARATE TB-current-month payload at build time -- correct for a
-- single current period, but would mean fetching and joining a TB payload for every historical
-- period too. calc.wf2_line.company_total (bal_carryforward + debit - credit) IS the GL's own
-- balance for that run already -- this proc joins it to ref.pl_bs_mapping directly and
-- aggregates by mis_format, one period at a time, the SAME BS_PL_WORKBOOK/side='BS' authority
-- usp_wf6a_prepare_bs_payload itself uses (never a second, competing classification).
CREATE OR ALTER PROCEDURE mis.usp_wf6_get_bs_history
    @fy_start_period   nvarchar(7),
    @through_period    nvarchar(7),
    @company_code      varchar(10) = N'1000'
AS
BEGIN
    SET NOCOUNT ON;

    IF @fy_start_period IS NULL OR @through_period IS NULL OR @fy_start_period > @through_period
        THROW 50915, N'mis.usp_wf6_get_bs_history: @fy_start_period and @through_period must both be given, with @fy_start_period <= @through_period.', 1;

    DECLARE @v_bspl int = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'pl_bs_mapping_bs_pl_workbook' AND version_no = 1);
    IF @v_bspl IS NULL
        THROW 50916, N'mis.usp_wf6_get_bs_history: the BS_PL_WORKBOOK pl_bs_mapping version row is missing - apply V0011/R__09 first.', 1;

    ;WITH ranked_runs AS (
        SELECT r.run_id, r.reporting_period,
               ROW_NUMBER() OVER (PARTITION BY r.reporting_period ORDER BY r.created_utc DESC) AS rn
          FROM calc.wf2_result r
         WHERE r.reporting_period BETWEEN @fy_start_period AND @through_period
           AND r.status IN ('PASS', 'WARN')
           AND NOT EXISTS (SELECT 1 FROM ctl.run_supersession_run sup WHERE sup.run_id = r.run_id)   -- a deleted/superseded run (R__25) is no longer history
    )
    SELECT rr.reporting_period, rr.run_id,
           mis_format = op.mis_format,
           balance    = SUM(l.company_total)
      FROM ranked_runs rr
      JOIN calc.wf2_line l ON l.run_id = rr.run_id AND l.gl_class = 'BS'
      JOIN ref.pl_bs_mapping op
        ON op.version_id = @v_bspl AND op.source_authority = 'BS_PL_WORKBOOK'
       AND op.side = 'BS' AND op.cocd = @company_code AND op.gl = l.gl
     WHERE rr.rn = 1
     GROUP BY rr.reporting_period, rr.run_id, op.mis_format
     ORDER BY rr.reporting_period, op.mis_format;
END
GO

-- ---- per-GL monthly history for the PL / BS sheets (added 2026-11-18, customer feedback #8) -----------
-- "BS & PL monthly columns will be available once we run RAW TB and the full engine for the previous month ...
-- for the selected period, previous data should come up." The client's monthly RAW TBs are CUMULATIVE year-to-date, and
-- calc.wf2_line.company_total (= bal_carryforward + debit - credit) already holds each GL's cumulative balance for every
-- run -- so nothing new needs to be stored; this proc only READS the latest successful TB Current Month (WF-2) run of each
-- period in the fiscal year and returns (period, gl, balance). Read-only, additive; the workbook builder derives monthly
-- movements by difference. A period with no successful run simply returns no rows (the sheet then shows N/A, never 0).
CREATE OR ALTER PROCEDURE mis.usp_wf6_get_gl_history
    @fy_start_period   nvarchar(7),
    @through_period    nvarchar(7)
AS
BEGIN
    SET NOCOUNT ON;

    IF @fy_start_period IS NULL OR @through_period IS NULL OR @fy_start_period > @through_period
        THROW 50917, N'mis.usp_wf6_get_gl_history: @fy_start_period and @through_period must both be given, with @fy_start_period <= @through_period.', 1;

    ;WITH ranked_runs AS (
        SELECT r.run_id, r.reporting_period,
               ROW_NUMBER() OVER (PARTITION BY r.reporting_period ORDER BY r.created_utc DESC) AS rn
          FROM calc.wf2_result r
         WHERE r.reporting_period BETWEEN @fy_start_period AND @through_period
           AND r.status IN ('PASS', 'WARN')
           AND NOT EXISTS (SELECT 1 FROM ctl.run_supersession_run sup WHERE sup.run_id = r.run_id)   -- a deleted/superseded run (R__25) is no longer history
           AND r.reporting_period LIKE '[0-9][0-9][0-9][0-9]-[0-9][0-9]'   -- real periods only (test labels such as 2026-07B are not months)
    )
    SELECT rr.reporting_period, l.gl, balance = l.company_total
      FROM ranked_runs rr
      JOIN calc.wf2_line l ON l.run_id = rr.run_id
     WHERE rr.rn = 1
     ORDER BY rr.reporting_period, l.gl;
END
GO

-- ---- Plant wise Exp: per-plant monthly expense history (added 2026-11-18, customer request) --------------------------------
-- The `Plant wise Exp` sheet shows each earlier month of the fiscal year as its own block. The client's RAW TBs are
-- cumulative year to date and every WF-4 run already stores each fact's amount per profit centre (calc.wf4_fact_unit, lakh),
-- so nothing new is stored: this proc READS the latest successful WF-4 run of each period and returns the Expenses /
-- Depreciation facts by profit centre. The workbook builder folds them into plant columns with the same rules as
-- `Plant wise` and takes monthly movements by difference. A period with no successful run returns no rows (N/A on the sheet).
CREATE OR ALTER PROCEDURE mis.usp_wf6_get_plant_exp_history
    @fy_start_period   nvarchar(7),
    @through_period    nvarchar(7)
AS
BEGIN
    SET NOCOUNT ON;

    IF @fy_start_period IS NULL OR @through_period IS NULL OR @fy_start_period > @through_period
        THROW 50918, N'mis.usp_wf6_get_plant_exp_history: @fy_start_period and @through_period must both be given, with @fy_start_period <= @through_period.', 1;

    ;WITH ranked_runs AS (
        SELECT r.run_id, r.reporting_period,
               ROW_NUMBER() OVER (PARTITION BY r.reporting_period ORDER BY r.created_utc DESC) AS rn
          FROM calc.wf4_result r
         WHERE r.reporting_period BETWEEN @fy_start_period AND @through_period
           AND r.status IN ('PASS', 'PASS_WITH_WARNINGS')
           AND NOT EXISTS (SELECT 1 FROM ctl.run_supersession_run sup WHERE sup.run_id = r.run_id)   -- a deleted/superseded run (R__25) is no longer history
           AND r.reporting_period LIKE '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
    )
    SELECT rr.reporting_period, fu.profit_centre, f.op_main, f.op_mapping,
           amount_lakh = SUM(fu.amount_lakh)
      FROM ranked_runs rr
      JOIN calc.wf4_fact f       ON f.run_id = rr.run_id AND f.op_main IN (N'Expenses', N'Depreciation')
      JOIN calc.wf4_fact_unit fu ON fu.run_id = f.run_id AND fu.gl = f.gl
     WHERE rr.rn = 1
     GROUP BY rr.reporting_period, fu.profit_centre, f.op_main, f.op_mapping
     ORDER BY rr.reporting_period, fu.profit_centre, f.op_main, f.op_mapping;
END
GO
