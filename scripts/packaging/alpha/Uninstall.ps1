# Removes the program folder that Install.ps1 created, and its shortcut. Your documents and the application's
# data folder (settings, recovery copies, logs) are NOT removed.
# Runs without any prompt. -LogFile appends the result. Exit code 0 on success, 1 on any failure.
param([string]$LogFile)
$ErrorActionPreference = 'Stop'
function Write-Log([string]$Text) {
    Write-Output $Text
    if ($LogFile) { Add-Content -LiteralPath $LogFile -Value "$(Get-Date -Format o) $Text" -Encoding UTF8 }
}
trap { Write-Log "FAILED: $_"; break }
$target = $PSScriptRoot
if (-not (Test-Path -LiteralPath (Join-Path $target '.ioai-installed'))) {
    throw 'This is not an installed copy (run the Uninstall.ps1 inside the installation folder). Nothing was removed.'
}
if (Get-Process -Name InnovativeOfficeAI -ErrorAction SilentlyContinue) { throw 'Close Innovative Office AI first.' }
$link = Join-Path ([Environment]::GetFolderPath('Programs')) 'Innovative Office AI (alpha).lnk'
if (Test-Path -LiteralPath $link) {
    $existing = (New-Object -ComObject WScript.Shell).CreateShortcut($link).TargetPath
    # Only the shortcut that points at this copy.
    if ($existing -eq (Join-Path $target 'app\InnovativeOfficeAI.exe')) { Remove-Item -LiteralPath $link }
}
# Remove only what the package contains, then the folder if nothing else is left in it.
foreach ($name in 'app', 'third_party_licenses', 'sbom.cdx.json', 'VERSION.txt', 'SHA256SUMS.txt', 'README-ALPHA.txt',
    'Install.ps1', '.ioai-installed', 'Uninstall.ps1') {
    $path = Join-Path $target $name
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
}
if (-not (Get-ChildItem -LiteralPath $target -Force)) { Remove-Item -LiteralPath $target }
Write-Log 'Uninstalled. Documents and application data were kept.'
