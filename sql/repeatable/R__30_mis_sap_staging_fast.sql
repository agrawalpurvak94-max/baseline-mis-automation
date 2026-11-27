-- =====================================================================================================================================
-- R__30: a faster staging path for the SAP exports -- SAME staged rows, SAME refusals, SAME result set.
--
-- NOT APPLIED to the pilot database. Reviewed and benchmarked 2026-11-26; applying it, and pointing
-- mis.usp_stage_input_file at it, is an owner decision (it is on WF-0.1's live path).
--
-- WHY. mis.usp_stage_rows_batch (R__06) shreds each 1,000-row batch like this:
--
--     SELECT j.[row], (SELECT COUNT(*) FROM OPENJSON(j.cells)),
--            c01 = JSON_VALUE(j.cells, '$[0]'), ... c50 = JSON_VALUE(j.cells, '$[49]')
--     FROM OPENJSON(@rows_json) WITH ([row] int '$.row', cells nvarchar(max) '$.cells' AS JSON) j;
--
-- CAREFUL, and measured: the fix puts the 50 cell paths in the SAME `WITH` clause that reads the row, as
-- '$.cells[0]' .. '$.cells[49]'. `CROSS APPLY OPENJSON(j.cells) WITH (c01 '$[0]', ...)` looks equivalent and is
-- NOT: OPENJSON over an ARRAY with a WITH clause returns one row PER ELEMENT, so it multiplies every staged row
-- by its own cell count. The first version of this file did exactly that, and tools/verify/sap_staging_bench.py
-- caught it on the first run -- 220,491 rows became 3,421,979. That is why that tool compares A against B cell
-- for cell and not just on the clock.
--
-- Every one of those 51 functions parses that row's `cells` array again from the beginning: 52 full JSON parses
-- per row, 11.5 million of them for the real September FBL3N (220,491 rows). Microsoft's own guidance on this is
-- explicit -- "the SQL Server parses the same JSON text twice when you combine OPENJSON with JSON_VALUE ... using
-- the WITH clause may improve performance" (Use WITH clause in OPENJSON to improve parsing performance, SQL
-- Server Storage Engine blog). OPENJSON ... WITH gets all 50 values out of ONE parse.
--
-- Two further costs come off with it:
--   * the idempotency guard in R__06 is a hand-written 50-column OR chain, three per column, to make NULL compare
--     equal to NULL. EXCEPT already treats NULLs as equal, is set-based, and says the same thing in four lines.
--   * mis.usp_stage_input_file (R__08) drives the batches through a T-SQL CURSOR, one EXEC per batch -- 221 round
--     trips through a procedure that each time creates a 50-column temp table and counts the whole staging table
--     (`@before`). The _fast version below shreds every batch in ONE statement and counts once.
--
-- WHAT IS NOT CHANGED. Not one business rule, threshold, classification or recorded value. The staged rows are
-- the same rows, the five THROWs keep their numbers (50070..50074, 50101..50106) and their messages, and the
-- result sets have the same columns in the same order, so the n8n nodes that read them need no edit. The
-- statement-level equivalence of the old and new shredding is asserted on the real September FBL3N by
-- tools/verify/sap_staging_bench.py, which stages all 220,491 rows both ways inside a transaction it rolls back
-- and compares every cell of the result with CHECKSUM_AGG.
-- =====================================================================================================================================

