[CmdletBinding()]
param(
    [string]$Mihomo,
    [switch]$FiveMinutes
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$manage = Join-Path $root 'backend\manage.py'
if (-not (Test-Path -LiteralPath $python)) { throw 'Install the project dependencies first.' }
if ($FiveMinutes -and -not $Mihomo) { throw '-FiveMinutes requires -Mihomo.' }
$testDir = Join-Path $root '.tmp\tests'
New-Item -ItemType Directory -Force -Path $testDir | Out-Null
$variables = @{
    TEMP = $testDir
    TMP = $testDir
    TMPDIR = $testDir
    PYTHONUTF8 = '1'
    PYTHONDONTWRITEBYTECODE = '1'
    CRM_DATA_DIR = $testDir
    CRM_PUBLIC_URL = 'http://127.0.0.1:8765'
    CRM_MIHOMO = $(if($Mihomo) { (Resolve-Path -LiteralPath $Mihomo).Path } else { $null })
    CRM_TEST_300 = $(if($FiveMinutes) { '1' } else { $null })
}
$old = @{}
try {
    foreach ($key in $variables.Keys) {
        $old[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, $variables[$key], 'Process')
    }
    & $python $manage check
    if ($LASTEXITCODE) { throw 'Django check failed.' }
    & $python $manage makemigrations --check --dry-run
    if ($LASTEXITCODE) { throw 'Missing migrations.' }
    $tests = @('routing.tests.test_http','routing.tests.test_rules','routing.tests.test_backup','routing.tests.test_verge')
    if ($Mihomo) { $tests += 'routing.tests.test_mihomo.RealMihomoTest.test_sync' }
    if ($FiveMinutes) { $tests += 'routing.tests.test_mihomo.RealMihomoTest.test_five_minutes' }
    & $python $manage test @tests --noinput
    if ($LASTEXITCODE) { throw 'Tests failed.' }
} finally {
    foreach ($key in $old.Keys) {
        [Environment]::SetEnvironmentVariable($key, $old[$key], 'Process')
    }
}
