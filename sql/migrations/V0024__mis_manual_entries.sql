-- V0024: Manual Entries persistence (pilot, 2026-11-19).  PURELY ADDITIVE: one new table; no existing object is altered.
--
-- Problem: the `Manual Entries` worksheet is generated from hard-coded POC defaults (wf4_report_config.json `poc_hardcodes`), the same
-- for every month, and nothing Finance types survives the next build.  This table is the SQL home of every Finance-controlled value,
-- by REPORTING PERIOD, with a full audit history.
--
-- Design:
--   * APPEND-ONLY.  A change never updates or deletes a row: it inserts the next version_no for (reporting_period, input_key).
--     The CURRENT value of an entry is its highest version_no.  History is therefore complete and cannot be silently rewritten.
--   * Period isolation: (reporting_period, input_key) is the identity.  July's value and August's value are separate rows
--     (UQ_manual_entry_version); nothing here ever copies one period into another except the explicit, recorded carry-forward action.
--   * Status: DRAFT (editable) or APPROVED.  Changing an APPROVED value requires an explicit supersede flag AND a reason
--     (mis.usp_manual_entry_save, R__24) and the new version is DRAFT again until re-approved.
--   * Identity: the application has no authentication, so entered_by records the Windows login that ran the app and
--     identity_basis says so; nothing is invented.
--   * Amount is NULL when Finance leaves a value blank / clears it (blank = "not entered", never 0).
--
-- Rollback: sql\rollback\V0024_rollback.sql (refuses to run while the table holds rows unless told to).

CREATE TABLE ctl.manual_entry (
    entry_id             bigint        IDENTITY(1,1) NOT NULL CONSTRAINT PK_manual_entry PRIMARY KEY,
    reporting_period     char(7)       NOT NULL
        CONSTRAINT CK_manual_entry_period CHECK (reporting_period LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]'),
    input_key            nvarchar(120) NOT NULL CONSTRAINT CK_manual_entry_key CHECK (LEN(LTRIM(RTRIM(input_key))) > 0),
    version_no           int           NOT NULL CONSTRAINT CK_manual_entry_version CHECK (version_no >= 1),
    amount               decimal(38,10) NULL,
    unit                 nvarchar(30)  NULL,
    entry_status         varchar(10)   NOT NULL CONSTRAINT CK_manual_entry_status CHECK (entry_status IN ('DRAFT', 'APPROVED')),
    action               varchar(20)   NOT NULL
        CONSTRAINT CK_manual_entry_action CHECK (action IN ('ENTERED', 'APPROVED', 'SUPERSEDE', 'CARRIED_FORWARD', 'CLEARED')),
    source_note          nvarchar(400) NULL,
    change_reason        nvarchar(400) NULL,
    carried_from_period  char(7)       NULL,
    carried_from_version int           NULL,
    entered_by           nvarchar(128) NOT NULL,
    identity_basis       nvarchar(80)  NOT NULL,
    created_utc          datetime2(3)  NOT NULL CONSTRAINT DF_manual_entry_utc DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_manual_entry_version UNIQUE (reporting_period, input_key, version_no),
    CONSTRAINT CK_manual_entry_carry CHECK ((action = 'CARRIED_FORWARD' AND carried_from_period IS NOT NULL)
                                         OR (action <> 'CARRIED_FORWARD' AND carried_from_period IS NULL))
) WITH (DATA_COMPRESSION = ROW);
GO
