-- V0002: versioned reference data skeleton + run lineage core (docs/design/03 sections 1, 1a, 2).

-- ---- ref -------------------------------------------------------------------------------------------------------------------------------
CREATE TABLE ref.ref_version (
    version_id    int IDENTITY(1,1) NOT NULL CONSTRAINT PK_ref_version PRIMARY KEY,
    ref_type      varchar(40)   NOT NULL,
    version_no    int           NOT NULL,
    source        nvarchar(400) NOT NULL,
    approved_by   nvarchar(300) NOT NULL,
    approved_on   date          NULL,
    is_active     bit           NOT NULL CONSTRAINT DF_ref_version_active DEFAULT 0,
    created_utc   datetime2(3)  NOT NULL CONSTRAINT DF_ref_version_utc DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_ref_version UNIQUE (ref_type, version_no)
);
CREATE UNIQUE INDEX UX_ref_version_one_active ON ref.ref_version (ref_type) WHERE is_active = 1;

CREATE TABLE ref.parameter (
    param_name   varchar(80)   NOT NULL CONSTRAINT PK_ref_parameter PRIMARY KEY,
    param_value  nvarchar(200) NULL,
    source       nvarchar(300) NOT NULL,
    approved_by  nvarchar(300) NULL,
    note         nvarchar(500) NULL
);

CREATE TABLE ref.tolerance_policy (
    policy_id      int IDENTITY(1,1) NOT NULL CONSTRAINT PK_tolerance_policy PRIMARY KEY,
    scope          varchar(20)   NOT NULL CONSTRAINT CK_tolerance_scope CHECK (scope IN ('ALL','WF-0','WF-2','WF-4','WF-5')),
    value          decimal(19,6) NOT NULL CONSTRAINT CK_tolerance_value CHECK (value >= 0),
    unit           varchar(10)   NOT NULL CONSTRAINT CK_tolerance_unit CHECK (unit = 'INR'),
    comparison     varchar(40)   NOT NULL,
    basis          varchar(40)   NOT NULL,
    effective_from date          NOT NULL,
    approved_by    nvarchar(300) NOT NULL,
    approved_on    date          NULL,
    source         nvarchar(300) NOT NULL,
    is_active      bit           NOT NULL
);
CREATE UNIQUE INDEX UX_tolerance_policy_one_active ON ref.tolerance_policy (scope) WHERE is_active = 1;

-- ordered workflow steps (drives the step-order guard in mis.usp_run_begin_step)
CREATE TABLE ref.workflow_step (
    workflow_code varchar(12)   NOT NULL CONSTRAINT PK_workflow_step PRIMARY KEY,
    step_order    tinyint       NOT NULL CONSTRAINT UQ_workflow_step_order UNIQUE,
    description   nvarchar(120) NOT NULL
);

-- ---- run -------------------------------------------------------------------------------------------------------------------------------
CREATE TABLE run.run (
    run_id           nvarchar(40)  NOT NULL CONSTRAINT PK_run PRIMARY KEY,
    company_code     nvarchar(10)  NOT NULL,
    mode             varchar(24)   NOT NULL CONSTRAINT CK_run_mode CHECK (mode IN ('PRODUCTION','PARALLEL_VALIDATION','TEST')),
    trigger_type     varchar(20)   NOT NULL,
    state            varchar(24)   NOT NULL CONSTRAINT CK_run_state CHECK (state IN ('CREATED','IN_PROGRESS','FAILED_BUSINESS','FAILED_TECHNICAL','COMPLETED')),
    period_label     nvarchar(40)  NULL,
    fy_start         date          NULL,
    period_end       date          NULL,
    ke5z_period_from int           NULL,
    ke5z_period_to   int           NULL,
    parent_run_id    nvarchar(40)  NULL CONSTRAINT FK_run_parent REFERENCES run.run (run_id),
    n8n_execution_id nvarchar(60)  NULL,
    created_utc      datetime2(3)  NOT NULL CONSTRAINT DF_run_created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_run_period_pair CHECK ((fy_start IS NULL AND period_end IS NULL) OR (fy_start IS NOT NULL AND period_end IS NOT NULL))
);

CREATE TABLE run.run_version_pin (
    run_id     nvarchar(40) NOT NULL CONSTRAINT FK_pin_run REFERENCES run.run (run_id),
    ref_type   varchar(40)  NOT NULL,
    version_id int          NOT NULL CONSTRAINT FK_pin_version REFERENCES ref.ref_version (version_id),
    CONSTRAINT PK_run_version_pin PRIMARY KEY (run_id, ref_type)
);

CREATE TABLE run.run_step (
    run_id           nvarchar(40) NOT NULL CONSTRAINT FK_step_run REFERENCES run.run (run_id),
    workflow_code    varchar(12)  NOT NULL CONSTRAINT FK_step_wf REFERENCES ref.workflow_step (workflow_code),
    status           varchar(12)  NOT NULL CONSTRAINT CK_step_status CHECK (status IN ('RUNNING','PASS','FAIL')),
    proceed          bit          NULL,
    blocking_count   int          NULL,
    info_count       int          NULL,
    rows_in          int          NULL,
    rows_out         int          NULL,
    message          nvarchar(1000) NULL,
    n8n_execution_id nvarchar(60) NULL,
    started_utc      datetime2(3) NOT NULL,
    ended_utc        datetime2(3) NULL,
    CONSTRAINT PK_run_step PRIMARY KEY (run_id, workflow_code)
);

CREATE TABLE run.run_input_file (
    file_id        int IDENTITY(1,1) NOT NULL CONSTRAINT PK_run_input_file PRIMARY KEY,
    run_id         nvarchar(40)  NOT NULL CONSTRAINT FK_file_run REFERENCES run.run (run_id),
    logical_name   varchar(30)   NOT NULL,
    file_name      nvarchar(260) NOT NULL,
    sha256         char(64)      NOT NULL,
    bytes          bigint        NOT NULL,
    rows_in_file   int           NULL,      -- total rows the loader read from the file (header + data); asserted against staging
    storage_zone   varchar(30)   NULL,
    registered_utc datetime2(3)  NOT NULL CONSTRAINT DF_file_utc DEFAULT SYSUTCDATETIME(),
    registered_by  sysname       NOT NULL CONSTRAINT DF_file_by DEFAULT SUSER_SNAME(),
    CONSTRAINT UQ_run_input_file UNIQUE (run_id, logical_name)
);

CREATE TABLE run.run_event (
    event_id    bigint IDENTITY(1,1) NOT NULL CONSTRAINT PK_run_event PRIMARY KEY,
    run_id      nvarchar(40)   NOT NULL CONSTRAINT FK_event_run REFERENCES run.run (run_id),
    event_type  varchar(40)    NOT NULL,
    detail      nvarchar(1000) NULL,
    created_utc datetime2(3)   NOT NULL CONSTRAINT DF_event_utc DEFAULT SYSUTCDATETIME()
);
