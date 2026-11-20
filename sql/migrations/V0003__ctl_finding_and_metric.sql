-- V0003: findings (oracle ValidationError shape plus run/step lineage; docs/design/03 section 5) and per-step metrics.
CREATE TABLE ctl.finding (
    finding_id     bigint IDENTITY(1,1) NOT NULL CONSTRAINT PK_finding PRIMARY KEY,
    run_id         nvarchar(40)   NOT NULL CONSTRAINT FK_finding_run REFERENCES run.run (run_id),
    workflow_code  varchar(12)    NOT NULL CONSTRAINT FK_finding_wf REFERENCES ref.workflow_step (workflow_code),
    step_code      varchar(40)    NOT NULL,
    seq            int            NOT NULL,
    code           varchar(60)    NOT NULL,
    severity       varchar(10)    NOT NULL CONSTRAINT CK_finding_sev CHECK (severity IN ('BLOCKING','WARNING','INFO')),
    source         varchar(30)    NOT NULL,
    sheet_or_table nvarchar(100)  NULL,
    row_ref        int            NULL,
    field          nvarchar(100)  NULL,
    actual_value   nvarchar(1000) NULL,
    expected_value nvarchar(1000) NULL,
    message        nvarchar(2000) NOT NULL,
    created_utc    datetime2(3)   NOT NULL CONSTRAINT DF_finding_utc DEFAULT SYSUTCDATETIME()
);
CREATE INDEX IX_finding_run ON ctl.finding (run_id, workflow_code, step_code);

CREATE TABLE ctl.step_metric (
    run_id        nvarchar(40)   NOT NULL CONSTRAINT FK_metric_run REFERENCES run.run (run_id),
    workflow_code varchar(12)    NOT NULL CONSTRAINT FK_metric_wf REFERENCES ref.workflow_step (workflow_code),
    metric        varchar(80)    NOT NULL,
    value         decimal(38,10) NOT NULL,
    CONSTRAINT PK_step_metric PRIMARY KEY (run_id, workflow_code, metric)
);
