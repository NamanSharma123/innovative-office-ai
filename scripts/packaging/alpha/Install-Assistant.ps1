# Adds an optional offline writing assistant model (Standard or Lite: the pack holds one) to an installed copy. No download, no administrator rights.
# The application runs it only if every file is exactly the published one, so a damaged copy is refused.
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
# The runtime that runs the model needs Microsoft's C++ libraries, which this add-on does not carry.
$missing = @('vcruntime140.dll', 'vcruntime140_1.dll', 'msvcp140.dll' |
    Where-Object { -not (Test-Path -LiteralPath (Join-Path $env:SystemRoot "System32\$_")) })
if ($missing) {
    throw "Install the Microsoft Visual C++ Redistributable (x64) first. Missing: $($missing -join ', '). Nothing was changed."
}
# The pack holds one model folder: "assistant-models" (Standard) or "assistant-models-lite" (Lite).
$packs = @('assistant-models', 'assistant-models-lite' | Where-Object { Test-Path -LiteralPath (Join-Path $PSScriptRoot $_) })
if ($packs.Count -ne 1) { throw 'This add-on must hold exactly one model folder. Nothing was changed.' }
$pack = $packs[0]
$destination = Join-Path $Target "app\_internal\$pack"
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
try {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $pack) -Destination $incoming -Recurse
    $listed = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($line in Get-Content -LiteralPath (Join-Path $PSScriptRoot 'SHA256SUMS.txt')) {
        if (-not $line) { continue }
        $hash, $name = $line -split '  ', 2
        $file = Join-Path $incoming $name
        if (-not (Test-Path -LiteralPath $file) -or (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $hash) {
            throw "The add-on is incomplete or damaged ($name). Nothing was changed."
        }
        $null = $listed.Add($name.Replace('/', '\'))
    }
    if (-not $listed.Count) { throw 'The list of files is empty. Nothing was changed.' }
    # A file the list does not name (for example a planted library) also stops the install.
    $root = (Get-Item -LiteralPath $incoming).FullName.TrimEnd('\')
    foreach ($file in [IO.Directory]::EnumerateFiles($root, '*', [IO.SearchOption]::AllDirectories)) {
        $relative = $file.Substring($root.Length + 1)
        if (-not $listed.Contains($relative)) { throw "Unlisted file in the add-on ($relative). Nothing was changed." }
    }
} catch {
    if (Test-Path -LiteralPath $incoming) { Remove-Item -LiteralPath $incoming -Recurse -Force }
    throw
}
if (Test-Path -LiteralPath $destination) { Remove-Item -LiteralPath $destination -Recurse -Force }
Rename-Item -LiteralPath $incoming -NewName (Split-Path -Leaf $destination)
Write-Log "Writing assistant ($pack) added to $Target"
