-- R__24: Manual Entries persistence procedures (pilot, 2026-11-19).  Tables: ctl.manual_entry (V0024).  Every procedure here only
-- ever INSERTs into ctl.manual_entry (append-only audit history) or reads it; none updates or deletes a row.
-- Error numbers 50920-50939 are reserved for this file.

CREATE OR ALTER PROCEDURE mis.usp_manual_entry_save
    @reporting_period   char(7),
    @input_key          nvarchar(120),
    @amount             decimal(38,10) = NULL,          -- NULL = blank / cleared
    @unit               nvarchar(30)   = NULL,
    @source_note        nvarchar(400)  = NULL,
    @entered_by         nvarchar(128),
    @identity_basis     nvarchar(80),
    @change_reason      nvarchar(400)  = NULL,
    @supersede_approved bit            = 0
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @reporting_period NOT LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]'
        THROW 50920, N'mis.usp_manual_entry_save: @reporting_period must be YYYY-MM.', 1;
    IF @input_key IS NULL OR LEN(LTRIM(RTRIM(@input_key))) = 0
        THROW 50921, N'mis.usp_manual_entry_save: @input_key is required.', 1;
    IF @entered_by IS NULL OR LEN(LTRIM(RTRIM(@entered_by))) = 0 OR @identity_basis IS NULL
        THROW 50922, N'mis.usp_manual_entry_save: @entered_by and @identity_basis are required (record the application identity; do not invent one).', 1;

    BEGIN TRAN;
    DECLARE @cur_ver int, @cur_amt decimal(38,10), @cur_unit nvarchar(30), @cur_status varchar(10);
    SELECT TOP (1) @cur_ver = version_no, @cur_amt = amount, @cur_unit = unit, @cur_status = entry_status
      FROM ctl.manual_entry WITH (UPDLOCK, HOLDLOCK)
     WHERE reporting_period = @reporting_period AND input_key = @input_key
     ORDER BY version_no DESC;

    -- no-op: same value already current (idempotent re-save; no audit noise, no status change)
    IF @cur_ver IS NOT NULL AND ((@amount = @cur_amt) OR (@amount IS NULL AND @cur_amt IS NULL)) AND ISNULL(@unit, N'') = ISNULL(@cur_unit, N'')
    BEGIN
        COMMIT;
        SELECT status = 'UNCHANGED', reporting_period = @reporting_period, input_key = @input_key, version_no = @cur_ver, entry_status = @cur_status;
        RETURN;
    END

    IF @cur_status = 'APPROVED'
    BEGIN
        IF ISNULL(@supersede_approved, 0) = 0
            THROW 50923, N'mis.usp_manual_entry_save: this value is APPROVED and is not silently overwritten. Pass @supersede_approved = 1 with a @change_reason to supersede it (it becomes DRAFT until re-approved).', 1;
        IF @change_reason IS NULL OR LEN(LTRIM(RTRIM(@change_reason))) = 0
            THROW 50924, N'mis.usp_manual_entry_save: superseding an APPROVED value requires a @change_reason.', 1;
    END

    INSERT ctl.manual_entry (reporting_period, input_key, version_no, amount, unit, entry_status, action, source_note, change_reason,
                             entered_by, identity_basis)
    VALUES (@reporting_period, @input_key, ISNULL(@cur_ver, 0) + 1, @amount, @unit, 'DRAFT',
            CASE WHEN @cur_status = 'APPROVED' THEN 'SUPERSEDE' WHEN @amount IS NULL THEN 'CLEARED' ELSE 'ENTERED' END,
            @source_note, @change_reason, @entered_by, @identity_basis);
    COMMIT;
    SELECT status = CASE WHEN @cur_status = 'APPROVED' THEN 'SUPERSEDED' ELSE 'SAVED' END, reporting_period = @reporting_period,
           input_key = @input_key, version_no = ISNULL(@cur_ver, 0) + 1, entry_status = 'DRAFT';
END
GO

CREATE OR ALTER PROCEDURE mis.usp_manual_entry_approve
    @reporting_period char(7),
    @approved_by      nvarchar(128),
    @identity_basis   nvarchar(80),
    @input_key        nvarchar(120) = NULL                 -- NULL = every current DRAFT value of the period that holds an amount
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @reporting_period NOT LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]'
        THROW 50925, N'mis.usp_manual_entry_approve: @reporting_period must be YYYY-MM.', 1;
    IF @approved_by IS NULL OR LEN(LTRIM(RTRIM(@approved_by))) = 0 OR @identity_basis IS NULL
        THROW 50926, N'mis.usp_manual_entry_approve: @approved_by and @identity_basis are required.', 1;
    BEGIN TRAN;
    INSERT ctl.manual_entry (reporting_period, input_key, version_no, amount, unit, entry_status, action, source_note, entered_by, identity_basis)
    SELECT c.reporting_period, c.input_key, c.version_no + 1, c.amount, c.unit, 'APPROVED', 'APPROVED', c.source_note, @approved_by, @identity_basis
      FROM ctl.manual_entry c WITH (UPDLOCK, HOLDLOCK)
     WHERE c.reporting_period = @reporting_period
       AND (@input_key IS NULL OR c.input_key = @input_key)
       AND c.entry_status = 'DRAFT' AND c.amount IS NOT NULL
       AND c.version_no = (SELECT MAX(x.version_no) FROM ctl.manual_entry x WHERE x.reporting_period = c.reporting_period AND x.input_key = c.input_key);
    DECLARE @n int = @@ROWCOUNT;
    COMMIT;
    SELECT approved_count = @n, reporting_period = @reporting_period;
END
GO

