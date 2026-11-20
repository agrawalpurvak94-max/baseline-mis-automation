-- V0010: refinement of V0009 after measuring the real write + read path (DL-035).
-- A/B on the real 2026-08 data (same SQL calls, 2-3 samples per setting, ms):
--   setting                         validate     clean FBL3N   tables
--   NONE                            2.5 / 2.0    16.1 / 19.4   reference
--   ROW everywhere                  2.3 / 2.8    17.3 / 17.4   -37 %
--   PAGE everywhere                 6.8 / 6.5    23.8 / 21.9   -80 %   (validate is ~3x slower: the typed-lines tables are scanned repeatedly)
--   PAGE export dump + ROW lines    2.2 / 3.3    20.1 / 23.6   -68 %   <- chosen
-- stg.sap_export_row (the raw staged dump, 60 % of the bytes, read once by the load) keeps PAGE; the typed-lines tables that every later stage scans
-- (stg.sap_fbl3n_line, stg.sap_ke5z_line) use ROW. All other tables stay PAGE (tiny). No logic, key, column or result changes.
ALTER TABLE stg.sap_export_row REBUILD PARTITION = ALL WITH (DATA_COMPRESSION = PAGE);
GO
ALTER TABLE stg.sap_fbl3n_line REBUILD PARTITION = ALL WITH (DATA_COMPRESSION = ROW);
GO
ALTER TABLE stg.sap_ke5z_line REBUILD PARTITION = ALL WITH (DATA_COMPRESSION = ROW);
GO
