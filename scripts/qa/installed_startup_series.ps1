<#
 The INSTALLED application, repeated cold starts of ONE new Writer document from Home. After each start the application is
 closed, so every sample is a cold start of the application and of its editor. The numbers are the application's own
 `editor_ready` log events (written by the product, no UI polling in them): total, editor, agent and document phases in
 milliseconds. Prints p50/p95/p99 and the samples; with fewer than 100 samples p99 is the maximum. ASCII only.
   -App  the application exe   -Count  number of starts (default 8)   -Evidence  folder for the result json   -Tag  run name
#>
param([Parameter(Mandatory)][string]$App, [int]$Count = 8, [Parameter(Mandatory)][string]$Evidence, [Parameter(Mandatory)][string]$Tag)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'uia_common.ps1')
New-Item -ItemType Directory -Force $Evidence | Out-Null
$log = Join-Path $env:LOCALAPPDATA 'InnovativeOfficeAI\logs\app.log'
$btn = [System.Windows.Automation.ControlType]::Button
$samples = @()
function Ready-Events { @(Get-Content $log -ErrorAction SilentlyContinue | Where-Object { $_ -match '"event":"editor_ready"' -and $_ -match '"duration_ms"' } | ForEach-Object { $_ | ConvertFrom-Json }) }
for ($i = 1; $i -le $Count; $i++) {
    if (Get-Process InnovativeOfficeAI -EA SilentlyContinue) { throw 'The application is already running: close it first.' }
    $before = (Ready-Events).Count
    Start-Process -FilePath $App
    $process = Wait-Until { Get-Process InnovativeOfficeAI -EA SilentlyContinue | Select-Object -First 1 } 'the application process' 60
    $w = Get-AppWindow $process.Id 90
    [UiaWin]::SetForegroundWindow([IntPtr]$w.Current.NativeWindowHandle) | Out-Null
    Start-Sleep 3
    Invoke-Control $w 'New document' $btn 60
    $null = Wait-Until { if ((Ready-Events).Count -gt $before) { 1 } } "editor ready ($i)" 120
    $e = (Ready-Events)[-1]
    $samples += [pscustomobject]@{ total = $e.duration_ms; editor = $e.editor_ms; agent = $e.agent_ms; document = $e.document_ms; placed = $e.placed_ms }
    Start-Sleep 2
    $null = $process.CloseMainWindow(); if (-not $process.WaitForExit(30000)) { & taskkill /PID $process.Id /T /F | Out-Null }
    Start-Sleep 3
    "{0}/{1}: total {2} ms (editor {3}, agent {4}, document {5})" -f $i, $Count, $e.duration_ms, $e.editor_ms, $e.agent_ms, $e.document_ms
}
function Pct($values, $p) { $s = @($values | Sort-Object); $s[[math]::Min($s.Count - 1, [math]::Round($p * ($s.Count - 1)))] }
$result = [ordered]@{ tag = $Tag; samples = $samples.Count; total_ms = [ordered]@{ p50 = Pct $samples.total 0.5; p95 = Pct $samples.total 0.95; p99 = Pct $samples.total 0.99; max = ($samples.total | Measure-Object -Maximum).Maximum }
    agent_ms_p50 = Pct $samples.agent 0.5; document_ms_p50 = Pct $samples.document 0.5; list = $samples; note = 'p99 is the maximum below 100 samples; the application starts cold each time, with whatever memory the computer has free' }
$result | ConvertTo-Json -Depth 5 | Set-Content (Join-Path $Evidence "startup-series-$Tag.json")
$result | ConvertTo-Json -Depth 3
