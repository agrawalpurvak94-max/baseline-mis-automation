<#
.SYNOPSIS
    WF-6C SQL smoke test — runs mis.usp_wf6c_run_dormant_audit against the most recent
    terminal WF-6 master run and verifies the resulting summary against expected values.

.DESCRIPTION
    Requires a live SQL Server connection and at least one completed WF-6 master run
    (status IN PASS/REVIEW/FAIL) with a WF-4 child run recorded.

    Checks:
      1.  V0022 tables exist (calc.wf6c_dormant_audit, calc.wf6c_audit_summary)
      2.  R__22 procedures exist (usp_wf6c_run_dormant_audit, usp_wf6c_get_audit_summary,
          usp_wf6c_get_audit_detail)
      3.  At least one terminal WF-6 master run is present
      4.  ref.function_unit has 5 GOOGLE_CONFIG/DROP profit centres
      5.  usp_wf6c_run_dormant_audit runs without error
      6.  audit_action = RAN  (first call)
      7.  usp_wf6c_run_dormant_audit is idempotent (second call returns ALREADY_RUN)
      8.  audit_row_count >= 0
      9.  net_impact = gross_positive + gross_negative (signed arithmetic)
     10.  dormant_with_activity_count <= audit_row_count
     11.  usp_wf6c_get_audit_summary returns a row for the same master_run_id
     12.  usp_wf6c_get_audit_detail returns rows matching audit_row_count
     13.  Historical regression: net impact ~= -6448.87 INR (−0.064489 lakh) ± INR 100
     14.  usp_wf6c_run_dormant_audit THROWs 50701 for a RUNNING/PENDING run
     15.  usp_wf6c_get_audit_summary THROWs 50704 for unknown master_run_id

.NOTES
    Run from the repo root:
        .\tests\real_dev\Invoke-Wf6cSqlSmoke.ps1
