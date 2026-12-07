# Adds the optional English-Hindi translation files to an installed copy. No download, no administrator rights.
# The application loads a model only if every file is exactly the published one, so a damaged copy is refused.
#   -Target   the folder the application was installed into
#   -LogFile  append what happened to this file
# Exit code 0 on success, 1 on any failure.
param(
    [string]$Target = (Join-Path $env:LOCALAPPDATA 'Programs\InnovativeOfficeAI-alpha'),
    [string]$LogFile
)
$ErrorActionPreference = 'Stop'
function Write-Log([string]$Text) {
    Write-Output $Text
    if ($LogFile) { Add-Content -LiteralPath $LogFile -Value "$(Get-Date -Format o) $Text" -Encoding UTF8 }
}
trap { Write-Log "FAILED: $_"; break }

if (-not (Test-Path -LiteralPath (Join-Path $Target '.ioai-installed'))) { throw "No installed copy here: $Target" }
if (Get-Process -Name InnovativeOfficeAI -ErrorAction SilentlyContinue) { throw 'Close Innovative Office AI first.' }
$destination = Join-Path $Target 'app\_internal\translation-models'
# A folder that is a link or junction is not touched: deleting through it would delete the files it points to.
function Test-Link([string]$Path) {
    (Test-Path -LiteralPath $Path) -and ((Get-Item -LiteralPath $Path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)
}
$incoming = "$destination.new"
foreach ($folder in $destination, $incoming) {
    if (Test-Link $folder) { throw "Remove this link first, then run again: $folder" }
}

# Copy beside the old files, check every file, and only then replace what is there.
if (Test-Path -LiteralPath $incoming) { Remove-Item -LiteralPath $incoming -Recurse -Force }
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'translation-models') -Destination $incoming -Recurse
$checked = 0
foreach ($line in Get-Content -LiteralPath (Join-Path $PSScriptRoot 'SHA256SUMS.txt')) {
    if (-not $line) { continue }
    $hash, $name = $line -split '  ', 2
    $file = Join-Path $incoming $name
    if (-not (Test-Path -LiteralPath $file) -or (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $hash) {
        Remove-Item -LiteralPath $incoming -Recurse -Force
        throw "The add-on is incomplete or damaged ($name). Nothing was changed."
    }
    $checked++
}
if (-not $checked) { throw 'The list of files is empty. Nothing was changed.' }
if (Test-Path -LiteralPath $destination) { Remove-Item -LiteralPath $destination -Recurse -Force }
Rename-Item -LiteralPath $incoming -NewName (Split-Path -Leaf $destination)
Write-Log "Translation files added to $Target"
