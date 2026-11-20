-- V0009: PAGE data compression for the staging and calculation tables (DL-035, memory reduction).
-- Measured with sp_estimate_data_compression_savings on the real 2026-08 data: stg.sap_export_row 160 MB -> 34 MB, stg.sap_fbl3n_line 83 MB -> 13 MB, stg.sap_ke5z_line
-- 9 MB -> 1.4 MB (about -80 %). These pages are what SQL Server keeps in memory when the tables are read, so the MIS working set shrinks by the same factor.
-- No logic, key, column or result changes. One table per batch (SIMPLE recovery, capped log: each rebuild is minimally logged and committed on its own).
-- Idempotent: rebuilding an already compressed table is a no-op in effect.
ALTER TABLE stg.sap_export_row REBUILD PARTITION = ALL WITH (DATA_COMPRESSION = PAGE);
GO
ALTER TABLE stg.sap_fbl3n_line REBUILD PARTITION = ALL WITH (DATA_COMPRESSION = PAGE);
GO
ALTER TABLE stg.sap_ke5z_line REBUILD PARTITION = ALL WITH (DATA_COMPRESSION = PAGE);
GO
ALTER TABLE stg.raw_tb_line REBUILD PARTITION = ALL WITH (DATA_COMPRESSION = PAGE);
GO
ALTER TABLE calc.sap_aggregate REBUILD PARTITION = ALL WITH (DATA_COMPRESSION = PAGE);
GO
ALTER TABLE calc.sap_source_selection REBUILD PARTITION = ALL WITH (DATA_COMPRESSION = PAGE);
GO
ALTER TABLE calc.raw_tb_enriched REBUILD PARTITION = ALL WITH (DATA_COMPRESSION = PAGE);
GO
ALTER TABLE calc.raw_tb_enriched_pc REBUILD PARTITION = ALL WITH (DATA_COMPRESSION = PAGE);
GO
