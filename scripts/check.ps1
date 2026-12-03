# Runs every available check. Full output goes to reports\checks\<UTC>\. Exit 1 if any step fails.
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
# Temporary files, test workspaces and caches go to the development storage root when one is initialised.
. (Join-Path $PSScriptRoot 'dev\storage.ps1')
$out = Join-Path $root ("reports\checks\" + (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ'))
New-Item -ItemType Directory -Force $out | Out-Null
$py = Join-Path $root '.venv\Scripts\python.exe'
$frontend = Join-Path $root 'apps\frontend'
# A run that fills a drive leaves half-written results, so it does not start without room on both.
foreach ($folder in $env:TEMP, $root) {
    & $py (Join-Path $PSScriptRoot 'dev\dev_storage.py') preflight $folder
    if ($LASTEXITCODE -ne 0) { Write-Output 'NOT RUN: free disk space first (see dev_storage.py clean)'; exit 1 }
}
$script:failed = 0

function Invoke-Step([string]$Name, [string]$Dir, [string]$Exe, [string[]]$Arguments) {
    $log = Join-Path $out "$Name.log"
    Push-Location -LiteralPath $Dir
    $global:LASTEXITCODE = 9009
    try { & $Exe @Arguments 2>&1 | ForEach-Object { "$_" } | Out-File -LiteralPath $log -Encoding utf8 }
    catch { "$_" | Out-File -LiteralPath $log -Encoding utf8 -Append }
    $code = $global:LASTEXITCODE
    Pop-Location
    if ($code -eq 0) { $state = 'PASS' } else { $state = 'FAIL'; $script:failed++ }
    $line = "$state $Name (exit $code)"
    $line | Out-File -LiteralPath (Join-Path $out 'summary.txt') -Encoding utf8 -Append
    Write-Output $line
    if ($code -ne 0) { Get-Content -LiteralPath $log -Tail 25 }
}

Invoke-Step 'ruff' $root $py @('-m', 'ruff', 'check', '.')
Invoke-Step 'mypy' $root $py @('-m', 'mypy')
Invoke-Step 'eslint' $frontend 'npm.cmd' @('run', '--silent', 'lint')
Invoke-Step 'vitest' $frontend 'npm.cmd' @('run', '--silent', 'test', '--', '--coverage', "--coverage.reportsDirectory=$out\frontend-coverage")
Invoke-Step 'frontend-build' $frontend 'npm.cmd' @('run', '--silent', 'build')
# pytest runs after the build so that built assets are inspected.
$env:COVERAGE_FILE = Join-Path $out '.coverage'
$env:IOAI_E2E_REPORT_DIR = Join-Path $out 'browser'
# The native tests open the real desktop window briefly and operate its file dialog.
$env:IOAI_NATIVE_REPORT_DIR = Join-Path $out 'native'
Invoke-Step 'pytest' $root $py @('-m', 'pytest', '-p', 'no:cacheprovider', '--cov', "--cov-report=term-missing", "--cov-report=xml:$out\coverage.xml", "--junitxml=$out\junit.xml")
Invoke-Step 'secret-pattern-scan' $root $py @('-I', 'scripts\diagnostics\secret_scan.py')

Write-Output "evidence: $out"
if ($script:failed) { Write-Output "$($script:failed) step(s) failed"; exit 1 }
exit 0
