# WF-5 SQL-level smoke test (direct, before n8n) -- requires SQL Server; not part of the offline
# suite. Mirrors tests/real_dev/Invoke-Wf4SqlSmoke.ps1. Consumes the latest VALIDATED WF-4 output
# workbook's own "Current Month PL" tab (never the RAW TB input -- WF-5's own, documented input
# contract; CLAUDE.md Sec.8 / reconciliation R5).
param(
    [string]$Repo = 'C:\Medreich-Replica\Medreich-MIS-Dev\repo',
    [string]$Wf4Output = 'C:\Medreich-Replica\files\MedreichMIS\Output\MIS_WF4_REPORT_849f894fe5a5.xlsx',
    [string]$CellsJson = ''
)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $Repo 'sql\tools\MisSqlClient.psm1') -Force

if (-not $CellsJson) { $CellsJson = Join-Path $env:TEMP 'wf5_cmpl_cells.json' }
if (-not (Test-Path -LiteralPath $CellsJson)) {
    $py = Join-Path $env:TEMP 'wf5_extract_cells.py'
@"
import hashlib, json, pathlib, sys
import openpyxl
REF = pathlib.Path(r'$Wf4Output')
wb = openpyxl.load_workbook(str(REF), data_only=True)
ws = wb['Current Month PL']
cells = []
for ri, row in enumerate(ws.iter_rows(), start=1):
    for ci, cell in enumerate(row, start=1):
        v = cell.value
        if v is None or str(v).strip() == '':
            continue
        cells.append({'r': ri, 'c': ci, 'v': str(v)[:400]})
json.dump({'sha256': hashlib.sha256(REF.read_bytes()).hexdigest(), 'cells': cells}, open(r'$CellsJson', 'w', encoding='utf-8'))
"@ | Set-Content -Path $py -Encoding ASCII
    & python -I -B $py
    if ($LASTEXITCODE -ne 0) { throw 'cell extraction failed' }
}
$o = Get-Content $CellsJson -Raw | ConvertFrom-Json

Write-Output ("=" * 100)
Write-Output "1. RUN CREATION + mis.usp_wf5_open"
Write-Output ("=" * 100)
$conn = New-MisConnection -ApplicationName 'MIS-WF5-Smoke'
$r = Invoke-MisQuery -Connection $conn -Sql @"
DECLARE @rid nvarchar(40);
EXEC mis.usp_run_create @company_code=N'1000', @mode='TEST', @trigger_type='MANUAL',
     @period_label=N'2026-07', @run_id_out=@rid OUTPUT, @emit=0;
SELECT run_id = @rid;
"@
$runId = $r[0].run_id
Write-Output "   run_id: $runId"
$leaf = Split-Path $Wf4Output -Leaf
$r = Invoke-MisQuery -Connection $conn -Sql @"
EXEC mis.usp_wf5_open @run_id=N'$runId', @reporting_period=N'2026-07',
     @wf4_output_file=N'$leaf', @wf4_output_sha256='$($o.sha256)';
"@
if ($r[0].open_action -ne 'RUN') { throw "usp_wf5_open: unexpected open_action $($r[0].open_action)" }
Write-Output "   open_action: $($r[0].open_action)  status: $($r[0].status)"

Write-Output ""
Write-Output ("=" * 100)
Write-Output "2. STAGE CURRENT MONTH PL CELLS"
Write-Output ("=" * 100)
$sw = [Diagnostics.Stopwatch]::StartNew()
$cellsJsonCompact = ($o.cells | ConvertTo-Json -Compress -Depth 4)
$cmd = $conn.CreateCommand()
$cmd.CommandText = "EXEC mis.usp_wf5_stage_cmpl_cells @run_id=@rid, @cells_json=@cj, @validation_ok=1;"
$cmd.CommandTimeout = 300
[void]$cmd.Parameters.AddWithValue('@rid', $runId)
[void]$cmd.Parameters.AddWithValue('@cj', $cellsJsonCompact)
$cmd.ExecuteNonQuery() | Out-Null
$sw.Stop()
$staged = (Invoke-MisQuery -Connection $conn -Sql "SELECT n = COUNT(*) FROM stg.wf5_cmpl_cell WHERE run_id = N'$runId'")[0]
Write-Output ("   staged {0} cells in {1:N1}s" -f $staged.n, $sw.Elapsed.TotalSeconds)

