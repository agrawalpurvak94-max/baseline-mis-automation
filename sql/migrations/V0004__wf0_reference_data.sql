-- V0004: WF-0 reference data (tables + seed). Every value is transcribed from the approved sources; nothing is invented.
--   profit centres  : config/project-config.json -> raw_tb_structure.unit_columns_order (WF0-BR-4, CLIENT CONFIRMED 2026-09-18)
--   KE5Z GL master  : config/wf0-raw-tb-config.json -> ke5z_gl_list.gls (WF0-BR-1/1c, CLIENT CONFIRMED; 14 GLs; 7401000 is FBL3N, D-094)
--   header aliases  : phase1/wf0_logic.py FBL3N_/KE5Z_REQUIRED_/OPTIONAL_HEADERS
--   tolerance       : INR 100 (WF0-BR-7 CLIENT CONFIRMED 2026-09-18; DL-001 owner decision 2026-10-21)
--   workflow steps  : docs/design/04 section 2 order

CREATE TABLE ref.approved_profit_centre (
    version_id   int         NOT NULL CONSTRAINT FK_apc_version REFERENCES ref.ref_version (version_id),
    position_no  tinyint     NOT NULL,
    code         varchar(10) NOT NULL,
    CONSTRAINT PK_approved_profit_centre PRIMARY KEY (version_id, code),
    CONSTRAINT UQ_approved_profit_centre_pos UNIQUE (version_id, position_no)
);

CREATE TABLE ref.ke5z_gl_route (
    version_id int NOT NULL CONSTRAINT FK_ke5z_version REFERENCES ref.ref_version (version_id),
    gl         int NOT NULL,
    CONSTRAINT PK_ke5z_gl_route PRIMARY KEY (version_id, gl)
);

CREATE TABLE ref.sap_header_alias (
    source_code varchar(5)    NOT NULL CONSTRAINT CK_alias_source CHECK (source_code IN ('FBL3N','KE5Z')),
    field_code  varchar(20)   NOT NULL,
    field_order tinyint       NOT NULL,                -- oracle dict order (drives finding order for missing columns)
    is_required bit           NOT NULL,
    alias       nvarchar(100) NOT NULL,                -- stored already normalised (lower case, single spaces)
    CONSTRAINT PK_sap_header_alias PRIMARY KEY (source_code, field_code, alias)
);

INSERT ref.workflow_step (workflow_code, step_order, description) VALUES
 ('WF-0.1', 1, N'SAP Input Processing'), ('WF-0.2', 2, N'RAW TB Build, Reconciliation & Release'), ('WF-1', 3, N'Inputs'),
 ('WF-2', 4, N'TB Current Month'), ('WF-3', 5, N'Mapping + Currency + Budget'), ('WF-4', 6, N'Consolidated MIS Reporting'),
 ('WF-5', 7, N'Plant-Level MIS'), ('WF-6', 8, N'Master Orchestrator');

INSERT ref.ref_version (ref_type, version_no, source, approved_by, approved_on, is_active) VALUES
 ('approved_profit_centre', 1, N'config/project-config.json raw_tb_structure.unit_columns_order (WF0-BR-4)', N'CLIENT CONFIRMED 2026-09-18', '2026-09-18', 1),
 ('ke5z_gl_route', 1, N'config/wf0-raw-tb-config.json ke5z_gl_list.gls (WF0-BR-1, WF0-BR-1c / D-094)', N'CLIENT CONFIRMED 2026-09-18 (final 2026-09-27)', '2026-09-27', 1);

INSERT ref.approved_profit_centre (version_id, position_no, code)
SELECT v.version_id, x.n, x.code FROM ref.ref_version v CROSS JOIN (VALUES
 (1,'1410'),(2,'1120'),(3,'1130'),(4,'1150'),(5,'1460'),(6,'1700'),(7,'1715'),(8,'1799'),(9,'1000'),(10,'1010'),(11,'1900'),(12,'1910'),(13,'1170'),(14,'1180'),(15,'1510')) x(n, code)
WHERE v.ref_type = 'approved_profit_centre' AND v.version_no = 1;

INSERT ref.ke5z_gl_route (version_id, gl)
SELECT v.version_id, x.gl FROM ref.ref_version v CROSS JOIN (VALUES
 (7101100),(7101200),(7102100),(7102400),(7103100),(7103500),(7104100),(7105100),(7107100),(7108100),(7108700),(7109100),(7109500),(7409000)) x(gl)
WHERE v.ref_type = 'ke5z_gl_route' AND v.version_no = 1;

INSERT ref.sap_header_alias (source_code, field_code, field_order, is_required, alias) VALUES
 ('FBL3N','gl',1,1,N'g/l acct'),
 ('FBL3N','profit_centre',2,1,N'profit ctr'),
 ('FBL3N','amount_local',3,1,N'amount in local crcy'),
 ('FBL3N','posting_date',4,1,N'pstng date'),
 ('FBL3N','company_code',5,0,N'cocd'),('FBL3N','company_code',5,0,N'company code'),('FBL3N','company_code',5,0,N'comp.code'),('FBL3N','company_code',5,0,N'co code'),('FBL3N','company_code',5,0,N'compcode'),
 ('KE5Z','gl',1,1,N'account'),
 ('KE5Z','profit_centre',2,1,N'profit ctr'),
 ('KE5Z','amount_pclc',3,1,N'in pclc'),
 ('KE5Z','company_code',4,0,N'cocd'),('KE5Z','company_code',4,0,N'company code'),('KE5Z','company_code',4,0,N'comp.code'),('KE5Z','company_code',4,0,N'co code'),('KE5Z','company_code',4,0,N'compcode'),
 ('KE5Z','posting_period',5,0,N'posting period'),('KE5Z','posting_period',5,0,N'period'),('KE5Z','posting_period',5,0,N'fiscal period'),('KE5Z','posting_period',5,0,N'per.');

INSERT ref.tolerance_policy (scope, value, unit, comparison, basis, effective_from, approved_by, approved_on, source, is_active) VALUES
 ('ALL', 100, 'INR', 'ABS(diff) <= value passes', 'EXACT_UNROUNDED', '2026-10-21',
  N'Project owner (DL-001); named Finance approver still to be recorded', '2026-10-21', N'WF0-BR-7 client confirmed 2026-09-18; DL-001 owner decision 2026-10-21', 1);

INSERT ref.parameter (param_name, param_value, source, approved_by, note) VALUES
 ('company_code', N'1000', N'config/wf0-raw-tb-config.json company_code', N'CLIENT CONFIRMED 2026-09-18', NULL),
 ('monetary_round_decimals', N'3', N'config/wf0-raw-tb-config.json monetary_precision.decimals (D-091)', N'DESIGN DECISION D-091', N'rounding applies at the aggregation/output boundary only, never before a tolerance comparison'),
 ('gl_key_min', N'1000000', N'phase1/wf0_logic.py _GL_KEY_MIN', N'DESIGN DECISION (reuses validate_raw_tb plausibility bound)', NULL),
 ('gl_key_max', N'9999999', N'phase1/wf0_logic.py _GL_KEY_MAX', N'DESIGN DECISION (reuses validate_raw_tb plausibility bound)', NULL),
 ('nature_mismatch_severity', NULL, N'OQ-D1-1 / Q-004 (open)', NULL, N'UNSET until answered: PRODUCTION-mode WF-0.2 refuses to run while unset; TEST mode records the mismatch as INFO and continues (oracle behaviour)');