CREATE OR ALTER PROCEDURE mis.usp_manual_entry_get
    @fy_start_period char(7),
    @through_period  char(7)
AS
BEGIN
    SET NOCOUNT ON;
    IF @fy_start_period IS NULL OR @through_period IS NULL OR @fy_start_period > @through_period
        THROW 50927, N'mis.usp_manual_entry_get: @fy_start_period and @through_period must both be given, with @fy_start_period <= @through_period.', 1;
    -- the CURRENT version (highest version_no) of every entry in the period range; first/last timestamps span the whole history
    SELECT c.reporting_period, c.input_key, c.amount, c.unit, c.entry_status, c.version_no, c.source_note, c.carried_from_period,
           c.entered_by, c.identity_basis,
           first_entered_utc = (SELECT MIN(h.created_utc) FROM ctl.manual_entry h WHERE h.reporting_period = c.reporting_period AND h.input_key = c.input_key),
           last_updated_utc  = c.created_utc
      FROM ctl.manual_entry c
     WHERE c.reporting_period BETWEEN @fy_start_period AND @through_period
       AND c.version_no = (SELECT MAX(x.version_no) FROM ctl.manual_entry x WHERE x.reporting_period = c.reporting_period AND x.input_key = c.input_key)
     ORDER BY c.reporting_period, c.input_key;
END
GO

CREATE OR ALTER PROCEDURE mis.usp_manual_entry_history
    @reporting_period char(7),
    @input_key        nvarchar(120) = NULL
AS
BEGIN
    SET NOCOUNT ON;
    SELECT reporting_period, input_key, version_no, amount, unit, entry_status, action, source_note, change_reason,
           carried_from_period, carried_from_version, entered_by, identity_basis, created_utc
      FROM ctl.manual_entry
     WHERE reporting_period = @reporting_period AND (@input_key IS NULL OR input_key = @input_key)
     ORDER BY input_key, version_no;
END
GO

-- Explicit, recorded carry-forward: Finance names the source period and the exact keys; nothing is copied automatically.
CREATE OR ALTER PROCEDURE mis.usp_manual_entry_carry_forward
    @from_period    char(7),
    @to_period      char(7),
    @input_keys     nvarchar(max),                    -- JSON array of input_key strings the user CONFIRMED
    @entered_by     nvarchar(128),
    @identity_basis nvarchar(80)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @from_period = @to_period OR @from_period NOT LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]' OR @to_period NOT LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]'
        THROW 50928, N'mis.usp_manual_entry_carry_forward: two different YYYY-MM periods are required.', 1;
    IF @entered_by IS NULL OR LEN(LTRIM(RTRIM(@entered_by))) = 0 OR @identity_basis IS NULL
        THROW 50929, N'mis.usp_manual_entry_carry_forward: @entered_by and @identity_basis are required.', 1;
    DECLARE @keys TABLE (input_key nvarchar(120) PRIMARY KEY);
    INSERT @keys SELECT DISTINCT CONVERT(nvarchar(120), [value]) FROM OPENJSON(@input_keys);
    DECLARE @out TABLE (input_key nvarchar(120), outcome varchar(30), version_no int);
    BEGIN TRAN;
    -- source = the CURRENT value in @from_period (must hold an amount); target = nothing yet, or a DRAFT (an APPROVED target is never touched)
    INSERT ctl.manual_entry (reporting_period, input_key, version_no, amount, unit, entry_status, action, source_note,
                             carried_from_period, carried_from_version, entered_by, identity_basis)
    OUTPUT inserted.input_key, 'CARRIED', inserted.version_no INTO @out
    SELECT @to_period, s.input_key,
           ISNULL((SELECT MAX(t.version_no) FROM ctl.manual_entry t WITH (UPDLOCK, HOLDLOCK) WHERE t.reporting_period = @to_period AND t.input_key = s.input_key), 0) + 1,
           s.amount, s.unit, 'DRAFT', 'CARRIED_FORWARD',
           N'Carried forward from ' + @from_period + N' (v' + CONVERT(nvarchar(10), s.version_no) + N') - review before approving',
           @from_period, s.version_no, @entered_by, @identity_basis
      FROM ctl.manual_entry s
      JOIN @keys k ON k.input_key = s.input_key
     WHERE s.reporting_period = @from_period AND s.amount IS NOT NULL
       AND s.version_no = (SELECT MAX(x.version_no) FROM ctl.manual_entry x WHERE x.reporting_period = s.reporting_period AND x.input_key = s.input_key)
       AND NOT EXISTS (SELECT 1 FROM ctl.manual_entry t WHERE t.reporting_period = @to_period AND t.input_key = s.input_key AND t.entry_status = 'APPROVED'
                          AND t.version_no = (SELECT MAX(y.version_no) FROM ctl.manual_entry y WHERE y.reporting_period = t.reporting_period AND y.input_key = t.input_key));
    INSERT @out (input_key, outcome, version_no)
    SELECT k.input_key,
           CASE WHEN EXISTS (SELECT 1 FROM ctl.manual_entry t WHERE t.reporting_period = @to_period AND t.input_key = k.input_key AND t.entry_status = 'APPROVED'
                                AND t.version_no = (SELECT MAX(y.version_no) FROM ctl.manual_entry y WHERE y.reporting_period = t.reporting_period AND y.input_key = t.input_key))
                THEN 'SKIPPED_TARGET_APPROVED' ELSE 'SKIPPED_NO_SOURCE_VALUE' END, NULL
      FROM @keys k WHERE k.input_key NOT IN (SELECT input_key FROM @out);
    COMMIT;
    SELECT input_key, outcome, version_no FROM @out ORDER BY input_key;
END
GO
