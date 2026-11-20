# WF-6A SQL-level smoke test for `mis.usp_wf6a_prepare_tb_current_month_payload` (R__20) and
# `mis.usp_wf6a_prepare_pl_payload`/`_bs_payload` (R__21) -- requires SQL Server; not part of the
# offline pytest suite. Read-only: calls NEW, additive procedures against an EXISTING,
# already-terminal WF-2 run; touches no WF-1..WF-5 row.
param(
    [string]$Repo = 'C:\Medreich-Replica\Medreich-MIS-Dev\repo',
    [string]$Wf2RunId = ''
)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $Repo 'sql\tools\MisSqlClient.psm1') -Force

$conn = New-MisConnection -ApplicationName 'MIS-WF6A-Smoke' -SecretsFile (Join-Path $Repo 'secrets\mis_dev_app.connection.txt')
try {
    if (-not $Wf2RunId) {
        $r = @(Invoke-MisQuery -Connection $conn -Sql @"
SELECT TOP 1 run_id FROM calc.wf2_result WHERE status IN ('PASS','WARN') ORDER BY created_utc DESC
"@)
        if ($r.Count -eq 0) { throw 'no terminal (PASS/WARN) WF-2 run found to test against' }
        $Wf2RunId = $r[0].run_id
    }
    Write-Output "Using WF-2 run_id: $Wf2RunId"

    $rows = @(Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf6a_prepare_tb_current_month_payload @wf2_run_id = @rid" -Parameters @{ rid = $Wf2RunId })
    # ConvertFrom-Json on a JSON ARRAY root already returns a proper Object[] as ITS OWN single
    # pipeline item in Windows PowerShell 5.1 -- wrapping it in another @() nests it one level too
    # deep ([ [386 rows] ] instead of [386 rows]), which is what produced the misleading
    # "tb_rows count: 1" seen on the first attempt at this script.
    $tbRows = $rows[0].tb_rows | ConvertFrom-Json
    $bsCount = @($tbRows | Where-Object { $_.gl_class -eq 'BS' }).Count
    $plCount = @($tbRows | Where-Object { $_.gl_class -eq 'PL' }).Count

    Write-Output "tb_rows count   : $($tbRows.Count)"
    Write-Output "BS / PL         : $bsCount / $plCount"
    Write-Output "first row       : $($tbRows[0] | ConvertTo-Json -Compress -Depth 3)"

    if ($tbRows.Count -ne 386) { throw "expected 386 rows (matches WF-1/2/3/4's own documented baseline), got $($tbRows.Count)" }
    if ($bsCount -ne 213 -or $plCount -ne 173) { throw "expected 213 BS / 173 PL, got $bsCount / $plCount" }
    foreach ($row in $tbRows) {
        $units = @($row.units)
        if ($units.Count -ne 15) { throw "GL $($row.gl): expected 15 unit entries, got $($units.Count)" }
    }

    Write-Output "PASS -- mis.usp_wf6a_prepare_tb_current_month_payload matches the known WF-1..WF-4 baseline exactly, every row carries all 15 units."

    Write-Output ""
    Write-Output "Negative check: unknown run_id must THROW (fail closed), not return an empty/partial payload"
    try {
        Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf6a_prepare_tb_current_month_payload @wf2_run_id = N'NO-SUCH-RUN-ID'" | Out-Null
        throw 'expected a THROW for an unknown run_id, but the call succeeded'
    } catch {
        $msg = Get-SqlExceptionText $_.Exception
        if ($msg -notlike '*unknown run_id*') { throw }
        Write-Output "PASS -- unknown run_id correctly THROWs: $msg"
    }

    Write-Output ""
    Write-Output "=" * 60
    Write-Output "mis.usp_wf6a_prepare_pl_payload / _bs_payload (R__21)"
    $plRows = @(Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf6a_prepare_pl_payload @wf2_run_id = @rid" -Parameters @{ rid = $Wf2RunId })
    $pl = $plRows[0].pl_rows | ConvertFrom-Json
    $plUnmapped = @($pl | Where-Object { -not $_.mapped }).Count
    Write-Output "pl_rows count   : $($pl.Count)  unmapped: $plUnmapped"
    if ($pl.Count -ne 173) { throw "expected 173 PL rows, got $($pl.Count)" }
    if ($plUnmapped -ne 0) { throw "expected 0 unmapped PL GLs (matches WF-3's own documented figure), got $plUnmapped" }

    $bsRowsR = @(Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf6a_prepare_bs_payload @wf2_run_id = @rid" -Parameters @{ rid = $Wf2RunId })
    $bs = $bsRowsR[0].bs_rows | ConvertFrom-Json
    $bsUnmapped = @($bs | Where-Object { -not $_.mapped })
    Write-Output "bs_rows count   : $($bs.Count)  unmapped: $($bsUnmapped.Count)"
    if ($bs.Count -ne 213) { throw "expected 213 BS rows, got $($bs.Count)" }
    if ($bsUnmapped.Count -ne 1 -or $bsUnmapped[0].gl -ne 2799998) {
        throw "expected exactly 1 unmapped BS GL (2799998, the same D-053 exclusion WF-3 already discloses), got $($bsUnmapped | ConvertTo-Json -Compress)"
    }
    Write-Output "PASS -- PL/BS payloads match the documented baseline (173/213), the one unmapped BS GL is the already-disclosed D-053 exclusion (2799998)."
} finally {
    $conn.Close()
}
