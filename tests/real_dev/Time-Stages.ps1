<#
Times the scan-heavy WF-0.1 stages on one real-data run (n times each, as mis_dev_app): mis.usp_wf01_validate and mis.usp_wf01_aggregate. Used to A/B a storage setting
(data compression) on the SAME run and data. Optionally rebuilds stg.sap_fbl3n_line with -Compression NONE|ROW|PAGE first (a reversible, logic-free storage change).
Usage: Time-Stages.ps1 -RunId MED-MIS-... -Times 4 [-Compression NONE|ROW|PAGE]
#>
param([Parameter(Mandatory)][string]$RunId, [int]$Times = 4, [ValidateSet('', 'NONE', 'ROW', 'PAGE')][string]$Compression = '')
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path))) 'sql\tools\MisSqlClient.psm1') -Force
$c = New-MisConnection -ApplicationName 'MIS-timing'
try {
    if ($Compression) { [void](Invoke-MisQuery $c "ALTER TABLE stg.sap_fbl3n_line REBUILD PARTITION = ALL WITH (DATA_COMPRESSION = $Compression); SELECT 1 AS x" @{} -TimeoutSec 900) }
    $mb = @(Invoke-MisQuery $c "SELECT CAST(SUM(in_row_data_page_count + lob_used_page_count) * 8.0 / 1024 AS decimal(9,1)) AS mb FROM sys.dm_db_partition_stats WHERE object_id = OBJECT_ID('stg.sap_fbl3n_line') AND index_id = 1" @{})[0].mb
    $cmp = @(Invoke-MisQuery $c "SELECT TOP 1 data_compression_desc AS d FROM sys.partitions WHERE object_id = OBJECT_ID('stg.sap_fbl3n_line') AND index_id = 1" @{})[0].d
    foreach ($p in 'usp_wf01_validate', 'usp_wf01_aggregate') {
        $ms = @(); foreach ($i in 1..$Times) { $t = [Diagnostics.Stopwatch]::StartNew(); [void](Invoke-MisQuery $c "EXEC mis.$p @run_id=@r, @emit=0; SELECT 1 AS x" @{ r = $RunId } -TimeoutSec 900); $ms += $t.ElapsedMilliseconds }
        "{0,-10} fbl3n_line={1} ({2} MB)  {3,-20} samples(ms)={4}  median={5}" -f $cmp, $cmp, $mb, $p, ($ms -join ','), ($ms | Sort-Object)[[int][math]::Floor($ms.Count / 2)]
    }
} finally { $c.Dispose() }
