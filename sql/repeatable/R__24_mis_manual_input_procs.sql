-- R__24 (2026-11-20): Manual inputs from the workbook's Manual Entries tab. Tables: V0025 (ctl.manual_input_set / _value, immutable).
-- Error numbers 50930-50959 are reserved for this file (50937: an upload naming another month, added 2026-11-20). Nothing here updates or deletes a stored set.
-- 2026-11-24: the allow-list of OPTIONAL key prefixes moved off a hardcoded LIKE chain onto ref.manual_entry_key_prefix (V0033); seeded here
-- (the same file that owns mis.usp_manual_input_load) so a future optional-key family is one additive INSERT, never another procedure edit.

IF NOT EXISTS (SELECT 1 FROM ref.manual_entry_key_prefix WHERE prefix = N'cogs_rmpm:')
INSERT ref.manual_entry_key_prefix (prefix, description) VALUES
 (N'cogs_rmpm:', N'Per-plant RM PM COGS input (2026-11-18, Plant wise / Plant wise P&L).'),
 (N'cogs_other:', N'Per-plant Other COGS input (2026-11-18, Plant wise / Plant wise P&L).'),
 (N'japan:', N'Unit-7 Japan carve-out line (2026-11-18, Plant wise P&L).'),
 (N'exports_realloc:', N'Sales Register Exports re-allocation, per plant per month (2026-11-20).'),
 (N'reclass\_', N'Typed reclass added to a PL INR line''s own formula (2026-11-23); exact set is closed in Python (manual_input_file.RECLASS_KEYS). Underscore escaped (ESCAPE ''\''): LIKE treats _ as a wildcard.'),
 (N'qty:', N'Per-plant quantity (lakh units), Plant wise P&L row 53/55 (2026-11-24, client feedback round).'),
 (N'plant_exp:', N'Typed adjustments added to a Plant wise Exp cell on top of its own live formula (2026-11-24, client feedback round).');
GO

-- The inputs a run must have (blank is NOT allowed for these: enter 0 when there is none). Single source for load + WF-4.
CREATE OR ALTER FUNCTION mis.fn_manual_required_keys ()
RETURNS TABLE
AS RETURN (
    SELECT k FROM (VALUES
        (N'manpower_reclass_lakh'), (N'sales_promotion_ic_lakh'), (N'intercompany_sales_usd_lakh'), (N'meiji_sales_lakh'),
        (N'adj_ay13_lakh'), (N'adj_ay22_lakh'), (N'adj_ay27_residual_lakh'), (N'adj_ay33_lakh'), (N'other_income_gl_adj_lakh')
    ) AS v (k)
);
GO

-- The value of one input in the set the given WF-4 run is bound to (NULL when the run has no set or the key is blank).
CREATE OR ALTER FUNCTION mis.fn_manual_value (@run_id nvarchar(40), @input_key nvarchar(120))
RETURNS decimal(19,6)
AS BEGIN
    RETURN (
        SELECT v.amount
        FROM calc.wf4_result r
        JOIN ctl.manual_input_value v ON v.set_id = r.manual_input_set_id
        WHERE r.run_id = @run_id AND v.input_key = @input_key
    );
END
GO

