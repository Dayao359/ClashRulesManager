[CmdletBinding()]
param([string]$Mihomo)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$manage = Join-Path $root 'backend\manage.py'
$testDir = Join-Path $root '.tmp\v2'
New-Item -ItemType Directory -Force -Path $testDir | Out-Null
$variables = @{
    TEMP = $testDir
    TMP = $testDir
    TMPDIR = $testDir
    PYTHONUTF8 = '1'
    PYTHONDONTWRITEBYTECODE = '1'
    DJANGO_SETTINGS_MODULE = 'config.v2'
    CRM_MIHOMO = $(if ($Mihomo) { (Resolve-Path -LiteralPath $Mihomo).Path } else { $null })
}
$old = @{}
try {
    foreach ($key in $variables.Keys) {
        $old[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, $variables[$key], 'Process')
    }
    & $python $manage test dispatch.tests --noinput
    if ($LASTEXITCODE) { throw 'V2 tests failed.' }
} finally {
    foreach ($key in $old.Keys) {
        if ($null -eq $old[$key]) {
            Remove-Item -LiteralPath "Env:\$key" -ErrorAction SilentlyContinue
        } else {
            [Environment]::SetEnvironmentVariable($key, $old[$key], 'Process')
        }
    }
}
