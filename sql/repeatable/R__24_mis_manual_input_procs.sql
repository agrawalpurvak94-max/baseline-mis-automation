-- R__24 (2026-11-20): Manual inputs from the workbook's Manual Entries tab. Tables: V0025 (ctl.manual_input_set / _value, immutable).
-- Error numbers 50930-50959 are reserved for this file. Nothing here updates or deletes a stored set.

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

    -- unknown keys are refused (a typo must never be silently ignored)
    DECLARE @unknown nvarchar(max) = (
        SELECT STRING_AGG(input_key, N', ') FROM @v
        WHERE input_key NOT IN (SELECT k FROM mis.fn_manual_required_keys())
          AND input_key NOT LIKE N'cogs_rmpm:%' AND input_key NOT LIKE N'cogs_other:%'
          AND input_key NOT LIKE N'japan:%' AND input_key NOT LIKE N'exports_realloc:%');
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

    -- a blank optional value is allowed (it means "not entered": the plant sheets show N/A)
    BEGIN TRAN;
    INSERT ctl.manual_input_set (reporting_period, source_file, source_sha256, value_count, loaded_by, identity_basis, origin)
    VALUES (@reporting_period, @source_file, @source_sha256, (SELECT COUNT(*) FROM @v), @loaded_by, @identity_basis, @origin);
    DECLARE @set_id int = SCOPE_IDENTITY();
    INSERT ctl.manual_input_value (set_id, input_key, amount)
    SELECT @set_id, input_key, amount FROM @v;
    COMMIT;

    SELECT set_id = @set_id, reporting_period = @reporting_period, value_count = (SELECT COUNT(*) FROM @v);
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
