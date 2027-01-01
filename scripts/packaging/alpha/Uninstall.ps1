# Removes the program folder that Install.ps1 created, and its shortcut. Your documents and the application's
# data folder (settings, recovery copies, logs) are NOT removed.
# Runs without any prompt. -LogFile appends the result. Exit code 0 on success, 1 on any failure.
param([string]$LogFile, [switch]$RemoveEditorProtection)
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
$title = 'Innovative Office AI (alpha)'
$preview = (Get-Content -LiteralPath (Join-Path $target '.ioai-installed') -Raw).Trim() -eq 'Innovative Office AI desktop preview'
if ($preview) { $title = 'Innovative Office AI (Preview)' }
foreach ($place in 'Programs', 'DesktopDirectory') {
    $link = Join-Path ([Environment]::GetFolderPath($place)) "$title.lnk"
    if (Test-Path -LiteralPath $link) {
        $existing = (New-Object -ComObject WScript.Shell).CreateShortcut($link).TargetPath
        # Only the shortcut that points at this copy.
        if ($existing -eq (Join-Path $target 'app\InnovativeOfficeAI.exe')) { Remove-Item -LiteralPath $link }
    }
}
# The firewall rules are shared by every copy on this computer, so they are removed only with
# -RemoveEditorProtection (Windows asks unless this PowerShell is elevated). Otherwise they stay, with a message.
$group = 'Innovative Office AI - engine network isolation'
if (-not $preview -and @(Get-NetFirewallRule -DisplayGroup $group -ErrorAction SilentlyContinue).Count -gt 0) {
    $removed = $false
    if ($RemoveEditorProtection) {
        & (Join-Path $target 'Set-EditorProtection.ps1') -Action Remove -LogFile $LogFile
        $removed = $LASTEXITCODE -eq 0
    }
    if (-not $removed) {
        Write-Log "The firewall rules were kept, so LibreOffice stays off the network. To remove them, an administrator runs:"
        Write-Log "  Get-NetFirewallRule -DisplayGroup '$group' | Remove-NetFirewallRule"
    }
}
# Remove only what the package contains, then the folder if nothing else is left in it.
foreach ($name in 'app', 'third_party_licenses', 'sbom.cdx.json', 'VERSION.txt', 'SHA256SUMS.txt', 'README-ALPHA.txt',
    'Install.ps1', '.ioai-installed', 'Uninstall.ps1', 'Set-EditorProtection.ps1', 'Install-Translation.ps1',
    'Install-Assistant.ps1') {
    $path = Join-Path $target $name
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
}
if (-not (Get-ChildItem -LiteralPath $target -Force)) { Remove-Item -LiteralPath $target }
# The entry in Windows Settings, Apps, goes last, so that a removal that stopped half-way can be started again there.
$key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$title"
if ((Test-Path -LiteralPath $key) -and (Get-ItemProperty -LiteralPath $key).InstallLocation -eq $target) {
    Remove-Item -LiteralPath $key -Recurse
}
Write-Log 'Uninstalled. Documents and application data were kept.'
