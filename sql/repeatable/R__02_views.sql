-- R__02: views over stg.sap_export_row (generated for c01..c50; keep in step with V0005).
CREATE OR ALTER VIEW stg.v_sap_export_cell AS
SELECT r.run_id, r.source_code, r.source_row, x.col_idx, x.v
FROM stg.sap_export_row r
CROSS APPLY (VALUES (1,r.c01),(2,r.c02),(3,r.c03),(4,r.c04),(5,r.c05),(6,r.c06),(7,r.c07),(8,r.c08),(9,r.c09),(10,r.c10),(11,r.c11),(12,r.c12),(13,r.c13),(14,r.c14),(15,r.c15),(16,r.c16),(17,r.c17),(18,r.c18),(19,r.c19),(20,r.c20),(21,r.c21),(22,r.c22),(23,r.c23),(24,r.c24),(25,r.c25),(26,r.c26),(27,r.c27),(28,r.c28),(29,r.c29),(30,r.c30),(31,r.c31),(32,r.c32),(33,r.c33),(34,r.c34),(35,r.c35),(36,r.c36),(37,r.c37),(38,r.c38),(39,r.c39),(40,r.c40),(41,r.c41),(42,r.c42),(43,r.c43),(44,r.c44),(45,r.c45),(46,r.c46),(47,r.c47),(48,r.c48),(49,r.c49),(50,r.c50)) x(col_idx, v);
GO
-- (DL-032: the mis.fn_trim expression is written inline - same result, no per-row scalar-UDF call)
-- row_text = the trimmed concatenation of every cell; length 0 <=> every cell is NULL/blank (oracle: all(c is None or str(c).strip() == ""))
CREATE OR ALTER VIEW stg.v_sap_export_row_text AS
SELECT r.run_id, r.source_code, r.source_row, CAST(LTRIM(RTRIM(REPLACE(REPLACE(REPLACE(REPLACE(CONCAT(r.c01, r.c02, r.c03, r.c04, r.c05, r.c06, r.c07, r.c08, r.c09, r.c10, r.c11, r.c12, r.c13, r.c14, r.c15, r.c16, r.c17, r.c18, r.c19, r.c20, r.c21, r.c22, r.c23, r.c24, r.c25, r.c26, r.c27, r.c28, r.c29, r.c30, r.c31, r.c32, r.c33, r.c34, r.c35, r.c36, r.c37, r.c38, r.c39, r.c40, r.c41, r.c42, r.c43, r.c44, r.c45, r.c46, r.c47, r.c48, r.c49, r.c50), NCHAR(9), N' '), NCHAR(10), N' '), NCHAR(13), N' '), NCHAR(160), N' '))) AS nvarchar(max)) AS row_text
FROM stg.sap_export_row r;
