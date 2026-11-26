-- R__29 (2026-11-26): Finance-controlled management of ref.gl_classification_override (V0029 + V0034). Error numbers 50970-50979
-- are reserved for this file. ADD never overwrites an active row (retire it first); RETIRE is the one sanctioned UPDATE on this
-- table (is_active 1 -> 0), and every lifecycle event is additionally captured, unalterably, in ctl.gl_classification_override_audit.

CREATE OR ALTER PROCEDURE mis.usp_gl_override_add
    @gl            int,
    @company_code  varchar(10)   = '1000',
    @gl_class      varchar(2),
    @main_grouping nvarchar(60),
    @grouping_name nvarchar(60)  = NULL,
    @schedule_name nvarchar(60)  = NULL,
    @mapping_name  nvarchar(60)  = NULL,
    @responsible   nvarchar(60)  = NULL,
    @status        varchar(20)   = 'PROVISIONAL',
    @actor         nvarchar(128),
    @reason        nvarchar(400)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @gl IS NULL OR @gl <= 0
        THROW 50970, N'mis.usp_gl_override_add: @gl must be a positive GL number.', 1;
    IF @company_code IS NULL OR LEN(LTRIM(RTRIM(@company_code))) = 0
        THROW 50970, N'mis.usp_gl_override_add: @company_code is required.', 1;
    IF @gl_class IS NULL OR @gl_class NOT IN ('PL', 'BS')
        THROW 50971, N'mis.usp_gl_override_add: @gl_class must be PL or BS.', 1;
    IF @main_grouping IS NULL OR LEN(LTRIM(RTRIM(@main_grouping))) = 0
        THROW 50971, N'mis.usp_gl_override_add: Main grouping is required.', 1;
    IF @gl_class = 'PL' AND (@grouping_name IS NULL OR LEN(LTRIM(RTRIM(@grouping_name))) = 0)
        THROW 50971, N'mis.usp_gl_override_add: Grouping is required for a PL classification.', 1;
    IF @gl_class = 'BS' AND (@mapping_name IS NULL OR LEN(LTRIM(RTRIM(@mapping_name))) = 0)
        THROW 50971, N'mis.usp_gl_override_add: Mapping name is required for a BS classification.', 1;
    IF @status IS NULL OR @status NOT IN ('PROVISIONAL', 'CONFIRMED')
        THROW 50971, N'mis.usp_gl_override_add: @status must be PROVISIONAL or CONFIRMED.', 1;
    IF @actor IS NULL OR LEN(LTRIM(RTRIM(@actor))) = 0
        THROW 50972, N'mis.usp_gl_override_add: @actor is required.', 1;
    IF @reason IS NULL OR LEN(LTRIM(RTRIM(@reason))) < 5
        THROW 50972, N'mis.usp_gl_override_add: a reason (at least 5 characters) is required.', 1;
    IF EXISTS (SELECT 1 FROM ref.gl_classification_override WHERE gl = @gl AND company_code = @company_code AND is_active = 1)
        THROW 50973, N'mis.usp_gl_override_add: an active classification already exists for this GL and company code - retire it first, then add the correction.', 1;

    -- BS columns are NULL on a PL row and vice versa, matching ref.pl_bs_mapping's own side convention
    DECLARE @grouping nvarchar(60) = CASE WHEN @gl_class = 'PL' THEN @grouping_name ELSE NULL END;
    DECLARE @schedule nvarchar(60) = CASE WHEN @gl_class = 'BS' THEN @schedule_name ELSE NULL END;
    DECLARE @mapping  nvarchar(60) = CASE WHEN @gl_class = 'BS' THEN @mapping_name  ELSE NULL END;
    DECLARE @resp     nvarchar(60) = CASE WHEN @gl_class = 'BS' THEN @responsible   ELSE NULL END;

    BEGIN TRAN;
    INSERT ref.gl_classification_override (gl, company_code, gl_class, main_grouping, grouping_name, schedule_name,
                                            mapping_name, responsible, status, added_by, reason)
    VALUES (@gl, @company_code, @gl_class, LTRIM(RTRIM(@main_grouping)), @grouping, @schedule, @mapping, @resp,
            @status, LTRIM(RTRIM(@actor)), LTRIM(RTRIM(@reason)));
    DECLARE @oid int = SCOPE_IDENTITY();
    INSERT ctl.gl_classification_override_audit (override_id, gl, company_code, action, gl_class, main_grouping, grouping_name,
                                                  schedule_name, mapping_name, responsible, status, actor, reason)
    VALUES (@oid, @gl, @company_code, 'ADDED', @gl_class, LTRIM(RTRIM(@main_grouping)), @grouping, @schedule, @mapping, @resp,
            @status, LTRIM(RTRIM(@actor)), LTRIM(RTRIM(@reason)));
    COMMIT;

    SELECT override_id = @oid, gl = @gl, company_code = @company_code;
END
GO

