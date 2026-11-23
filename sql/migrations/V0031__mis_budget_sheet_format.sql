-- V0031: the UPLOADED Budget sheet's own formatting (hidden rows, column outline levels, widths, row heights, tab colour), kept per reporting period.
-- PURELY ADDITIVE: one new table, no existing object altered.
--
-- Client feedback on the April MIS (2026-11-23, item 3): the Budget tab must be an exact replica of the uploaded Budget file, including the rows the
-- upload hides ("the input file is the holy grail of truth" -- owner). The engine only ever staged the Budget's CELL VALUES (stg.wf4_cell), so every
-- hidden row, outline level and width of the upload was lost before the workbook was built. The Finance UI now reads that formatting from the uploaded
-- file when a run starts (tools/mis_tester_ui/budget_format.py) and records it here; usp_wf6_prepare_workbook_payload returns the newest record of the
-- run's period as `wf4_budget_format`, and the builder applies it to the Budget tab.
--
-- Append-only, like the Manual Entries input sets: a new upload of the same period is a new row, the newest wins, nothing is updated or deleted.

CREATE TABLE ctl.budget_sheet_format (
    format_id         int            IDENTITY(1,1) NOT NULL CONSTRAINT PK_budget_sheet_format PRIMARY KEY,
    reporting_period  char(7)        NOT NULL CONSTRAINT CK_budget_sheet_format_period CHECK (reporting_period LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]'),
    source_file       nvarchar(260)  NOT NULL,
    source_sha256     char(64)       NOT NULL CONSTRAINT CK_budget_sheet_format_sha CHECK (LEN(source_sha256) = 64),
    sheet_name        nvarchar(128)  NOT NULL,
    format_json       nvarchar(max)  NOT NULL CONSTRAINT CK_budget_sheet_format_json CHECK (ISJSON(format_json) = 1),
    loaded_by         nvarchar(128)  NOT NULL,
    loaded_utc        datetime2(3)   NOT NULL CONSTRAINT DF_budget_sheet_format_utc DEFAULT SYSUTCDATETIME()
);
GO

CREATE INDEX IX_budget_sheet_format_period ON ctl.budget_sheet_format (reporting_period, format_id DESC);
GO
