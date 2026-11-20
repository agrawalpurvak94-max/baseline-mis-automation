-- R__10: the central reconciliation-tolerance policy for WF-1..WF-6.
--
-- APPROVED TOLERANCE = INR 100 (owner decision DL-001 / 2026-10-21; Phase 2 directive OQ-P1-01).
-- The policy VALUE lives in ref.tolerance_policy (V0004, scope 'ALL', value 100, unit INR,
-- basis EXACT_UNROUNDED). This file provides the single comparison implementation so no workflow
-- hard-codes a threshold of its own.
--
-- Three thresholds exist in the source material and MUST NOT be confused:
--   SOP for MIS step 5         : variance "resolved to zero"
--   owner decision DL-001      : INR 100                      <-- THE APPROVED ACCEPTANCE TOLERANCE
--   Google wf4-report-config   : recon_tolerance_lakh = 0.01  == INR 1,000 (10x looser; NOT used)
-- Google's lakh figure is deliberately NOT used. Where an upstream calculation produces a variance
-- in lakhs it must be converted with mis.fn_lakh_to_inr BEFORE comparison, so the unit is never
-- ambiguous at the point of judgement.
--
-- Design notes:
--   * the comparison functions are PURE (no table access) so they stay deterministic, unit-testable
--     and place no SCHEMABINDING dependency on ref.tolerance_policy (a WF-0 table).
--   * policy resolution is a procedure, mirroring the existing pattern in R__05_wf02_procs.sql:264
--     (scope-specific row, else scope 'ALL', else THROW - never a silent default).
--   * DL-032 convention: WITH SCHEMABINDING, INLINE = OFF, DECLAREs + ONE final RETURN, no nested UDF call.

DROP FUNCTION IF EXISTS mis.fn_within_tolerance;
DROP FUNCTION IF EXISTS mis.fn_lakh_to_inr;
DROP FUNCTION IF EXISTS mis.fn_inr_to_lakh;
GO

-- Exact lakh -> INR conversion. decimal (not float) so the conversion is exact and the
-- comparison in mis.fn_within_tolerance is never affected by binary rounding.
CREATE OR ALTER FUNCTION mis.fn_lakh_to_inr(@lakh decimal(38, 10))
RETURNS decimal(38, 6)
WITH SCHEMABINDING, INLINE = OFF
AS
BEGIN
    DECLARE @inr decimal(38, 6) = CAST(@lakh * 100000 AS decimal(38, 6));
    RETURN @inr;
END
GO

CREATE OR ALTER FUNCTION mis.fn_inr_to_lakh(@inr decimal(38, 10))
RETURNS decimal(38, 10)
WITH SCHEMABINDING, INLINE = OFF
AS
BEGIN
    DECLARE @lakh decimal(38, 10) = CAST(@inr / 100000 AS decimal(38, 10));
    RETURN @lakh;
END
GO

-- The ONE tolerance comparison used by every WF-1..WF-6 reconciliation.
--   returns 1  when ABS(@variance_inr) <= @tolerance_inr   (AT the boundary PASSES)
--   returns 0  when ABS(@variance_inr) >  @tolerance_inr
--   returns NULL when either argument is NULL -> callers must treat NULL as FAIL (fail closed),
--                never as "no mismatch". Unverifiable control data is a failure, not a pass.
-- Sign is irrelevant by design: the magnitude of the variance is judged, so -150 and +150 behave
-- identically. The basis is EXACT_UNROUNDED: no rounding is applied before the comparison.
CREATE OR ALTER FUNCTION mis.fn_within_tolerance(@variance_inr decimal(38, 10), @tolerance_inr decimal(38, 10))
RETURNS bit
WITH SCHEMABINDING, INLINE = OFF
AS
BEGIN
    DECLARE @verdict bit = CASE
        WHEN @variance_inr IS NULL OR @tolerance_inr IS NULL THEN NULL
        WHEN ABS(@variance_inr) <= @tolerance_inr THEN 1
        ELSE 0
    END;
    RETURN @verdict;
END
GO

-- Resolve the ACTIVE tolerance for a scope: the scope's own row, else the 'ALL' row, else THROW.
-- Never returns a default. @scope accepts any value; unknown scopes simply fall through to 'ALL'.
CREATE OR ALTER PROCEDURE mis.usp_resolve_tolerance
    @scope varchar(20),
    @tolerance_inr decimal(19, 6) OUTPUT,
    @policy_id int = NULL OUTPUT
AS
BEGIN
    SET NOCOUNT ON;

    SELECT TOP (1) @tolerance_inr = value, @policy_id = policy_id
    FROM ref.tolerance_policy
    WHERE is_active = 1
      AND scope = @scope
      AND unit = 'INR';

    IF @tolerance_inr IS NULL
        SELECT TOP (1) @tolerance_inr = value, @policy_id = policy_id
        FROM ref.tolerance_policy
        WHERE is_active = 1
          AND scope = 'ALL'
          AND unit = 'INR';

    IF @tolerance_inr IS NULL
        THROW 50210, N'No active INR tolerance policy in ref.tolerance_policy for the requested scope or ''ALL'': the step refuses to run.', 1;
END
GO