-- -------------------------------------------------------------------------------------------------------------------------------------
-- One batch, one parse per row. Drop-in replacement for mis.usp_stage_rows_batch.
-- -------------------------------------------------------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_stage_rows_batch_fast
    @run_id nvarchar(40), @source_code varchar(8), @batch_no int, @rows_json nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    IF @source_code NOT IN ('FBL3N','KE5Z','RAW_TB') THROW 50002, N'source_code must be FBL3N, KE5Z or RAW_TB', 1;
    IF ISJSON(@rows_json) = 0 THROW 50071, N'rows_json is not valid JSON', 1;

    CREATE TABLE #n (source_row int NULL, n_cells int, max_len int, c01 nvarchar(500), c02 nvarchar(500), c03 nvarchar(500), c04 nvarchar(500), c05 nvarchar(500), c06 nvarchar(500), c07 nvarchar(500), c08 nvarchar(500), c09 nvarchar(500), c10 nvarchar(500), c11 nvarchar(500), c12 nvarchar(500), c13 nvarchar(500), c14 nvarchar(500), c15 nvarchar(500), c16 nvarchar(500), c17 nvarchar(500), c18 nvarchar(500), c19 nvarchar(500), c20 nvarchar(500), c21 nvarchar(500), c22 nvarchar(500), c23 nvarchar(500), c24 nvarchar(500), c25 nvarchar(500), c26 nvarchar(500), c27 nvarchar(500), c28 nvarchar(500), c29 nvarchar(500), c30 nvarchar(500), c31 nvarchar(500), c32 nvarchar(500), c33 nvarchar(500), c34 nvarchar(500), c35 nvarchar(500), c36 nvarchar(500), c37 nvarchar(500), c38 nvarchar(500), c39 nvarchar(500), c40 nvarchar(500), c41 nvarchar(500), c42 nvarchar(500), c43 nvarchar(500), c44 nvarchar(500), c45 nvarchar(500), c46 nvarchar(500), c47 nvarchar(500), c48 nvarchar(500), c49 nvarchar(500), c50 nvarchar(500));

    -- ONE OPENJSON parse of the batch yields the row number AND all 50 cell values, because the nested array
    -- positions are resolved in that same WITH clause ('$.cells[0]' .. '$.cells[49]'). The only other parse is the
    -- unkeyed OPENJSON that counts the array's elements -- which is what the >50-cell refusal below is defined on,
    -- so it is kept exactly as R__06 has it rather than inferred from the 50 extracted values. 52 parses per row
    -- become 2.
    INSERT #n (source_row, n_cells, max_len, c01, c02, c03, c04, c05, c06, c07, c08, c09, c10, c11, c12, c13, c14, c15, c16, c17, c18, c19, c20, c21, c22, c23, c24, c25, c26, c27, c28, c29, c30, c31, c32, c33, c34, c35, c36, c37, c38, c39, c40, c41, c42, c43, c44, c45, c46, c47, c48, c49, c50)
    SELECT j.[row], q.n_cells, q.max_len, j.c01, j.c02, j.c03, j.c04, j.c05, j.c06, j.c07, j.c08, j.c09, j.c10, j.c11, j.c12, j.c13, j.c14, j.c15, j.c16, j.c17, j.c18, j.c19, j.c20, j.c21, j.c22, j.c23, j.c24, j.c25, j.c26, j.c27, j.c28, j.c29, j.c30, j.c31, j.c32, j.c33, j.c34, j.c35, j.c36, j.c37, j.c38, j.c39, j.c40, j.c41, j.c42, j.c43, j.c44, j.c45, j.c46, j.c47, j.c48, j.c49, j.c50
    FROM OPENJSON(@rows_json) WITH ([row] int '$.row', cells nvarchar(max) '$.cells' AS JSON,
        c01 nvarchar(500) '$.cells[0]', c02 nvarchar(500) '$.cells[1]', c03 nvarchar(500) '$.cells[2]', c04 nvarchar(500) '$.cells[3]', c05 nvarchar(500) '$.cells[4]',
        c06 nvarchar(500) '$.cells[5]', c07 nvarchar(500) '$.cells[6]', c08 nvarchar(500) '$.cells[7]', c09 nvarchar(500) '$.cells[8]', c10 nvarchar(500) '$.cells[9]',
        c11 nvarchar(500) '$.cells[10]', c12 nvarchar(500) '$.cells[11]', c13 nvarchar(500) '$.cells[12]', c14 nvarchar(500) '$.cells[13]', c15 nvarchar(500) '$.cells[14]',
        c16 nvarchar(500) '$.cells[15]', c17 nvarchar(500) '$.cells[16]', c18 nvarchar(500) '$.cells[17]', c19 nvarchar(500) '$.cells[18]', c20 nvarchar(500) '$.cells[19]',
        c21 nvarchar(500) '$.cells[20]', c22 nvarchar(500) '$.cells[21]', c23 nvarchar(500) '$.cells[22]', c24 nvarchar(500) '$.cells[23]', c25 nvarchar(500) '$.cells[24]',
        c26 nvarchar(500) '$.cells[25]', c27 nvarchar(500) '$.cells[26]', c28 nvarchar(500) '$.cells[27]', c29 nvarchar(500) '$.cells[28]', c30 nvarchar(500) '$.cells[29]',
        c31 nvarchar(500) '$.cells[30]', c32 nvarchar(500) '$.cells[31]', c33 nvarchar(500) '$.cells[32]', c34 nvarchar(500) '$.cells[33]', c35 nvarchar(500) '$.cells[34]',
        c36 nvarchar(500) '$.cells[35]', c37 nvarchar(500) '$.cells[36]', c38 nvarchar(500) '$.cells[37]', c39 nvarchar(500) '$.cells[38]', c40 nvarchar(500) '$.cells[39]',
        c41 nvarchar(500) '$.cells[40]', c42 nvarchar(500) '$.cells[41]', c43 nvarchar(500) '$.cells[42]', c44 nvarchar(500) '$.cells[43]', c45 nvarchar(500) '$.cells[44]',
        c46 nvarchar(500) '$.cells[45]', c47 nvarchar(500) '$.cells[46]', c48 nvarchar(500) '$.cells[47]', c49 nvarchar(500) '$.cells[48]', c50 nvarchar(500) '$.cells[49]') j
    CROSS APPLY (SELECT n_cells = COUNT(*), max_len = MAX(LEN([value])) FROM OPENJSON(j.cells)) q;

    IF EXISTS (SELECT 1 FROM #n WHERE source_row IS NULL OR source_row < 1) THROW 50072, N'every staged row needs a positive row number', 1;
    IF EXISTS (SELECT source_row FROM #n GROUP BY source_row HAVING COUNT(*) > 1) THROW 50074, N'a row number appears twice in one batch', 1;
    IF EXISTS (SELECT 1 FROM #n WHERE n_cells > 50) THROW 50073, N'a staged row has more than 50 cells', 1;
    -- MEASURED DIVERGENCE, and the reason this check exists (tools/verify/r30_acceptance.py). The
    -- shipped procedure extracts a cell with JSON_VALUE, which returns the WHOLE string, and the INSERT
    -- into the nvarchar(500) column then fails with error 8152 -- a cell over 500 characters stops the
    -- run. `OPENJSON ... WITH (c01 nvarchar(500) ...)` instead TRUNCATES silently, which would stage a
    -- shortened cell as though it were the cell. It is refused here instead, explicitly and by number.
    -- LEN, not DATALENGTH: LEN ignores TRAILING SPACES, which is exactly what an INSERT into nvarchar(500)
    -- does too (it drops excess trailing blanks silently instead of raising 8152), so a 505-character cell
    -- whose last 5 characters are spaces still stages here, identically, as it does today.
    -- Above 4,000 characters the shipped procedure is itself silent (JSON_VALUE returns NULL in lax mode
    -- and a NULL is staged); this refusal covers that case too, so the one behaviour that changes is a
    -- silent NULL becoming a loud refusal. No cell that stages successfully today stages differently.
    IF EXISTS (SELECT 1 FROM #n WHERE max_len > 500) THROW 50075, N'a staged cell is longer than the 500 characters a staged cell can hold', 1;

    -- Inputs are immutable once staged: a row that is already staged for this run must arrive IDENTICAL. EXCEPT
    -- compares NULL to NULL as equal, which is exactly what R__06's 150-term OR chain spells out by hand.
    IF EXISTS (
        SELECT n.source_row, n.c01, n.c02, n.c03, n.c04, n.c05, n.c06, n.c07, n.c08, n.c09, n.c10, n.c11, n.c12, n.c13, n.c14, n.c15, n.c16, n.c17, n.c18, n.c19, n.c20, n.c21, n.c22, n.c23, n.c24, n.c25, n.c26, n.c27, n.c28, n.c29, n.c30, n.c31, n.c32, n.c33, n.c34, n.c35, n.c36, n.c37, n.c38, n.c39, n.c40, n.c41, n.c42, n.c43, n.c44, n.c45, n.c46, n.c47, n.c48, n.c49, n.c50
        FROM #n n WHERE EXISTS (SELECT 1 FROM stg.sap_export_row e WHERE e.run_id = @run_id AND e.source_code = @source_code AND e.source_row = n.source_row)
        EXCEPT
        SELECT e.source_row, e.c01, e.c02, e.c03, e.c04, e.c05, e.c06, e.c07, e.c08, e.c09, e.c10, e.c11, e.c12, e.c13, e.c14, e.c15, e.c16, e.c17, e.c18, e.c19, e.c20, e.c21, e.c22, e.c23, e.c24, e.c25, e.c26, e.c27, e.c28, e.c29, e.c30, e.c31, e.c32, e.c33, e.c34, e.c35, e.c36, e.c37, e.c38, e.c39, e.c40, e.c41, e.c42, e.c43, e.c44, e.c45, e.c46, e.c47, e.c48, e.c49, e.c50
        FROM stg.sap_export_row e WHERE e.run_id = @run_id AND e.source_code = @source_code
          AND EXISTS (SELECT 1 FROM #n n WHERE n.source_row = e.source_row))
        THROW 50070, N'A staged row differs from the row already staged for this run (inputs are immutable once staged; open a new run for new files)', 1;

    DECLARE @before int = (SELECT COUNT(*) FROM stg.sap_export_row WHERE run_id = @run_id AND source_code = @source_code);
    INSERT stg.sap_export_row (run_id, source_code, source_row, c01, c02, c03, c04, c05, c06, c07, c08, c09, c10, c11, c12, c13, c14, c15, c16, c17, c18, c19, c20, c21, c22, c23, c24, c25, c26, c27, c28, c29, c30, c31, c32, c33, c34, c35, c36, c37, c38, c39, c40, c41, c42, c43, c44, c45, c46, c47, c48, c49, c50)
    SELECT @run_id, @source_code, n.source_row, n.c01, n.c02, n.c03, n.c04, n.c05, n.c06, n.c07, n.c08, n.c09, n.c10, n.c11, n.c12, n.c13, n.c14, n.c15, n.c16, n.c17, n.c18, n.c19, n.c20, n.c21, n.c22, n.c23, n.c24, n.c25, n.c26, n.c27, n.c28, n.c29, n.c30, n.c31, n.c32, n.c33, n.c34, n.c35, n.c36, n.c37, n.c38, n.c39, n.c40, n.c41, n.c42, n.c43, n.c44, n.c45, n.c46, n.c47, n.c48, n.c49, n.c50
    FROM #n n WHERE NOT EXISTS (SELECT 1 FROM stg.sap_export_row e WHERE e.run_id = @run_id AND e.source_code = @source_code AND e.source_row = n.source_row);
    DECLARE @ins int = @@ROWCOUNT;
    SELECT @run_id AS run_id, @source_code AS source_code, @batch_no AS batch_no, (SELECT COUNT(*) FROM #n) AS rows_in_batch, @ins AS rows_inserted,
           (SELECT COUNT(*) FROM #n) - @ins AS rows_already_present, @before + @ins AS staged_total;
END;
GO

-- -------------------------------------------------------------------------------------------------------------------------------------
-- The whole file in one pass: no cursor, no per-batch EXEC, one temp table, one count. Drop-in replacement for
-- mis.usp_stage_input_file (R__08) -- same parameters, same checks in the same order, same single result row.
-- -------------------------------------------------------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_stage_input_file_fast @run_id nvarchar(40), @logical_name varchar(30), @intake_json nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    IF ISJSON(@intake_json) = 0 THROW 50101, N'intake_json is not valid JSON (the builder intake did not return its result)', 1;
    DECLARE @exp_name nvarchar(260), @exp_sha char(64);
    SELECT @exp_name = file_name, @exp_sha = sha256 FROM run.run_submission_file WHERE run_id = @run_id AND logical_name = @logical_name;
    IF @exp_name IS NULL THROW 50102, N'The run has no submitted file for this logical name', 1;
    DECLARE @name nvarchar(260) = JSON_VALUE(@intake_json, '$.file_name'), @sha varchar(100) = LOWER(JSON_VALUE(@intake_json, '$.sha256')),
            @bytes bigint = TRY_CAST(JSON_VALUE(@intake_json, '$.bytes') AS bigint), @rows int = TRY_CAST(JSON_VALUE(@intake_json, '$.rows_in_file') AS int),
            @nb int = TRY_CAST(JSON_VALUE(@intake_json, '$.batch_count') AS int);
    IF @name IS NULL OR @name <> @exp_name OR @sha IS NULL OR @sha <> @exp_sha
    BEGIN
        DECLARE @m1 nvarchar(1000) = CONCAT(N'Input identity check failed for ', @logical_name, N': the builder read ', ISNULL(@name, N'?'), N' sha256 ', ISNULL(@sha, N'?'),
                                            N' but the run was opened with ', @exp_name, N' sha256 ', @exp_sha, N' (file replaced after submission?)');
        THROW 50103, @m1, 1;
    END
    IF ISNULL(@rows, 0) < 1 OR ISNULL(@nb, 0) < 1 THROW 50104, N'The input file has no rows / no staging batches', 1;
    DECLARE @reg TABLE (already_registered bit, logical_name varchar(30), rows_in_file int);
    INSERT @reg EXEC mis.usp_run_register_file @run_id = @run_id, @logical_name = @logical_name, @file_name = @name, @sha256 = @sha, @bytes = @bytes, @rows_in_file = @rows,
         @storage_zone = 'MIS_FILE_SERVICE_INPUT';

    -- The shipped procedure reached this refusal through the batch procedure it EXEC'd per batch; here the
    -- batches are shredded in one statement, so the same refusal is made explicitly over the batch LIST (221
    -- elements for the real September file, not 220,491 rows) -- otherwise a malformed batch would surface as
    -- SQL Server's own raw JSON error instead of 50071.
    IF EXISTS (SELECT 1 FROM OPENJSON(@intake_json, '$.batches') WITH (rows_json nvarchar(max)) b
               WHERE b.rows_json IS NULL OR ISJSON(b.rows_json) = 0) THROW 50071, N'rows_json is not valid JSON', 1;

    -- every batch of the intake shredded in ONE statement: one parse for the batch list, one for each batch's row
    -- array (which also resolves all 50 cell positions), plus the element count per row -- instead of 52 parses
    -- per row driven by a cursor that re-creates this temp table 221 times.
    CREATE TABLE #n (batch_no int NOT NULL, source_row int NULL, n_cells int, max_len int, c01 nvarchar(500), c02 nvarchar(500), c03 nvarchar(500), c04 nvarchar(500), c05 nvarchar(500), c06 nvarchar(500), c07 nvarchar(500), c08 nvarchar(500), c09 nvarchar(500), c10 nvarchar(500), c11 nvarchar(500), c12 nvarchar(500), c13 nvarchar(500), c14 nvarchar(500), c15 nvarchar(500), c16 nvarchar(500), c17 nvarchar(500), c18 nvarchar(500), c19 nvarchar(500), c20 nvarchar(500), c21 nvarchar(500), c22 nvarchar(500), c23 nvarchar(500), c24 nvarchar(500), c25 nvarchar(500), c26 nvarchar(500), c27 nvarchar(500), c28 nvarchar(500), c29 nvarchar(500), c30 nvarchar(500), c31 nvarchar(500), c32 nvarchar(500), c33 nvarchar(500), c34 nvarchar(500), c35 nvarchar(500), c36 nvarchar(500), c37 nvarchar(500), c38 nvarchar(500), c39 nvarchar(500), c40 nvarchar(500), c41 nvarchar(500), c42 nvarchar(500), c43 nvarchar(500), c44 nvarchar(500), c45 nvarchar(500), c46 nvarchar(500), c47 nvarchar(500), c48 nvarchar(500), c49 nvarchar(500), c50 nvarchar(500));
    INSERT #n (batch_no, source_row, n_cells, max_len, c01, c02, c03, c04, c05, c06, c07, c08, c09, c10, c11, c12, c13, c14, c15, c16, c17, c18, c19, c20, c21, c22, c23, c24, c25, c26, c27, c28, c29, c30, c31, c32, c33, c34, c35, c36, c37, c38, c39, c40, c41, c42, c43, c44, c45, c46, c47, c48, c49, c50)
    SELECT b.batch_no, j.[row], q.n_cells, q.max_len, j.c01, j.c02, j.c03, j.c04, j.c05, j.c06, j.c07, j.c08, j.c09, j.c10, j.c11, j.c12, j.c13, j.c14, j.c15, j.c16, j.c17, j.c18, j.c19, j.c20, j.c21, j.c22, j.c23, j.c24, j.c25, j.c26, j.c27, j.c28, j.c29, j.c30, j.c31, j.c32, j.c33, j.c34, j.c35, j.c36, j.c37, j.c38, j.c39, j.c40, j.c41, j.c42, j.c43, j.c44, j.c45, j.c46, j.c47, j.c48, j.c49, j.c50
    FROM OPENJSON(@intake_json, '$.batches') WITH (batch_no int, rows_json nvarchar(max)) b
    CROSS APPLY OPENJSON(b.rows_json) WITH ([row] int '$.row', cells nvarchar(max) '$.cells' AS JSON,
        c01 nvarchar(500) '$.cells[0]', c02 nvarchar(500) '$.cells[1]', c03 nvarchar(500) '$.cells[2]', c04 nvarchar(500) '$.cells[3]', c05 nvarchar(500) '$.cells[4]',
        c06 nvarchar(500) '$.cells[5]', c07 nvarchar(500) '$.cells[6]', c08 nvarchar(500) '$.cells[7]', c09 nvarchar(500) '$.cells[8]', c10 nvarchar(500) '$.cells[9]',
        c11 nvarchar(500) '$.cells[10]', c12 nvarchar(500) '$.cells[11]', c13 nvarchar(500) '$.cells[12]', c14 nvarchar(500) '$.cells[13]', c15 nvarchar(500) '$.cells[14]',
        c16 nvarchar(500) '$.cells[15]', c17 nvarchar(500) '$.cells[16]', c18 nvarchar(500) '$.cells[17]', c19 nvarchar(500) '$.cells[18]', c20 nvarchar(500) '$.cells[19]',
        c21 nvarchar(500) '$.cells[20]', c22 nvarchar(500) '$.cells[21]', c23 nvarchar(500) '$.cells[22]', c24 nvarchar(500) '$.cells[23]', c25 nvarchar(500) '$.cells[24]',
        c26 nvarchar(500) '$.cells[25]', c27 nvarchar(500) '$.cells[26]', c28 nvarchar(500) '$.cells[27]', c29 nvarchar(500) '$.cells[28]', c30 nvarchar(500) '$.cells[29]',
        c31 nvarchar(500) '$.cells[30]', c32 nvarchar(500) '$.cells[31]', c33 nvarchar(500) '$.cells[32]', c34 nvarchar(500) '$.cells[33]', c35 nvarchar(500) '$.cells[34]',
        c36 nvarchar(500) '$.cells[35]', c37 nvarchar(500) '$.cells[36]', c38 nvarchar(500) '$.cells[37]', c39 nvarchar(500) '$.cells[38]', c40 nvarchar(500) '$.cells[39]',
        c41 nvarchar(500) '$.cells[40]', c42 nvarchar(500) '$.cells[41]', c43 nvarchar(500) '$.cells[42]', c44 nvarchar(500) '$.cells[43]', c45 nvarchar(500) '$.cells[44]',
        c46 nvarchar(500) '$.cells[45]', c47 nvarchar(500) '$.cells[46]', c48 nvarchar(500) '$.cells[47]', c49 nvarchar(500) '$.cells[48]', c50 nvarchar(500) '$.cells[49]') j
    CROSS APPLY (SELECT n_cells = COUNT(*), max_len = MAX(LEN([value])) FROM OPENJSON(j.cells)) q;

    IF (SELECT COUNT(DISTINCT batch_no) FROM #n) <> @nb THROW 50105, N'The number of staging batches differs from the intake batch_count', 1;
    IF EXISTS (SELECT 1 FROM #n WHERE source_row IS NULL OR source_row < 1) THROW 50072, N'every staged row needs a positive row number', 1;
    IF EXISTS (SELECT source_row FROM #n GROUP BY batch_no, source_row HAVING COUNT(*) > 1) THROW 50074, N'a row number appears twice in one batch', 1;
    IF EXISTS (SELECT 1 FROM #n WHERE n_cells > 50) THROW 50073, N'a staged row has more than 50 cells', 1;
    -- MEASURED DIVERGENCE, and the reason this check exists (tools/verify/r30_acceptance.py). The
    -- shipped procedure extracts a cell with JSON_VALUE, which returns the WHOLE string, and the INSERT
    -- into the nvarchar(500) column then fails with error 8152 -- a cell over 500 characters stops the
    -- run. `OPENJSON ... WITH (c01 nvarchar(500) ...)` instead TRUNCATES silently, which would stage a
    -- shortened cell as though it were the cell. It is refused here instead, explicitly and by number.
    -- LEN, not DATALENGTH: LEN ignores TRAILING SPACES, which is exactly what an INSERT into nvarchar(500)
    -- does too (it drops excess trailing blanks silently instead of raising 8152), so a 505-character cell
    -- whose last 5 characters are spaces still stages here, identically, as it does today.
    -- Above 4,000 characters the shipped procedure is itself silent (JSON_VALUE returns NULL in lax mode
    -- and a NULL is staged); this refusal covers that case too, so the one behaviour that changes is a
    -- silent NULL becoming a loud refusal. No cell that stages successfully today stages differently.
    IF EXISTS (SELECT 1 FROM #n WHERE max_len > 500) THROW 50075, N'a staged cell is longer than the 500 characters a staged cell can hold', 1;
    IF EXISTS (
        SELECT n.source_row, n.c01, n.c02, n.c03, n.c04, n.c05, n.c06, n.c07, n.c08, n.c09, n.c10, n.c11, n.c12, n.c13, n.c14, n.c15, n.c16, n.c17, n.c18, n.c19, n.c20, n.c21, n.c22, n.c23, n.c24, n.c25, n.c26, n.c27, n.c28, n.c29, n.c30, n.c31, n.c32, n.c33, n.c34, n.c35, n.c36, n.c37, n.c38, n.c39, n.c40, n.c41, n.c42, n.c43, n.c44, n.c45, n.c46, n.c47, n.c48, n.c49, n.c50
        FROM #n n WHERE EXISTS (SELECT 1 FROM stg.sap_export_row e WHERE e.run_id = @run_id AND e.source_code = @logical_name AND e.source_row = n.source_row)
        EXCEPT
        SELECT e.source_row, e.c01, e.c02, e.c03, e.c04, e.c05, e.c06, e.c07, e.c08, e.c09, e.c10, e.c11, e.c12, e.c13, e.c14, e.c15, e.c16, e.c17, e.c18, e.c19, e.c20, e.c21, e.c22, e.c23, e.c24, e.c25, e.c26, e.c27, e.c28, e.c29, e.c30, e.c31, e.c32, e.c33, e.c34, e.c35, e.c36, e.c37, e.c38, e.c39, e.c40, e.c41, e.c42, e.c43, e.c44, e.c45, e.c46, e.c47, e.c48, e.c49, e.c50
        FROM stg.sap_export_row e WHERE e.run_id = @run_id AND e.source_code = @logical_name
          AND EXISTS (SELECT 1 FROM #n n WHERE n.source_row = e.source_row))
        THROW 50070, N'A staged row differs from the row already staged for this run (inputs are immutable once staged; open a new run for new files)', 1;

    INSERT stg.sap_export_row (run_id, source_code, source_row, c01, c02, c03, c04, c05, c06, c07, c08, c09, c10, c11, c12, c13, c14, c15, c16, c17, c18, c19, c20, c21, c22, c23, c24, c25, c26, c27, c28, c29, c30, c31, c32, c33, c34, c35, c36, c37, c38, c39, c40, c41, c42, c43, c44, c45, c46, c47, c48, c49, c50)
    SELECT @run_id, @logical_name, n.source_row, n.c01, n.c02, n.c03, n.c04, n.c05, n.c06, n.c07, n.c08, n.c09, n.c10, n.c11, n.c12, n.c13, n.c14, n.c15, n.c16, n.c17, n.c18, n.c19, n.c20, n.c21, n.c22, n.c23, n.c24, n.c25, n.c26, n.c27, n.c28, n.c29, n.c30, n.c31, n.c32, n.c33, n.c34, n.c35, n.c36, n.c37, n.c38, n.c39, n.c40, n.c41, n.c42, n.c43, n.c44, n.c45, n.c46, n.c47, n.c48, n.c49, n.c50
    FROM #n n WHERE NOT EXISTS (SELECT 1 FROM stg.sap_export_row e WHERE e.run_id = @run_id AND e.source_code = @logical_name AND e.source_row = n.source_row);
    DECLARE @ins int = @@ROWCOUNT;

    DECLARE @staged int = (SELECT COUNT(*) FROM stg.sap_export_row WHERE run_id = @run_id AND source_code = @logical_name);
    IF @staged <> @rows
    BEGIN
        DECLARE @m2 nvarchar(400) = CONCAT(N'Staging incomplete for ', @logical_name, N': ', @staged, N' rows staged, the file has ', @rows);
        THROW 50106, @m2, 1;
    END
    INSERT run.run_event (run_id, event_type, detail) VALUES (@run_id, 'FILE_STAGED', CONCAT(@logical_name, N' rows=', @rows, N' batches=', @nb, N' inserted=',
        @ins, N' already_present=', (SELECT COUNT(*) FROM #n) - @ins));
    SELECT @run_id AS run_id, @logical_name AS logical_name, @name AS file_name, @sha AS sha256, @rows AS rows_in_file, @nb AS batch_count,
           @ins AS rows_inserted, (SELECT COUNT(*) FROM #n) - @ins AS rows_already_present, @staged AS staged_total,
           (SELECT already_registered FROM @reg) AS already_registered;
END;
GO
