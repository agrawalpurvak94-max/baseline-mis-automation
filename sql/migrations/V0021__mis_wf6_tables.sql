-- V0021: WF-6 (Master Orchestrator) reference data + durable calc tables.
--
-- Source of the shape: the EXECUTED Google WF-6 ("WF-6 - Master Orchestrator", workflow id
-- uFfe6CNEK7r39KNS, M0-Baseline/snapshots/20261021T152346Z/raw_execution_payloads/
-- execution_10110__WF-6.json, n8n execution 10110) and MIS Google/phase1/wf6_logic.py /
-- config/wf6-config.json (the Google oracle/config this is ported from -- see
-- services/mis_workbook_builder/mis_wf6_orchestrator.py). Full forensic account:
-- docs/migration/phase-8-wf6-offline.md.
--
-- WF-6 is an ORCHESTRATION / CONTROL layer, not a financial engine: it never recomputes a GL
-- figure. Its SQL layer exists to answer, deterministically and auditably, one question per run:
-- did WF-1..WF-5 complete, in order, with results that are internally consistent -- and if not,
-- exactly why not.
--
-- DELIBERATE DEPARTURE FROM GOOGLE: Google's WF-6 "run_id_consistency" control scraped a run_id
-- out of a sheet range read for each child (docs/migration/phase-8-wf6-offline.md Sec.2 --
-- `WF6_EXECUTION_FORENSICS.md` RC-1/RC-2: an n8n HTTP node collapsed 14 repeated `ranges` query
-- parameters to the last one, so the control found NO run_id for any child and reported a false
-- "MISMATCH" against a run that was actually fully consistent). On-prem, every child workflow
-- (WF-1..WF-5) already mints and stores its OWN run_id as a real SQL column in its own
-- calc.wfN_result row (CLAUDE.md Sec.5.1-5.5) -- there is nothing to scrape. mis.usp_wf6_record_child
-- (R__18) re-queries the CHILD'S OWN calc.wfN_result row by the run_id the child itself returned,
-- and REFUSES to record it if that row does not exist or its own status disagrees -- a structural,
-- FK-backed verification, not a sheet read. This class of defect cannot recur here by construction.
--
-- WF-6 does NOT modify WF-1..WF-5: it calls them unchanged (CLAUDE.md root-level isolation rule,
-- "do not unnecessarily alter validated WF-1 through WF-5 procedures or their independent run
-- records"). The ONE piece of existing shared state it writes into a child's row is
-- run.run.parent_run_id (present since V0002, always NULL until now) via the new, generic
-- mis.usp_run_set_parent (R__03) -- lineage metadata, never a child's own business/result data.
--
-- Tables live in ref/calc per the project rule; the mis schema holds only usp_/fn_ objects.

-- ---- reference: the disclosed-item catalog (never applied, never silently resolved) -----------
--      the SQL equivalent of Google's config/wf6-config.json "disclosed_poc_items" -- every item
--      that is known, documented, and MUST appear as a REVIEW reason on every run touching it.
--      Hand-maintained (small, business-decision-driven; a generator would be overkill for this
--      row count), unlike the generated ref.wf5_* tables.
CREATE TABLE ref.wf6_disclosed_item (
    item_key                   varchar(40)   NOT NULL CONSTRAINT PK_ref_wf6_disclosed_item PRIMARY KEY,
    workflow_code              varchar(12)   NULL CONSTRAINT FK_wf6_disclosed_wf REFERENCES ref.workflow_step (workflow_code),
    category                   varchar(40)   NOT NULL,
    description                nvarchar(400) NOT NULL,
    future_production_source   nvarchar(200) NULL,
    owner_ref                  nvarchar(200) NULL,   -- OQ id / decision-log id / CLAUDE.md section this traces to
    active                     bit           NOT NULL CONSTRAINT DF_wf6_disclosed_active DEFAULT 1
);

-- ---- calc: one row per WF-6 run (the master run row; run_id is this run's OWN id, minted by
--      mis.usp_run_create with no parent -- WF-6 sits at the top of the lineage, never a child) ---
CREATE TABLE calc.wf6_result (
    run_id                     nvarchar(40)  NOT NULL CONSTRAINT PK_calc_wf6_result PRIMARY KEY
                                              CONSTRAINT FK_wf6_result_run REFERENCES run.run (run_id),
    reporting_period           nvarchar(40)  NOT NULL,
    company_code               nvarchar(10)  NOT NULL,
    started_utc                datetime2(3)  NOT NULL CONSTRAINT DF_wf6_started DEFAULT SYSUTCDATETIME(),
    finished_utc               datetime2(3)  NULL,
    status                     varchar(20)   NOT NULL CONSTRAINT CK_wf6_result_status
                                              CHECK (status IN ('RUNNING','PASS','REVIEW','FAIL')),
    chain_halted_at            varchar(12)   NULL CONSTRAINT FK_wf6_halt_wf REFERENCES ref.workflow_step (workflow_code),
    chain_completed            bit           NULL,
    automation_defect_count    int           NULL,
    review_count               int           NULL,
    failure_count              int           NULL,
    failure_reason             nvarchar(2000) NULL,
    output_file                nvarchar(260) NULL,   -- the FINAL assembled customer workbook (future increment -- see phase-8 doc Sec.7)
    output_sha256              char(64)      NULL,
    output_published           bit           NOT NULL CONSTRAINT DF_wf6_published DEFAULT 0,
    content_audit_passed       bit           NULL,
    content_audit_evidence_path nvarchar(400) NULL,
    business_validated         bit           NOT NULL CONSTRAINT DF_wf6_bv DEFAULT 0,
    audit_report_generated     bit           NOT NULL CONSTRAINT DF_wf6_audit_gen DEFAULT 0,  -- the dormant/disputed PC audit, Sec.10 -- never before this row's status is terminal
    audit_report_path          nvarchar(400) NULL
);

-- ---- calc: one row per child workflow per master run -- the real, FK-verified child adjudication
CREATE TABLE calc.wf6_child_run (
    run_id              nvarchar(40) NOT NULL CONSTRAINT FK_wf6_child_run_master REFERENCES calc.wf6_result (run_id),
    workflow_code        varchar(12)  NOT NULL CONSTRAINT FK_wf6_child_wf REFERENCES ref.workflow_step (workflow_code),
    child_run_id          nvarchar(40) NOT NULL CONSTRAINT FK_wf6_child_run_child REFERENCES run.run (run_id),
    raw_status            varchar(30)  NOT NULL,              -- the child's own vocabulary verbatim: PASS / PASS_WITH_WARNINGS / FAIL
    verdict                varchar(10)  NOT NULL CONSTRAINT CK_wf6_child_verdict CHECK (verdict IN ('PASS','REVIEW','FAIL')),
    proceed_ok             bit          NULL,
    business_validated     bit          NULL,
    output_file            nvarchar(260) NULL,
    output_sha256          char(64)     NULL,
    sequence_no            tinyint      NOT NULL,             -- = ref.workflow_step.step_order at recording time, for ordering assertions
    recorded_utc           datetime2(3) NOT NULL CONSTRAINT DF_wf6_child_recorded DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_calc_wf6_child_run PRIMARY KEY (run_id, workflow_code),
    CONSTRAINT UQ_wf6_child_run_child_run_id UNIQUE (child_run_id)   -- a child run can belong to at most one master run
);

-- ---- calc: the cross-workflow control ledger -- one row per named control per run ---------------
CREATE TABLE calc.wf6_control (
    run_id        nvarchar(40)  NOT NULL CONSTRAINT FK_wf6_control_run REFERENCES calc.wf6_result (run_id),
    control_name   varchar(60)   NOT NULL,
    ok             bit           NOT NULL,
    detail         nvarchar(1000) NULL,
    checked_utc    datetime2(3)  NOT NULL CONSTRAINT DF_wf6_control_utc DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_calc_wf6_control PRIMARY KEY (run_id, control_name)
);

-- ---- calc: the Review Registry -- one row per active disclosure item for this run ---------------
CREATE TABLE calc.wf6_review (
    review_row_id          int IDENTITY(1,1) NOT NULL CONSTRAINT PK_calc_wf6_review PRIMARY KEY,
    run_id                  nvarchar(40)  NOT NULL CONSTRAINT FK_wf6_review_run REFERENCES calc.wf6_result (run_id),
    review_id               varchar(20)   NOT NULL,          -- WF6-REV-001, ... (stable per run, 1-based)
    item_key                 varchar(40)   NULL CONSTRAINT FK_wf6_review_item REFERENCES ref.wf6_disclosed_item (item_key),
    workflow_code            varchar(12)   NULL CONSTRAINT FK_wf6_review_wf REFERENCES ref.workflow_step (workflow_code),
    category                 varchar(40)   NOT NULL,
    description              nvarchar(400) NOT NULL,
    value                    nvarchar(100) NULL,
    source                   nvarchar(200) NULL,
    status                   varchar(10)   NOT NULL CONSTRAINT CK_wf6_review_status CHECK (status IN ('ACTIVE','RESOLVED')),
    resolution_required      bit           NOT NULL CONSTRAINT DF_wf6_review_resreq DEFAULT 1,
    CONSTRAINT UQ_calc_wf6_review_run_item UNIQUE (run_id, review_id)
);