-- Accept one upload. @values is a JSON array of {"key": "...", "amount": number-or-null}. Everything is checked before anything is written;
-- a failed check writes nothing (the whole load is one transaction).
CREATE OR ALTER PROCEDURE mis.usp_manual_input_load
    @reporting_period char(7),
    @source_file      nvarchar(260),
    @source_sha256    char(64),
    @loaded_by        nvarchar(128),
    @identity_basis   nvarchar(80),
    @values           nvarchar(max),
    @origin           varchar(20) = 'UPLOAD'
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @reporting_period NOT LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]'
        THROW 50930, N'mis.usp_manual_input_load: @reporting_period must be YYYY-MM.', 1;
    IF @source_sha256 NOT LIKE REPLICATE('[0-9a-f]', 64)
        THROW 50931, N'mis.usp_manual_input_load: @source_sha256 must be 64 lower-case hex characters.', 1;
    IF @loaded_by IS NULL OR LEN(LTRIM(RTRIM(@loaded_by))) = 0 OR @identity_basis IS NULL
        THROW 50932, N'mis.usp_manual_input_load: @loaded_by and @identity_basis are required.', 1;
    IF ISJSON(@values) <> 1
        THROW 50933, N'mis.usp_manual_input_load: @values is not valid JSON.', 1;

    DECLARE @v TABLE (input_key nvarchar(120) NOT NULL, amount decimal(19,6) NULL);
    INSERT @v (input_key, amount)
    SELECT [key], amount FROM OPENJSON(@values) WITH ([key] nvarchar(120) '$.key', amount decimal(19,6) '$.amount');

    IF EXISTS (SELECT 1 FROM @v GROUP BY input_key HAVING COUNT(*) > 1)
        THROW 50934, N'mis.usp_manual_input_load: the same input appears more than once.', 1;

    -- unknown keys are refused (a typo must never be silently ignored). The optional-key allow-list is ref.manual_entry_key_prefix
    -- (V0033, seeded above) instead of a hardcoded LIKE chain.
    DECLARE @unknown nvarchar(max) = (
        SELECT STRING_AGG(v.input_key, N', ') FROM @v v
        WHERE v.input_key NOT IN (SELECT k FROM mis.fn_manual_required_keys())
          AND NOT EXISTS (SELECT 1 FROM ref.manual_entry_key_prefix p WHERE v.input_key LIKE p.prefix + N'%' ESCAPE N'\'));
    IF @unknown IS NOT NULL
    BEGIN
        DECLARE @m1 nvarchar(2048) = N'mis.usp_manual_input_load: unknown input key(s) - refused: ' + @unknown;
        THROW 50935, @m1, 1;
    END

    -- every required input must be present with a number
    DECLARE @missing nvarchar(max) = (
        SELECT STRING_AGG(q.k, N', ') FROM mis.fn_manual_required_keys() q
        WHERE NOT EXISTS (SELECT 1 FROM @v x WHERE x.input_key = q.k AND x.amount IS NOT NULL));
    IF @missing IS NOT NULL
    BEGIN
        DECLARE @m2 nvarchar(2048) = N'mis.usp_manual_input_load: required input(s) blank or missing - enter 0 where there is none: ' + @missing;
        THROW 50936, @m2, 1;
    END

    -- CURRENT MONTH ONLY (2026-11-20): an upload for period P may carry only P's own Sales Register re-allocation. The key names the month it
    -- reallocates (exports_realloc:<plant>:<YYYY-MM>); an earlier or later month in a P upload is refused, never silently accepted.
    DECLARE @bad_month nvarchar(max) = (
        SELECT STRING_AGG(input_key, N', ') FROM @v
        WHERE input_key LIKE N'exports_realloc:%' AND RIGHT(input_key, 7) <> @reporting_period);
    IF @bad_month IS NOT NULL
    BEGIN
        DECLARE @m3 nvarchar(2048) = N'mis.usp_manual_input_load: an upload carries only its own reporting month (' + @reporting_period
                                   + N'); these entries name another month - refused: ' + @bad_month;
        THROW 50937, @m3, 1;
    END

    -- The Sales Register history is NOT re-uploaded: each month's re-allocation was entered in that month and SQL keeps it. The new set
    -- therefore inherits every EARLIER month's re-allocation from the latest earlier set (the same set carry-forward copies from), so
    -- month-by-month history stays complete in every version of the period's set. Only entries for months BEFORE @reporting_period are
    -- inherited, and never one this upload supplies itself (it cannot - the check above refuses it).
    DECLARE @prev int = (SELECT TOP (1) set_id FROM ctl.manual_input_set WHERE reporting_period < @reporting_period ORDER BY reporting_period DESC, set_id DESC);
    DECLARE @hist TABLE (input_key nvarchar(120) NOT NULL, amount decimal(19,6) NULL);
    IF @prev IS NOT NULL
        INSERT @hist (input_key, amount)
        SELECT h.input_key, h.amount FROM ctl.manual_input_value h
        WHERE h.set_id = @prev AND h.input_key LIKE N'exports_realloc:%' AND RIGHT(h.input_key, 7) < @reporting_period
          AND NOT EXISTS (SELECT 1 FROM @v x WHERE x.input_key = h.input_key);

    -- a blank optional value is allowed (it means "not entered": the plant sheets show N/A)
    DECLARE @uploaded int = (SELECT COUNT(*) FROM @v), @inherited int = (SELECT COUNT(*) FROM @hist);
    BEGIN TRAN;
    INSERT ctl.manual_input_set (reporting_period, source_file, source_sha256, value_count, loaded_by, identity_basis, origin)
    VALUES (@reporting_period, @source_file, @source_sha256, @uploaded + @inherited, @loaded_by, @identity_basis, @origin);
    DECLARE @set_id int = SCOPE_IDENTITY();
    INSERT ctl.manual_input_value (set_id, input_key, amount)
    SELECT @set_id, input_key, amount FROM @v;
    INSERT ctl.manual_input_value (set_id, input_key, amount)
    SELECT @set_id, input_key, amount FROM @hist;
    COMMIT;

    SELECT set_id = @set_id, reporting_period = @reporting_period, value_count = @uploaded + @inherited,
           uploaded_count = @uploaded, history_count = @inherited;
END
GO

-- The latest accepted set for a period (what a run of that period uses), one row per input. Empty when the period has no set.
CREATE OR ALTER PROCEDURE mis.usp_manual_input_values
    @reporting_period char(7)
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @set_id int = (SELECT TOP (1) set_id FROM ctl.manual_input_set WHERE reporting_period = @reporting_period ORDER BY set_id DESC);
    SELECT s.set_id, s.reporting_period, v.input_key, v.amount, s.source_file, s.source_sha256, s.loaded_by, s.loaded_utc,
           s.origin, s.carried_from
    FROM ctl.manual_input_set s
    JOIN ctl.manual_input_value v ON v.set_id = s.set_id
    WHERE s.set_id = @set_id
    ORDER BY v.input_key;
END
GO

-- Make sure the period HAS an input set, without an upload (2026-11-20 design change, V0026 header).
-- Idempotent: an existing set is reused, so re-running a month never piles up sets or changes its figures.
CREATE OR ALTER PROCEDURE mis.usp_manual_input_ensure
    @reporting_period char(7),
    @loaded_by        nvarchar(128),
    @identity_basis   nvarchar(80)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @reporting_period NOT LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]'
        THROW 50940, N'mis.usp_manual_input_ensure: @reporting_period must be YYYY-MM.', 1;
    IF @loaded_by IS NULL OR LEN(LTRIM(RTRIM(@loaded_by))) = 0 OR @identity_basis IS NULL
        THROW 50941, N'mis.usp_manual_input_ensure: @loaded_by and @identity_basis are required.', 1;

    DECLARE @existing int = (SELECT TOP (1) set_id FROM ctl.manual_input_set WHERE reporting_period = @reporting_period ORDER BY set_id DESC);
    IF @existing IS NOT NULL
    BEGIN
        SELECT set_id = @existing, origin = (SELECT origin FROM ctl.manual_input_set WHERE set_id = @existing),
               carried_from = (SELECT carried_from FROM ctl.manual_input_set WHERE set_id = @existing), created = CAST(0 AS bit);
        RETURN;
    END

    DECLARE @src int, @src_period char(7);
    SELECT TOP (1) @src = set_id, @src_period = reporting_period
      FROM ctl.manual_input_set WHERE reporting_period < @reporting_period ORDER BY reporting_period DESC, set_id DESC;

    BEGIN TRAN;
    INSERT ctl.manual_input_set (reporting_period, source_file, source_sha256, value_count, loaded_by, identity_basis, origin, carried_from)
    VALUES (@reporting_period,
            CASE WHEN @src IS NULL THEN N'(no earlier month - enter the values in the Manual Entries tab)'
                 ELSE N'(carried forward from ' + @src_period + N')' END,
            REPLICATE('0', 64),
            CASE WHEN @src IS NULL THEN (SELECT COUNT(*) FROM mis.fn_manual_required_keys())
                 ELSE (SELECT COUNT(*) FROM ctl.manual_input_value WHERE set_id = @src) END,
            @loaded_by, @identity_basis,
            CASE WHEN @src IS NULL THEN 'EMPTY' ELSE 'CARRIED_FORWARD' END,
            @src_period);
    DECLARE @new int = SCOPE_IDENTITY();
    IF @src IS NULL
        INSERT ctl.manual_input_value (set_id, input_key, amount) SELECT @new, k, 0 FROM mis.fn_manual_required_keys();
    ELSE
        INSERT ctl.manual_input_value (set_id, input_key, amount) SELECT @new, input_key, amount FROM ctl.manual_input_value WHERE set_id = @src;
    COMMIT;

    SELECT set_id = @new, origin = CASE WHEN @src IS NULL THEN 'EMPTY' ELSE 'CARRIED_FORWARD' END,
           carried_from = @src_period, created = CAST(1 AS bit);
END
GO

-- Client feedback 2026-11-24, PL INR item 1 / PL USD items 12+15: the "manual_only" hardcode-driven PL INR lines
-- (no GL facts -- e.g. intercompany_sales_usd_lakh, meiji_sales_lakh) had a monthly Actual split ONLY for an
-- April run (kc==0, the YTD figure IS the April figure -- an identity); from May onward every earlier month's
-- cell AND the current month's own cell were left blank, because no history existed for these hardcode keys the
-- way mis.usp_wf6_get_gl_history already supplies for GL-fact-driven lines. Root cause confirmed against the
-- real client May workbook: its own D8/D9 (April) and F8/F9 (May) both carry real split figures, proving the
-- split IS computable -- each earlier month's own ctl.manual_input_set already recorded that month's own
-- "Cumulative YTD" figure for the key, which is exactly the value that belongs in that earlier month's column
-- (same identity the kc==0 branch already uses, generalized). Same fy_start_period/through_period convention as
-- mis.usp_wf6_get_gl_history/_get_pl_inr_history (R__23); one row per (period, input_key) using each period's
-- OWN latest accepted set (never a different period's set, same rule as mis.usp_manual_input_values).
CREATE OR ALTER PROCEDURE mis.usp_wf6_get_manual_input_history
    @fy_start_period nvarchar(7),
    @through_period  nvarchar(7)
AS
BEGIN
    SET NOCOUNT ON;

    IF @fy_start_period IS NULL OR @through_period IS NULL OR @fy_start_period > @through_period
        THROW 50950, N'mis.usp_wf6_get_manual_input_history: @fy_start_period and @through_period must both be given, with @fy_start_period <= @through_period.', 1;

    ;WITH ranked_sets AS (
        SELECT s.set_id, s.reporting_period,
               ROW_NUMBER() OVER (PARTITION BY s.reporting_period ORDER BY s.set_id DESC) AS rn
          FROM ctl.manual_input_set s
         WHERE s.reporting_period BETWEEN @fy_start_period AND @through_period
    )
    SELECT rs.reporting_period, v.input_key, v.amount
      FROM ranked_sets rs
      JOIN ctl.manual_input_value v ON v.set_id = rs.set_id
     WHERE rs.rn = 1
     ORDER BY rs.reporting_period, v.input_key;
END
GO