CREATE OR ALTER PROCEDURE mis.usp_gl_override_retire
    @override_id int,
    @actor       nvarchar(128),
    @reason      nvarchar(400)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @actor IS NULL OR LEN(LTRIM(RTRIM(@actor))) = 0
        THROW 50972, N'mis.usp_gl_override_retire: @actor is required.', 1;
    IF @reason IS NULL OR LEN(LTRIM(RTRIM(@reason))) < 5
        THROW 50972, N'mis.usp_gl_override_retire: a reason (at least 5 characters) is required.', 1;

    DECLARE @gl int, @cocd varchar(10), @class varchar(2), @main nvarchar(60), @grp nvarchar(60),
            @sched nvarchar(60), @map nvarchar(60), @resp nvarchar(60), @status varchar(20);
    SELECT @gl = gl, @cocd = company_code, @class = gl_class, @main = main_grouping, @grp = grouping_name,
           @sched = schedule_name, @map = mapping_name, @resp = responsible, @status = status
    FROM ref.gl_classification_override WHERE override_id = @override_id AND is_active = 1;
    IF @gl IS NULL
        THROW 50974, N'mis.usp_gl_override_retire: no active override with this id was found.', 1;

    BEGIN TRAN;
    UPDATE ref.gl_classification_override SET is_active = 0 WHERE override_id = @override_id;
    INSERT ctl.gl_classification_override_audit (override_id, gl, company_code, action, gl_class, main_grouping, grouping_name,
                                                  schedule_name, mapping_name, responsible, status, actor, reason)
    VALUES (@override_id, @gl, @cocd, 'RETIRED', @class, @main, @grp, @sched, @map, @resp, @status,
            LTRIM(RTRIM(@actor)), LTRIM(RTRIM(@reason)));
    COMMIT;

    SELECT override_id = @override_id, gl = @gl, company_code = @cocd;
END
GO

