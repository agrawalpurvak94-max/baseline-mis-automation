-- R__28: record / read the uploaded Budget sheet's formatting (table ctl.budget_sheet_format, V0031).
-- Append-only. Idempotent for the same file: re-recording the identical upload (same period + SHA-256 + sheet) does not add a row.

CREATE OR ALTER PROCEDURE mis.usp_budget_format_record
    @reporting_period char(7),
    @source_file      nvarchar(260),
    @source_sha256    char(64),
    @sheet_name       nvarchar(128),
    @format_json      nvarchar(max),
    @loaded_by        nvarchar(128)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @reporting_period NOT LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]'
        THROW 50970, N'mis.usp_budget_format_record: @reporting_period must be YYYY-MM.', 1;
    IF @source_sha256 IS NULL OR LEN(@source_sha256) <> 64
        THROW 50971, N'mis.usp_budget_format_record: @source_sha256 must be a 64-character SHA-256.', 1;
    IF @format_json IS NULL OR ISJSON(@format_json) <> 1
        THROW 50972, N'mis.usp_budget_format_record: @format_json must be valid JSON.', 1;

    DECLARE @id int = (SELECT TOP (1) format_id FROM ctl.budget_sheet_format
                        WHERE reporting_period = @reporting_period AND source_sha256 = @source_sha256 AND sheet_name = @sheet_name
                          AND format_json = @format_json
                        ORDER BY format_id DESC);
    DECLARE @newest int = (SELECT TOP (1) format_id FROM ctl.budget_sheet_format WHERE reporting_period = @reporting_period ORDER BY format_id DESC);
    IF @id IS NOT NULL AND @id = @newest
    BEGIN
        SELECT format_id = @id, created = CAST(0 AS bit);
        RETURN;
    END
    INSERT ctl.budget_sheet_format (reporting_period, source_file, source_sha256, sheet_name, format_json, loaded_by)
    VALUES (@reporting_period, @source_file, @source_sha256, @sheet_name, @format_json, @loaded_by);
    SELECT format_id = CAST(SCOPE_IDENTITY() AS int), created = CAST(1 AS bit);
END
GO

CREATE OR ALTER PROCEDURE mis.usp_budget_format_latest
    @reporting_period char(7)
AS
BEGIN
    SET NOCOUNT ON;
    SELECT TOP (1) format_id, reporting_period, source_file, source_sha256, sheet_name, format_json, loaded_by, loaded_utc
      FROM ctl.budget_sheet_format WHERE reporting_period = @reporting_period ORDER BY format_id DESC;
END
GO
