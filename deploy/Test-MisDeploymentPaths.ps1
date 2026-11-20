# Verifies the host-side file-server mapping a customer configured in .env is usable, before
# starting the MIS Docker services against it. Read-only checks except for a harmless mkdir of the
# three zone subdirectories if they don't exist yet (the File Service itself also does this on
# startup -- this script just lets a customer confirm it works BEFORE starting containers).
#
# Works the same way regardless of whether FilesRootHost is a plain local folder, a path under an
# already-mounted Windows UNC/mapped drive, or a path under an already-mounted Linux NFS/CIFS mount
# point -- Docker bind-mount syntax (and this script's own File::Exists-style checks) cannot tell
# the difference once the OS has already mounted it; mounting the share onto the Docker host OS is
# a separate, prior step this script does not perform (see docs/deployment/DEPLOYMENT_GUIDE.md §1).
#
# Usage: .\Test-MisDeploymentPaths.ps1 -FilesRootHost <path> [-CertsDir <path>]
#        [-WbbApiKeyFile <path>] [-FasApiKeyFile <path>]
# Exit code 0 = all checks passed; 1 = at least one failed (details printed per check).

param(
    [Parameter(Mandatory)][string]$FilesRootHost,
    [string]$CertsDir,
    [string]$WbbApiKeyFile,
    [string]$FasApiKeyFile
)

Set-StrictMode -Version 2
$failed = $false

function Test-Check {
    param([string]$Label, [scriptblock]$Body)
    try {
        $result = & $Body
        if ($result) {
            Write-Host "[PASS] $Label"
        } else {
            Write-Host "[FAIL] $Label"
            $script:failed = $true
        }
    } catch {
        Write-Host "[FAIL] $Label -- $($_.Exception.Message)"
        $script:failed = $true
    }
}

$rootExists = Test-Path -LiteralPath $FilesRootHost -PathType Container
Test-Check "FilesRootHost exists ($FilesRootHost)" { $rootExists }

if ($rootExists) {
    Test-Check "FilesRootHost is writable" {
        $probe = Join-Path $FilesRootHost ".mis_write_probe_$([guid]::NewGuid().ToString('N')).tmp"
        New-Item -ItemType File -Path $probe -ErrorAction Stop | Out-Null
        Remove-Item -LiteralPath $probe -Force -ErrorAction Stop
        $true
    }

    foreach ($zone in 'Input', 'Output', 'Intermediate') {
        # These three are the only zones services/mis_file_service/server.js actually implements
        # (confirmed by reading it directly in Phase B2.1) -- there is no separate Archive or Logs
        # zone in the File Service today; "Archive" is the customer's own backup process against
        # FilesRootHost (DEPLOYMENT_GUIDE.md §10), and "Logs" means `docker compose logs`, not a
        # file zone. Do not add an Archive/Logs subdirectory expectation here -- it would assert
        # support the code does not have.
        #
        # Deliberately gated on $rootExists: New-Item -Path creates missing PARENT directories
        # too, so without this gate a not-actually-mounted network share would silently pass this
        # check by creating a local directory tree instead of surfacing the real problem.
        $zoneDir = Join-Path $FilesRootHost $zone
        Test-Check "$zone directory exists or can be created" {
            if (-not (Test-Path -LiteralPath $zoneDir)) {
                New-Item -ItemType Directory -Path $zoneDir -ErrorAction Stop | Out-Null
            }
            Test-Path -LiteralPath $zoneDir -PathType Container
        }
    }
} else {
    Write-Host "[SKIP] Input/Output/Intermediate checks -- FilesRootHost does not exist, nothing to check under it"
}

if ($CertsDir) {
    Test-Check "CertsDir exists ($CertsDir)" { Test-Path -LiteralPath $CertsDir -PathType Container }
    foreach ($f in 'workbook-builder.crt', 'workbook-builder.key', 'file-service.crt', 'file-service.key') {
        Test-Check "CertsDir contains $f" { Test-Path -LiteralPath (Join-Path $CertsDir $f) -PathType Leaf }
    }
}

if ($WbbApiKeyFile) {
    Test-Check "WbbApiKeyFile exists and is non-empty" {
        (Test-Path -LiteralPath $WbbApiKeyFile -PathType Leaf) -and ((Get-Content -LiteralPath $WbbApiKeyFile -Raw).Trim().Length -gt 0)
    }
}
if ($FasApiKeyFile) {
    Test-Check "FasApiKeyFile exists and is non-empty" {
        (Test-Path -LiteralPath $FasApiKeyFile -PathType Leaf) -and ((Get-Content -LiteralPath $FasApiKeyFile -Raw).Trim().Length -gt 0)
    }
}

if ($failed) { exit 1 } else { exit 0 }