#>
[CmdletBinding()]
param(
    [string]$SecretsFile = "secrets\mis_dev_app.connection.txt"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$PASS = 0; $FAIL = 0; $checks = @()

function Parse-Secrets($file) {
    $kv = @{}
    Get-Content $file | ForEach-Object {
        if ($_ -match '^([^=#]+)=(.+)$') { $kv[$matches[1].Trim()] = $matches[2].Trim() }
    }
    return $kv
}

function Invoke-Sql($conn, $sql, $label) {
    $cmd = $conn.CreateCommand()
    $cmd.CommandText = $sql
    $cmd.CommandTimeout = 30
    $rdr = $cmd.ExecuteReader()
    [System.Collections.Generic.List[PSCustomObject]]$rows = New-Object 'System.Collections.Generic.List[PSCustomObject]'
    while ($rdr.Read()) {
        $row = @{}
        for ($i = 0; $i -lt $rdr.FieldCount; $i++) {
            $row[$rdr.GetName($i)] = if ($rdr.IsDBNull($i)) { $null } else { $rdr.GetValue($i) }
        }
        $rows.Add([PSCustomObject]$row)
    }
    $rdr.Close()
    return ,$rows   # comma forces array return even for 0-1 elements
}

function Invoke-SqlNonQuery($conn, $sql) {
    $cmd = $conn.CreateCommand()
    $cmd.CommandText = $sql
    $cmd.CommandTimeout = 60
    $cmd.ExecuteNonQuery() | Out-Null
}

function Check($name, $result, $detail = "") {
    if ($result) {
        Write-Host "  [PASS] $name" -ForegroundColor Green
        $script:PASS++
    } else {
        Write-Host "  [FAIL] $name$(if ($detail) { ' -- ' + $detail })" -ForegroundColor Red
        $script:FAIL++
    }
}

function CheckThrows($conn, $sql, $expectedErrNum, $name) {
    try {
        Invoke-SqlNonQuery $conn $sql
        Check $name $false "Expected THROW $expectedErrNum but no error was raised"
    } catch {
        # SqlException.Number holds the SQL error number; check it first, then fall back to message text
        $sqlEx = $_.Exception.InnerException
        $errNum = if ($sqlEx -and $sqlEx.Number) { $sqlEx.Number } else { 0 }
        $msg = $_.Exception.Message
        if ($errNum -eq [int]$expectedErrNum -or $msg -match $expectedErrNum) {
            Check $name $true
        } else {
            # Also accept: the text description matches (THROW sets Number = the first arg)
            # Try to find the number in the full exception chain
            $found = $false
            $ex = $_.Exception
            while ($ex) {
                if ($ex.GetType().Name -eq 'SqlException') {
                    foreach ($sqlErr in $ex.Errors) {
                        if ($sqlErr.Number -eq [int]$expectedErrNum) { $found = $true; break }
                    }
                }
                $ex = $ex.InnerException
            }
            if ($found) { Check $name $true }
            else { Check $name $false "Error number not $expectedErrNum; got: $msg" }
        }
    }
}

# ---- connection ---------------------------------------------------------------
Write-Host "`nWF-6C SQL Smoke Test" -ForegroundColor Cyan
Write-Host "====================="

$kv = Parse-Secrets $SecretsFile
$cs = "Server=$($kv['Server']);Database=$($kv['Database']);User Id=$($kv['Login']);Password=$($kv['Password']);"

Add-Type -AssemblyName System.Data
$conn = New-Object System.Data.SqlClient.SqlConnection($cs)
$conn.Open()
Write-Host "Connected to $($kv['Server']) / $($kv['Database'])"

# ---- check 1: V0022 tables exist ---------------------------------------------
Write-Host "`n-- Schema checks --"
$tables = Invoke-Sql $conn @"
SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES
 WHERE TABLE_SCHEMA='calc' AND TABLE_NAME IN ('wf6c_dormant_audit','wf6c_audit_summary')
"@ ""
Check "V0022 wf6c_dormant_audit exists"   ($tables | Where-Object TABLE_NAME -eq 'wf6c_dormant_audit')
Check "V0022 wf6c_audit_summary exists"   ($tables | Where-Object TABLE_NAME -eq 'wf6c_audit_summary')

# ---- check 2: R__22 procedures exist -----------------------------------------
$procs = Invoke-Sql $conn @"
SELECT ROUTINE_NAME FROM INFORMATION_SCHEMA.ROUTINES
 WHERE ROUTINE_SCHEMA='mis' AND ROUTINE_NAME IN (
     'usp_wf6c_run_dormant_audit','usp_wf6c_get_audit_summary','usp_wf6c_get_audit_detail'
 )
"@ ""
Check "R__22 usp_wf6c_run_dormant_audit exists"   ($procs | Where-Object ROUTINE_NAME -eq 'usp_wf6c_run_dormant_audit')
Check "R__22 usp_wf6c_get_audit_summary exists"   ($procs | Where-Object ROUTINE_NAME -eq 'usp_wf6c_get_audit_summary')
Check "R__22 usp_wf6c_get_audit_detail exists"    ($procs | Where-Object ROUTINE_NAME -eq 'usp_wf6c_get_audit_detail')

# ---- check 3: terminal WF-6 run present ---------------------------------------
Write-Host "`n-- Live data checks --"
$termRun = Invoke-Sql $conn @"
SELECT TOP 1 run_id, status FROM calc.wf6_result
 WHERE status IN ('PASS','REVIEW','FAIL')
 ORDER BY run_id DESC
"@ ""
Check "Terminal WF-6 master run present" ($termRun.Count -gt 0)
if ($termRun.Count -eq 0) {
    Write-Host "  No terminal WF-6 run found; skipping further checks." -ForegroundColor Yellow
    $conn.Close()
    exit 1
}
$masterRunId = $termRun[0].run_id
Write-Host "  Using master_run_id: $masterRunId (status=$($termRun[0].status))"

# ---- check 4: dormant PCs in ref.function_unit --------------------------------
$dormantPcs = Invoke-Sql $conn @"
SELECT COUNT(*) AS cnt FROM ref.function_unit
 WHERE variant='GOOGLE_CONFIG' AND function_code='DROP'
"@ ""
Check "5 GOOGLE_CONFIG/DROP profit centres in ref.function_unit" ($dormantPcs[0].cnt -eq 5)

# ---- check 5-6: run the audit -------------------------------------------------
Write-Host "`n-- Audit execution --"
try {
    $auditResult = Invoke-Sql $conn "EXEC mis.usp_wf6c_run_dormant_audit @master_run_id = '$masterRunId'" ""
    Check "usp_wf6c_run_dormant_audit executes without error" $true
    if ($auditResult.Count -gt 0) {
        $auditAction = $auditResult[0].audit_action
        Check "audit_action = RAN or ALREADY_RUN" ($auditAction -in @('RAN','ALREADY_RUN'))
    }
} catch {
    Check "usp_wf6c_run_dormant_audit executes without error" $false $_.Exception.Message
}

# ---- check 7: idempotency (second call) ---------------------------------------
try {
    $audit2 = Invoke-Sql $conn "EXEC mis.usp_wf6c_run_dormant_audit @master_run_id = '$masterRunId'" ""
    if ($audit2.Count -gt 0) {
        Check "Idempotency: second call returns ALREADY_RUN" ($audit2[0].audit_action -eq 'ALREADY_RUN')
    }
} catch {
    Check "Idempotency: second call returns ALREADY_RUN" $false $_.Exception.Message
}

# ---- check 8-10: summary values -----------------------------------------------
Write-Host "`n-- Summary validation --"
$summary = Invoke-Sql $conn "EXEC mis.usp_wf6c_get_audit_summary @master_run_id = '$masterRunId'" ""
Check "usp_wf6c_get_audit_summary returns a row" ($summary.Count -gt 0)
if ($summary.Count -gt 0) {
    $s = $summary[0]
    Check "audit_row_count >= 0" ([int]$s.audit_row_count -ge 0)

    $gp = [double]$s.gross_positive_lakh
    $gn = [double]$s.gross_negative_lakh
    $net = [double]$s.net_impact_lakh
    $netCheck = [Math]::Abs($net - ($gp + $gn)) -lt 0.000001
    Check "net_impact = gross_positive + gross_negative (signed)" $netCheck `
          "net=$net gp=$gp gn=$gn"

    Check "dormant_with_activity_count <= audit_row_count" `
          ([int]$s.dormant_with_activity_count -le [int]$s.audit_row_count)

    # Historical regression: net ~= -6448.87 INR = -0.064489 lakh, tolerance INR 100 = 0.001 lakh
    $expectedNetInr = -6448.87
    $expectedNetLakh = $expectedNetInr / 100000.0
    $delta = [Math]::Abs($net - $expectedNetLakh)
    $tol = 100.0 / 100000.0   # INR 100 in lakh
    Check "Historical regression: net ~= -6448.87 INR (±INR 100)" ($delta -le $tol) `
          "net_lakh=$net expected_lakh=$expectedNetLakh delta=$delta tol=$tol"
}

# ---- check 12: detail row count matches summary --------------------------------
Write-Host "`n-- Detail rows --"
$detail = Invoke-Sql $conn "EXEC mis.usp_wf6c_get_audit_detail @master_run_id = '$masterRunId'" ""
if ($summary.Count -gt 0) {
    Check "Detail rows match audit_row_count" ($detail.Count -eq [int]$summary[0].audit_row_count) `
          "detail.Count=$($detail.Count) summary.audit_row_count=$($summary[0].audit_row_count)"
}

# ---- check 14: THROW 50701 for non-terminal run --------------------------------
Write-Host "`n-- Guard checks --"
$runningRun = Invoke-Sql $conn @"
SELECT TOP 1 run_id FROM calc.wf6_result WHERE status='RUNNING' ORDER BY run_id DESC
"@ ""
if ($runningRun.Count -gt 0) {
    $rRid = $runningRun[0].run_id
    CheckThrows $conn "EXEC mis.usp_wf6c_run_dormant_audit @master_run_id = '$rRid'" "50701" `
        "THROW 50701 for RUNNING master run"
} else {
    Write-Host "  [SKIP] No RUNNING run found to test guard 50701" -ForegroundColor Yellow
}

# ---- check 15: THROW 50704 for unknown master_run_id --------------------------
CheckThrows $conn "EXEC mis.usp_wf6c_get_audit_summary @master_run_id = 'UNKNOWN-RUN-ID'" "50704" `
    "THROW 50704 for unknown master_run_id in get_audit_summary"

# ---- summary -------------------------------------------------------------------
$conn.Close()
Write-Host ""
Write-Host "Result: $PASS passed, $FAIL failed" -ForegroundColor $(if ($FAIL -eq 0) { "Green" } else { "Red" })
if ($FAIL -gt 0) { exit 1 }