-- Correct an active override in one step (e.g. a typo'd Main grouping, or Finance chose the wrong GL/PL side by mistake).
-- Modelled as retire-then-add in ONE transaction, never a bare UPDATE of the classification columns: the audit table still
-- gets a RETIRED row (what it was) immediately followed by an ADDED row (what it became) under a NEW override_id, so the
-- full "what did this GL used to say, and when did it change" trail is never lost to an in-place edit. @gl/@company_code
-- are NOT editable here - editing which GL a row is about is a delete-and-add, not a correction of one.
CREATE OR ALTER PROCEDURE mis.usp_gl_override_edit
    @override_id   int,
    @gl_class      varchar(2),
    @main_grouping nvarchar(60),
    @grouping_name nvarchar(60)  = NULL,
    @schedule_name nvarchar(60)  = NULL,
    @mapping_name  nvarchar(60)  = NULL,
    @responsible   nvarchar(60)  = NULL,
    @status        varchar(20)   = 'PROVISIONAL',
    @actor         nvarchar(128),
    @reason        nvarchar(400)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @gl_class IS NULL OR @gl_class NOT IN ('PL', 'BS')
        THROW 50971, N'mis.usp_gl_override_edit: @gl_class must be PL or BS.', 1;
    IF @main_grouping IS NULL OR LEN(LTRIM(RTRIM(@main_grouping))) = 0
        THROW 50971, N'mis.usp_gl_override_edit: Main grouping is required.', 1;
    IF @gl_class = 'PL' AND (@grouping_name IS NULL OR LEN(LTRIM(RTRIM(@grouping_name))) = 0)
        THROW 50971, N'mis.usp_gl_override_edit: Grouping is required for a PL classification.', 1;
    IF @gl_class = 'BS' AND (@mapping_name IS NULL OR LEN(LTRIM(RTRIM(@mapping_name))) = 0)
        THROW 50971, N'mis.usp_gl_override_edit: Mapping name is required for a BS classification.', 1;
    IF @status IS NULL OR @status NOT IN ('PROVISIONAL', 'CONFIRMED')
        THROW 50971, N'mis.usp_gl_override_edit: @status must be PROVISIONAL or CONFIRMED.', 1;
    IF @actor IS NULL OR LEN(LTRIM(RTRIM(@actor))) = 0
        THROW 50972, N'mis.usp_gl_override_edit: @actor is required.', 1;
    IF @reason IS NULL OR LEN(LTRIM(RTRIM(@reason))) < 5
        THROW 50972, N'mis.usp_gl_override_edit: a reason (at least 5 characters) is required.', 1;

    DECLARE @gl int, @cocd varchar(10), @old_class varchar(2), @old_main nvarchar(60), @old_grp nvarchar(60),
            @old_sched nvarchar(60), @old_map nvarchar(60), @old_resp nvarchar(60), @old_status varchar(20);
    SELECT @gl = gl, @cocd = company_code, @old_class = gl_class, @old_main = main_grouping, @old_grp = grouping_name,
           @old_sched = schedule_name, @old_map = mapping_name, @old_resp = responsible, @old_status = status
    FROM ref.gl_classification_override WHERE override_id = @override_id AND is_active = 1;
    IF @gl IS NULL
        THROW 50975, N'mis.usp_gl_override_edit: no active override with this id was found.', 1;

    DECLARE @grouping nvarchar(60) = CASE WHEN @gl_class = 'PL' THEN @grouping_name ELSE NULL END;
    DECLARE @schedule nvarchar(60) = CASE WHEN @gl_class = 'BS' THEN @schedule_name ELSE NULL END;
    DECLARE @mapping  nvarchar(60) = CASE WHEN @gl_class = 'BS' THEN @mapping_name  ELSE NULL END;
    DECLARE @resp     nvarchar(60) = CASE WHEN @gl_class = 'BS' THEN @responsible   ELSE NULL END;
    DECLARE @editnote nvarchar(400) = N'Edited: ' + LTRIM(RTRIM(@reason));

    BEGIN TRAN;
    UPDATE ref.gl_classification_override SET is_active = 0 WHERE override_id = @override_id;
    INSERT ctl.gl_classification_override_audit (override_id, gl, company_code, action, gl_class, main_grouping, grouping_name,
                                                  schedule_name, mapping_name, responsible, status, actor, reason)
    VALUES (@override_id, @gl, @cocd, 'RETIRED', @old_class, @old_main, @old_grp, @old_sched, @old_map, @old_resp, @old_status,
            LTRIM(RTRIM(@actor)), LEFT(@editnote, 400));

    INSERT ref.gl_classification_override (gl, company_code, gl_class, main_grouping, grouping_name, schedule_name,
                                            mapping_name, responsible, status, added_by, reason)
    VALUES (@gl, @cocd, @gl_class, LTRIM(RTRIM(@main_grouping)), @grouping, @schedule, @mapping, @resp,
            @status, LTRIM(RTRIM(@actor)), LTRIM(RTRIM(@reason)));
    DECLARE @new_id int = SCOPE_IDENTITY();
    INSERT ctl.gl_classification_override_audit (override_id, gl, company_code, action, gl_class, main_grouping, grouping_name,
                                                  schedule_name, mapping_name, responsible, status, actor, reason)
    VALUES (@new_id, @gl, @cocd, 'ADDED', @gl_class, LTRIM(RTRIM(@main_grouping)), @grouping, @schedule, @mapping, @resp,
            @status, LTRIM(RTRIM(@actor)), LTRIM(RTRIM(@reason)));
    COMMIT;

    SELECT override_id = @new_id, gl = @gl, company_code = @cocd, replaced_override_id = @override_id;
END
GO

-- Read-only: what the system already knows about one GL, across every classification source, so Finance can see
-- whether an override is even needed before adding one.
CREATE OR ALTER PROCEDURE mis.usp_gl_override_lookup
    @gl           int,
    @company_code varchar(10) = '1000'
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @v_ref int = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'pl_bs_mapping_reference_workbook' AND version_no = 1);
    DECLARE @v_bspl int = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'pl_bs_mapping_bs_pl_workbook' AND version_no = 1);
    DECLARE @v_coa int = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'coa' AND version_no = 1);

    SELECT source = 'OVERRIDE (active)', side = gl_class, main_grouping, grouping_name = ISNULL(grouping_name, mapping_name),
           extra = NULL
    FROM ref.gl_classification_override WHERE gl = @gl AND company_code = @company_code AND is_active = 1
    UNION ALL
    SELECT 'BS_PL_WORKBOOK', side, main_grouping, ISNULL(grouping_name, mapping_name), ISNULL(schedule_name, responsible)
    FROM ref.pl_bs_mapping WHERE version_id = @v_bspl AND cocd = @company_code AND gl = @gl
    UNION ALL
    SELECT 'REFERENCE_WORKBOOK_PL_TAB', side, main_grouping, ISNULL(grouping_name, mapping_name), ISNULL(schedule_name, responsible)
    FROM ref.pl_bs_mapping WHERE version_id = @v_ref AND cocd = @company_code AND gl = @gl
    UNION ALL
    SELECT 'COA', 'PL', main_grouping, grouping_name, NULL
    FROM ref.coa WHERE version_id = @v_coa AND cocd = @company_code AND gl = @gl;
END
GO

CREATE OR ALTER PROCEDURE mis.usp_gl_override_history
    @gl int = NULL
AS
BEGIN
    SET NOCOUNT ON;
    SELECT audit_id, override_id, gl, company_code, action, gl_class, main_grouping, grouping_name, schedule_name,
           mapping_name, responsible, status, actor, reason, action_utc
    FROM ctl.gl_classification_override_audit
    WHERE @gl IS NULL OR gl = @gl
    ORDER BY audit_id DESC;
END
GO

CREATE OR ALTER PROCEDURE mis.usp_gl_override_list_active
AS
BEGIN
    SET NOCOUNT ON;
    SELECT override_id, gl, company_code, gl_class, main_grouping, grouping_name, schedule_name, mapping_name,
           responsible, status, added_by, reason, added_utc
    FROM ref.gl_classification_override
    WHERE is_active = 1
    ORDER BY added_utc DESC;
END
GO
