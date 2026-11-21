-- R__26: WF-4 GL-level function-split overrides (hand-maintained, like R__18's WF-6 disclosed-item
-- catalog -- these are 2 rows, identified by reading the client's own real workbook formulas, not
-- generated from any config file). See V0028 for the table and the full rationale.
--
-- Evidence: Current month PL row formulas read directly (openpyxl, read_only + data_only=False) from
-- the client's own leadership-presentation workbooks, confirmed identical in ALL of April/May/June/
-- July/August 2026:
--   GL 6101510 row 263 (April file): F263 = SUM(T263:W263)*0 ; H263 = Z263+SUM(T263:W263)
--   GL 5501020 row 179 (August file): F179 = SUM(L179:Z179) ; G179 = 0 ; H179 = 0
-- Full writeup: docs/migration/wf4-wf5-function-reclass-obr10-obr11-fix.md

DELETE ref.wf4_gl_function_override;

INSERT ref.wf4_gl_function_override (gl, company_code, move_from_function, move_to_function, move_fraction, obr, evidence) VALUES
(6101510, '1000', 'SGNA', 'RD', 1.0, 'OBR-10',
 N'Clinical Trial Expns / Laboratory expenses. Client Current month PL!F263=SUM(T:W)*0, H263=Z+SUM(T:W), confirmed Apr-Aug 2026. Supersedes the stale 4.1921L fixed amount in ref.wf5_function_reclass OBR-10 (real figure is a flat -14.4L every month, a one-time April posting carried in cumulative YTD).'),
(5501020, '1000', 'MANUFACTURING', 'SGNA', 1.0, 'OBR-11',
 N'Transport Expns / Forwarding-Distribution. Client Current month PL!F179=SUM(L:Z), G179=0, H179=0, confirmed Apr-Aug 2026. Supersedes the incomplete RD-only 0.4556L reclass in ref.wf5_function_reclass OBR-11 (client moves BOTH Manufacturing and R&D into SGNA, not R&D alone).'),
(5501020, '1000', 'RD', 'SGNA', 1.0, 'OBR-11',
 N'Same GL/row as above; Manufacturing->SGNA and RD->SGNA are two override rows for one GL, see the OBR-11 row.');
