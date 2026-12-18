# CANARY: the "outside" server for the firewall acceptance. Run it on a SECOND machine (or VM) on the same isolated
# network, in an administrator PowerShell. It answers every request and logs who asked for what, so the log shows
# whether anything from the editor test computer reached it.
#
#   powershell -ExecutionPolicy Bypass -File Start-Canary.ps1 -Log C:\canary\canary.log        (stop with Ctrl+C)
#
# Listens on IPv4 and IPv6 (http://+:8080/). /ctl is the control URL the test uses; anything else is logged as a REQUEST.
# Windows Firewall on CANARY may ask to allow it: allow it on the isolated Private network only.
param(
    [string]$Log = (Join-Path (Get-Location) 'canary.log'),
    [string]$Prefix = 'http://+:8080/'
)
$ErrorActionPreference = 'Stop'
$listener = New-Object System.Net.HttpListener
$listener.Prefixes.Add($Prefix)
$listener.Start()
function Write-Line([string]$Text) {
    $line = "$(Get-Date -Format o) $Text"
    Write-Host $line
    Add-Content -LiteralPath $Log -Value $line -Encoding UTF8
}
Write-Line "CANARY listening on $Prefix (log $Log). Ctrl+C to stop."
try {
    while ($listener.IsListening) {
        $context = $listener.GetContext()
        $request = $context.Request
        $path = $request.Url.AbsolutePath
        $kind = if ($path -eq '/ctl') { 'control' } else { 'REQUEST' }
        Write-Line "$kind from $($request.RemoteEndPoint.Address) $($request.HttpMethod) $path agent=[$($request.UserAgent)]"
        $body = [Text.Encoding]::UTF8.GetBytes('canary')
        $context.Response.OutputStream.Write($body, 0, $body.Length)
        $context.Response.Close()
    }
} finally { $listener.Stop() }
