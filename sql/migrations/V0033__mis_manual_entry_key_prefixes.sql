-- V0033 (2026-11-24): a reference table of ALLOWED OPTIONAL manual-entry input-key prefixes, replacing the hardcoded LIKE chain that
-- lived inside mis.usp_manual_input_load (R__24). PURELY ADDITIVE: one new table; no existing table, column or constraint changed.
--
-- Why: every optional (non-required) manual-entry key so far (cogs_rmpm:, cogs_other:, japan:, exports_realloc:, reclass_) was
-- allowed by a hand-written OR-chain of LIKE patterns inside the procedure body. Client feedback 2026-11-24 adds two more families
-- of optional keys in the SAME shape (qty:<plant>, Plant wise P&L row 53/55 quantity; plant_exp:<key>, the Plant wise Exp typed
-- adjustments) -- rather than growing the OR-chain a third time, this migration gives the allow-list its own small reference table,
-- seeded by R__24 (the same file that owns mis.usp_manual_input_load), so a future optional-key family is one additive INSERT,
-- never another procedure edit. The CLOSED exact-key lists (REQUIRED, and reclass_*'s own fixed set) are unchanged and still
-- enforced in Python (tools/mis_tester_ui/manual_input_file.py) and in mis.fn_manual_required_keys() -- this table only widens or
-- narrows which PREFIX an otherwise-unknown key is allowed to start with.
--
-- Rollback: sql/rollback/V0033_rollback.sql (hand-run; DROP TABLE only, after R__24 is reverted to a copy that does not reference it).

CREATE TABLE ref.manual_entry_key_prefix (
    prefix        nvarchar(40)  NOT NULL CONSTRAINT PK_manual_entry_key_prefix PRIMARY KEY,
    description   nvarchar(200) NOT NULL,
    added_utc     datetime2(3)  NOT NULL CONSTRAINT DF_manual_entry_key_prefix_utc DEFAULT SYSUTCDATETIME()
);
GO
