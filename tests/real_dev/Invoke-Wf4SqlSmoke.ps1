# WF-4 SQL-level smoke test (direct, before n8n) -- requires SQL Server; not part of the offline
# suite. Mirrors tests/real_dev/Invoke-Wf3SqlSmoke.ps1.
param(
    [string]$Repo = 'C:\Medreich-Replica\Medreich-MIS-Dev\repo',
    [string]$Workbook = 'C:\Medreich-Replica\Medreich-MIS-Dev\Input\Raw TB 2.xlsx',
    [string]$CellsJson = '',
    [ValidateSet('SAP_EXPORT', 'CLIENT_WORKBOOK', 'REFERENCE_WORKBOOK', 'FIXTURE')]
    [string]$SourceKind = 'CLIENT_WORKBOOK'
)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $Repo 'sql\tools\MisSqlClient.psm1') -Force

if (-not $CellsJson) { $CellsJson = Join-Path $env:TEMP 'wf4_cells.json' }
if (-not (Test-Path -LiteralPath $CellsJson)) {
    $py = Join-Path $env:TEMP 'wf4_extract_cells.py'
@"
import hashlib, json, pathlib, sys
sys.path.insert(0, r'$($Repo)\services\mis_workbook_builder')
import mis_wf1_inputs as wf1
REF = pathlib.Path(r'$Workbook')
raw, bud, tabs = wf1.read_source_matrices(str(REF))
cells = []
for src, m, maxc in (('RAW_TB', raw, 29), ('BUDGET', bud, 19)):
    for ri, row in enumerate(m, start=1):
        for ci, v in enumerate(row[:maxc], start=1):
            if v is None or str(v).strip() == '':
                continue
            cells.append({'s': src, 'r': ri, 'c': ci, 'v': str(v)[:400]})
json.dump({'sha256': hashlib.sha256(REF.read_bytes()).hexdigest(), 'cells': cells}, open(r'$CellsJson', 'w', encoding='utf-8'))
"@ | Set-Content -Path $py -Encoding ASCII
    & python -I -B $py
    if ($LASTEXITCODE -ne 0) { throw 'cell extraction failed' }
}
$o = Get-Content $CellsJson -Raw | ConvertFrom-Json

Write-Output ("=" * 100)
Write-Output "1. RUN CREATION + mis.usp_wf4_open"
Write-Output ("=" * 100)
$conn = New-MisConnection -ApplicationName 'MIS-WF4-Smoke'
$r = Invoke-MisQuery -Connection $conn -Sql @"
DECLARE @rid nvarchar(40);
EXEC mis.usp_run_create @company_code=N'1000', @mode='TEST', @trigger_type='MANUAL',
     @period_label=N'2026-07', @run_id_out=@rid OUTPUT, @emit=0;
SELECT run_id = @rid;
"@
$runId = $r[0].run_id
Write-Output "   run_id: $runId"
$leaf = Split-Path $Workbook -Leaf
$r = Invoke-MisQuery -Connection $conn -Sql @"
EXEC mis.usp_wf4_open @run_id=N'$runId', @reporting_period=N'2026-07',
     @source_kind='$SourceKind', @source_file=N'$leaf', @source_sha256='$($o.sha256)';
"@
if ($r[0].open_action -ne 'RUN') { throw "usp_wf4_open: unexpected open_action $($r[0].open_action)" }
Write-Output "   open_action: $($r[0].open_action)  status: $($r[0].status)"

Write-Output ""
Write-Output ("=" * 100)
Write-Output "2. STAGE CELLS (RAW_TB + BUDGET)"
Write-Output ("=" * 100)
$sw = [Diagnostics.Stopwatch]::StartNew()
$cellsJsonCompact = ($o.cells | ConvertTo-Json -Compress -Depth 4)
$cmd = $conn.CreateCommand()
$cmd.CommandText = "EXEC mis.usp_wf4_stage_cells @run_id=@rid, @cells_json=@cj, @validation_ok=1;"
$cmd.CommandTimeout = 300
[void]$cmd.Parameters.AddWithValue('@rid', $runId)
[void]$cmd.Parameters.AddWithValue('@cj', $cellsJsonCompact)
$cmd.ExecuteNonQuery() | Out-Null
$sw.Stop()
$staged = (Invoke-MisQuery -Connection $conn -Sql "SELECT raw = SUM(CASE WHEN source_code='RAW_TB' THEN 1 ELSE 0 END), budget = SUM(CASE WHEN source_code='BUDGET' THEN 1 ELSE 0 END) FROM stg.wf4_cell WHERE run_id = N'$runId'")[0]
Write-Output ("   staged RAW_TB={0} BUDGET={1} cells in {2:N1}s" -f $staged.raw, $staged.budget, $sw.Elapsed.TotalSeconds)

Write-Output ""
Write-Output ("=" * 100)
Write-Output "3. BUILD LINES / FACTS / BUDGET / PL INR / PIVOT CHECK / RECONCILE / FINISH"
Write-Output ("=" * 100)
[void](Invoke-MisNonQuery -Connection $conn -Sql @"
EXEC mis.usp_wf4_build_lines @run_id=N'$runId';
EXEC mis.usp_wf4_build_facts @run_id=N'$runId';
EXEC mis.usp_wf4_ingest_budget @run_id=N'$runId';
EXEC mis.usp_wf4_build_pl_inr @run_id=N'$runId';
EXEC mis.usp_wf4_check_pivot @run_id=N'$runId';
EXEC mis.usp_wf4_reconcile @run_id=N'$runId';
"@ -TimeoutSec 300)
$fin = Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf4_finish @run_id=N'$runId';"
$fin[0] | Format-List * | Out-String | Write-Output

Write-Output ""
Write-Output ("=" * 100)
Write-Output "4. INDEPENDENT SQL VERIFICATION"
Write-Output ("=" * 100)
$res = (Invoke-MisQuery -Connection $conn -Sql "SELECT * FROM calc.wf4_result WHERE run_id = N'$runId'")[0]
$res | Format-List * | Out-String | Write-Output

Write-Output "Pivot checks (any failing?):"
Invoke-MisQuery -Connection $conn -Sql "SELECT check_name, lhs, rhs, diff, within_tolerance FROM calc.wf4_pivot_check WHERE run_id = N'$runId' AND within_tolerance = 0" | Format-Table -AutoSize | Out-String | Write-Output

Write-Output "Key PL INR lines (actual/budget/variance):"
Invoke-MisQuery -Connection $conn -Sql @"
SELECT line_key, actual_lakh, budget_lakh, variance_lakh, budget_status
FROM calc.wf4_pl_inr_result
WHERE run_id = N'$runId' AND line_key IN ('direct_sales_inr','total_sales','gross_margin','ebitda','ebit','pbt','tax','pat','net_pat')
ORDER BY line_key
"@ | Format-Table -AutoSize | Out-String | Write-Output

Write-Output ""
Write-Output "5. IDEMPOTENCY: re-open the now-terminal run"
$reopen = Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf4_open @run_id=N'$runId', @reporting_period=N'2026-07', @source_kind='$SourceKind';"
Write-Output "   open_action: $($reopen[0].open_action)  status: $($reopen[0].status)"
if ($reopen[0].open_action -ne 'ALREADY_COMPLETED') { throw 'idempotency check failed: expected ALREADY_COMPLETED' }

Write-Output ""
Write-Output "run_id=$runId"
