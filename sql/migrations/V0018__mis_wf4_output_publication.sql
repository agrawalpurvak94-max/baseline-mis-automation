-- V0018: WF-4 output-file publication tracking. WF-4 is the FIRST workflow in this project that
-- generates an MIS output workbook (CLAUDE.md Sec.6, "Output-file publication (binding for every
-- workflow that generates a deliverable)"): "a generated-but-unpublished file, or a publication
-- whose hash does not match, is a run FAIL, not a PASS with a caveat." This migration adds the
-- columns and the dedicated procedure that let mis.usp_wf4_finish enforce that rule.

ALTER TABLE calc.wf4_result ADD
    output_file_name    nvarchar(260) NULL,
    output_sha256        char(64)      NULL,
    output_bytes          bigint        NULL,
    output_published      bit           NULL;
