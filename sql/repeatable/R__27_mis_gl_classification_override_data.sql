-- R__27: ad-hoc GL classification overrides (hand-maintained, like R__18's WF-6 disclosed-item
-- catalog and R__26's function-split overrides -- identified case by case, not generated from any
-- config file). See V0029 for the table and the full rationale.

DELETE ref.gl_classification_override;

INSERT ref.gl_classification_override (gl, company_code, main_grouping, grouping_name, status, added_by, reason) VALUES
(5501990, '1000', N'Tax', N'Interim Dividend', 'CONFIRMED', N'owner (2026-11-21)',
 N'Prop Dividend (P&L), first seen 2026-09 RAW TB, net INR 0. No row in either frozen PL/BS authority; no Interim Dividend grouping found in ref.coa/ref.pl_bs_mapping or any client workbook (only our own PL INR report-row label, unrelated). Client confirmed this grouping 2026-11-21; Tax follows adjacent GL 5502000 Dividend Tax (P&L).');