Write-Output ""
Write-Output ("=" * 100)
Write-Output "3. BUILD LINES / PARTITION / OS+PL / PIVOT CHECK / RECONCILE / REVIEW / FINISH"
Write-Output ("=" * 100)
[void](Invoke-MisNonQuery -Connection $conn -Sql @"
EXEC mis.usp_wf5_build_lines @run_id=N'$runId';
EXEC mis.usp_wf5_build_partition @run_id=N'$runId';
EXEC mis.usp_wf5_build_os_pl @run_id=N'$runId';
EXEC mis.usp_wf5_check_pivot @run_id=N'$runId';
EXEC mis.usp_wf5_reconcile @run_id=N'$runId', @wf4_output_unmodified=1;
EXEC mis.usp_wf5_build_review @run_id=N'$runId';
"@ -TimeoutSec 300)

Write-Output ""
Write-Output ("=" * 100)
Write-Output "3b. BUILD + PUBLISH THE OUTPUT WORKBOOK (via the live builder + File Service)"
Write-Output ("=" * 100)
$payloadRow = (Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf5_prepare_workbook_payload @run_id=N'$runId';")[0]
$cfgPath = Join-Path $Repo 'services\mis_workbook_builder\wf5_report_config.json'
$wbbKey = Get-Content 'C:\Medreich-Replica\secrets\mis_wbb_api_key.txt'
$fasKey = Get-Content 'C:\Medreich-Replica\secrets\mis_fas_api_key.txt'

$py = Join-Path $env:TEMP 'wf5_reshape_and_build.py'
@"
import json, hashlib, ssl, urllib.request
cfg = json.load(open(r'$cfgPath', encoding='utf-8'))
row = json.loads(r'''$($payloadRow | ConvertTo-Json -Compress -Depth 10)''')
cmpl_rows_raw = json.loads(row['cmpl_rows'])
cmpl_rows = []
for r in cmpl_rows_raw:
    units = {u['profit_centre']: u['amount_lakh'] for u in (r.get('units') or [])}
    r2 = dict(r); r2['units'] = units
    cmpl_rows.append(r2)
unit_order = [u['code'] for u in json.loads(row['unit_order'])]
plant_cols_raw = json.loads(row['plant_cols'])
plant_cols = []
for c in plant_cols_raw:
    pcs = [p['profit_centre'] for p in (c.get('profit_centres') or [])]
    plant_cols.append({'code': c['code'], 'label': c['label'], 'group': c['group'], 'profit_centres': pcs, 'poc_validated': bool(c['poc_validated'])})
code_to_label = {c['code']: c['label'] for c in plant_cols}

def reshape_rows(raw):
    out = []
    for r in raw:
        values = {code_to_label[res['plant_column_code']]: res['amount_lakh'] for res in (r.get('results') or []) if res['plant_column_code'] in code_to_label}
        na = (r['kind'] == 'na') or bool(r.get('total_is_na'))
        out.append({'key': r['line_key'], 'label': r['label'], 'row_type': 'X', 'values': values, 'total': r.get('total_lakh'), 'na': na, 'ref_key': r.get('os_key')})
    return out

os_rows = reshape_rows(json.loads(row['os_rows']))
pl_rows = reshape_rows(json.loads(row['pl_rows']))
review_header = ['Control ID','Category','Report','Plant','Line','GL','Automation amount (INR L)','Client amount (INR L)','Variance','Source classification','Explanation','Action required','POC status']
review_rows_raw = json.loads(row['review_rows'])
review_rows = [[r.get(k) for k in ('control_id','category','report','plant','line','gl','auto_amount','client_amount','variance','source_class','explanation','action_required','poc_status')] for r in review_rows_raw]
config_disclosure = [['status', row['status']], ['pl_fact_count', row['pl_fact_count']], ['partition_ok', bool(row['partition_ok'])], ['reconciled', bool(row['reconciled'])]]

payload = {'cmpl_rows': cmpl_rows, 'unit_order': unit_order, 'plant_cols': plant_cols, 'cfg': cfg,
           'review_header': review_header, 'review_rows': review_rows, 'config_disclosure': config_disclosure,
           'os_rows': os_rows, 'pl_rows': pl_rows}

ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
req = urllib.request.Request('https://127.0.0.1:18444/v1/phases/mis_wf5_reporting/build', data=json.dumps(payload).encode(),
                              headers={'X-API-Key': '$wbbKey', 'Content-Type': 'application/json'}, method='POST')
with urllib.request.urlopen(req, context=ctx, timeout=120) as resp:
    data = resp.read()
    sha = resp.headers['X-Workbook-Sha256']
    fname = resp.headers['X-Output-File-Name']
open(r'$($env:TEMP)\wf5_sql_driven_build.xlsx', 'wb').write(data)
assert hashlib.sha256(data).hexdigest() == sha
print('BUILD_OK', fname, sha, len(data))

req2 = urllib.request.Request(f'https://127.0.0.1:18443/files/output/{fname}', data=data,
                               headers={'X-API-Key': '$fasKey'}, method='PUT')
with urllib.request.urlopen(req2, context=ctx, timeout=60) as resp2:
    pub = json.loads(resp2.read())
assert pub['sha256'] == sha and pub['size'] == len(data)
print('PUBLISH_OK', pub['name'], pub['sha256'], pub['size'])
"@ | Set-Content -Path $py -Encoding UTF8
$out = & python -I -B $py
if ($LASTEXITCODE -ne 0) { throw "build/publish failed: $out" }
Write-Output $out
$buildOk = $out | Select-String '^BUILD_OK '
$publishOk = $out | Select-String '^PUBLISH_OK '
$outFileName = ($buildOk -split ' ')[1]
$outSha = ($buildOk -split ' ')[2]
$outBytes = ($buildOk -split ' ')[3]

Write-Output ""
Write-Output ("=" * 100)
Write-Output "3c. RECORD PUBLICATION + FINISH"
Write-Output ("=" * 100)
[void](Invoke-MisNonQuery -Connection $conn -Sql @"
EXEC mis.usp_wf5_record_publication @run_id=N'$runId', @output_file_name=N'$outFileName', @output_sha256='$outSha', @output_bytes=$outBytes, @verified_match=1;
"@)
$fin = Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf5_finish @run_id=N'$runId';"
$fin[0] | Format-List * | Out-String | Write-Output

Write-Output ""
Write-Output ("=" * 100)
Write-Output "4. INDEPENDENT SQL VERIFICATION"
Write-Output ("=" * 100)
$res = (Invoke-MisQuery -Connection $conn -Sql "SELECT * FROM calc.wf5_result WHERE run_id = N'$runId'")[0]
$res | Format-List * | Out-String | Write-Output

Write-Output "Reconciliation checks:"
Invoke-MisQuery -Connection $conn -Sql "SELECT control_id, check_name, lhs, rhs, diff, ok, hard_fail FROM calc.wf5_reconciliation WHERE run_id = N'$runId' ORDER BY control_id" | Format-Table -AutoSize | Out-String | Write-Output

Write-Output "Partition check (any profit centre not covered exactly once?):"
Invoke-MisQuery -Connection $conn -Sql "SELECT profit_centre, column_count FROM calc.wf5_partition_check WHERE run_id = N'$runId' AND column_count <> 1" | Format-Table -AutoSize | Out-String | Write-Output

Write-Output "Exports line by plant column:"
Invoke-MisQuery -Connection $conn -Sql @"
SELECT r.plant_column_code, pcc.label, r.amount_lakh
FROM calc.wf5_os_result r JOIN ref.wf5_plant_column pcc ON pcc.plant_column_code = r.plant_column_code
WHERE r.run_id = N'$runId' AND r.line_key = 'exports'
ORDER BY pcc.display_order
"@ | Format-Table -AutoSize | Out-String | Write-Output

Write-Output "Review row count by category:"
Invoke-MisQuery -Connection $conn -Sql "SELECT category, n = COUNT(*) FROM calc.wf5_review WHERE run_id = N'$runId' GROUP BY category ORDER BY category" | Format-Table -AutoSize | Out-String | Write-Output

Write-Output ""
Write-Output "5. IDEMPOTENCY: re-open the now-terminal run"
$reopen = Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf5_open @run_id=N'$runId', @reporting_period=N'2026-07';"
Write-Output "   open_action: $($reopen[0].open_action)  status: $($reopen[0].status)"
if ($reopen[0].open_action -ne 'ALREADY_COMPLETED') { throw 'idempotency check failed: expected ALREADY_COMPLETED' }

Write-Output ""
Write-Output "run_id=$runId"
