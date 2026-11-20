-- V0026: where a Manual Entries input set came from (2026-11-20, same day as V0025). PURELY ADDITIVE: two nullable columns.
--
-- Design change (owner, 2026-11-20): the Manual Entries workbook is NOT uploaded with a run. The engine runs, the customer downloads the
-- workbook and types this month's values into its `Manual Entries` tab, and the tab's live formulas update every dependent sheet. Feeding
-- those typed values back into SQL is a later phase (revision flow), so a run creates its own input set instead:
--   * the period already has a set            -> that set is used (re-running a month changes nothing)
--   * otherwise, the latest EARLIER period's values are carried forward, marked so the tab can say "carried from <month> - confirm"
--   * no earlier set at all (first month ever) -> every required input starts at 0, marked EMPTY, for the customer to fill in
--
-- `origin` records which of those happened, so the workbook can tell the customer the truth instead of presenting a carried-forward
-- number as if it were confirmed. Nothing existing is altered; rows written before this migration simply have origin NULL.
-- Rollback: sql/rollback/V0026_rollback.sql

ALTER TABLE ctl.manual_input_set ADD
    origin       varchar(20) NULL
        CONSTRAINT CK_manual_input_set_origin CHECK (origin IN ('UPLOAD', 'SEEDED', 'CARRIED_FORWARD', 'EMPTY')),
    carried_from char(7)     NULL;
GO
