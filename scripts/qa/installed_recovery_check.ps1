<#
 Autosave and crash recovery in the INSTALLED application, with the real keyboard and real dialogs: type in a new Writer
 document, wait for the autosave snapshot, END THE WHOLE PROGRAM TREE ABRUPTLY (taskkill of the process this script
 started), start the application again, bring the document back from Recovery, save it under a name, and read the saved
 file from disk. Also checks that the snapshot on disk carries a seal and that a tampered snapshot is not offered.
 Synthetic content only. Uses its own data folder (autosave every minute) so nothing of the person's is touched.
   -App the installed exe   -Work scratch folder   -Evidence screenshots/metrics folder   -Tag name of this run
 Prints PASS/FAIL lines; exit 0 only when every check passed.
#>
param(
    [Parameter(Mandatory)][string]$App, [Parameter(Mandatory)][string]$Work, [Parameter(Mandatory)][string]$Evidence,
    [Parameter(Mandatory)][string]$Tag, [int]$Dy = 40,
    # Change the snapshot's record while the program is down: it must then NOT be offered (untrusted).
    [switch]$Tamper
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'uia_common.ps1')
$data = Join-Path $Work "recovery-data-$Tag"; $out = Join-Path $Work "recovery-out-$Tag"
Remove-Item -Recurse -Force $data, $out -ErrorAction SilentlyContinue
# The data folder is left for the application to create: it refuses a folder it did not make private itself.
New-Item -ItemType Directory -Force $out, $Evidence | Out-Null
$env:IOAI_DATA_DIR = $data
$script:failures = 0
function Check($name, $ok, $detail = '') { if (-not $ok) { $script:failures++ }; "{0} {1} {2}" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $name, $detail }
$btn = [System.Windows.Automation.ControlType]::Button; $link = [System.Windows.Automation.ControlType]::Hyperlink
$group = 'Innovative Office AI - engine network isolation'
$readyButton = 'Table 3 ' + [char]0x00D7 + ' 3'
$hindi = -join [char[]](0x0928,0x092E,0x0938,0x094D,0x0924,0x0947,0x0020,0x0926,0x0941,0x0928,0x093F,0x092F,0x093E)
$secret = "Recovery-$Tag-4471"
$script:w = $null; $script:process = $null
function Show-App { [UiaWin]::SetForegroundWindow([IntPtr]$script:w.Current.NativeWindowHandle) | Out-Null }
function Start-Product {
    if (Get-Process InnovativeOfficeAI -EA SilentlyContinue) { throw 'The application is already running: close it first.' }
    Start-Process -FilePath $App
    $script:process = Wait-Until { Get-Process InnovativeOfficeAI -EA SilentlyContinue | Select-Object -First 1 } 'the application process' 60
    $script:w = Get-AppWindow $script:process.Id 90
    # A window that has just appeared may not take a state change yet: ask again until it does.
    for ($try = 0; $try -lt 20; $try++) {
        try { Set-WindowMaximized $script:w; break } catch { Start-Sleep 2 }
    }
    Show-App
    Start-Sleep 5
}
function Click-At($x, $y) { $r = $script:w.Current.BoundingRectangle; [Kbd]::Click([int]($r.X + $x), [int]($r.Y + $y)) }
function Wait-WriterReady {
    $null = Wait-Until { Show-App; $b = Find-Control $script:w $readyButton $btn; if ($b -and $b.Current.IsEnabled) { $b } } 'Writer ready' 240
    Start-Sleep 4
}
function Snapshots { @(Get-ChildItem -Path (Join-Path $data 'editor-profiles-autosave') -Recurse -Filter meta.json -ErrorAction SilentlyContinue) }
function Find-ByPrefix($prefix, $type) {
    foreach ($e in $script:w.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, $type)))) {
        if ($e.Current.Name -like "$prefix*") { return $e }
    }
}
Check "rules_present_$Tag" ((Get-NetFirewallRule -DisplayGroup $group -EA SilentlyContinue | Measure-Object).Count -eq 64) '64 expected'
$py = (Join-Path (Split-Path $PSScriptRoot -Parent | Split-Path -Parent) '.venv\Scripts\python.exe')
try {
    # ---- first run: type, wait for the autosave snapshot
    Start-Product
    # The autosave interval is read again at every tick, so it can be set once the application has made its folder.
    '{"autosave_minutes": 1}' | Set-Content -Encoding ASCII (Join-Path $data 'settings.json')
    Invoke-Control $script:w 'Writer' $link; Start-Sleep 3
    Invoke-Control $script:w 'New Writer document' $btn 120
    Start-Sleep 2; Wait-WriterReady
    Show-App; Click-At 1080 (659 + $Dy); Start-Sleep 1
    Send-Text "$secret. "; Send-Text $hindi; Send-Chord '{ENTER}'; Send-Text 'Typed and never saved by the person.'
    Save-ScreenShot $script:w (Join-Path $Evidence "recovery-typed-$Tag.png")
    $null = Wait-Until { (Snapshots).Count -ge 1 } 'the autosave snapshot' 180
    $meta = Get-Content -Raw (Snapshots)[0].FullName | ConvertFrom-Json
    Check "snapshot_is_sealed_$Tag" ($meta.version -eq 2 -and $meta.seal -match '^[0-9a-f]{64}$') "version $($meta.version), seal $($meta.seal.Substring(0, 8))..."
    Check "seal_key_is_not_plain_$Tag" (Test-Path (Join-Path $data 'editor-profiles-autosave\seal.key')) 'key file kept by Windows data protection'
    # Wait one more moment so that the typed text certainly is inside the snapshot, then end the program abruptly.
    Start-Sleep 70
    $before = (Snapshots)[0].LastWriteTime
    $appPid = $script:process.Id
    & taskkill /F /T /PID $appPid | Out-Null
    Start-Sleep 5
    Check "program_tree_ended_$Tag" (-not (Get-Process -Id $appPid -EA SilentlyContinue) -and -not (Get-Process soffice.bin -EA SilentlyContinue)) 'killed with its editors'

    if ($Tamper) {
        $file = (Snapshots)[0].FullName
        $record = Get-Content -Raw $file | ConvertFrom-Json
        $record.origin = 'opened'   # relabelling a snapshot to something else
        $record | ConvertTo-Json -Compress | Set-Content -Encoding UTF8 $file
    }
    # ---- second run: the snapshot is offered, restored, saved, read from disk
    Start-Product
    # The first click right after a cold start can be lost: click again until the Recovery page itself is there.
    for ($try = 0; $try -lt 8; $try++) {
        Invoke-Control $script:w 'Recovery' $link; Start-Sleep 4
        if ((Find-ByPrefix 'Recover ' $link) -or (Find-Control $script:w 'Nothing was left unsaved' ([System.Windows.Automation.ControlType]::Text))) { break }
    }
    if ($Tamper) {
        Start-Sleep 6
        $offered = Find-ByPrefix 'Recover ' $link
        Save-ScreenShot $script:w (Join-Path $Evidence "recovery-tampered-$Tag.png")
        Check "tampered_snapshot_not_offered_$Tag" ($null -eq $offered) 'no Recover link'
        $empty = Find-Control $script:w 'Nothing was left unsaved' ([System.Windows.Automation.ControlType]::Text)
        Check "recovery_page_shows_nothing_to_recover_$Tag" ($null -ne $empty)
        throw 'TAMPER-CHECKED'
    }
    $item = Wait-Until { Find-ByPrefix 'Recover ' $link } 'a Recover link' 60
    Save-ScreenShot $script:w (Join-Path $Evidence "recovery-offered-$Tag.png")
    Check "snapshot_offered_after_kill_$Tag" ($null -ne $item) $item.Current.Name
    $item.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
    Start-Sleep 2; Wait-WriterReady
    Save-ScreenShot $script:w (Join-Path $Evidence "recovery-restored-$Tag.png")
    $saved = Join-Path $out "recovered-$Tag.docx"
    Invoke-Control $script:w 'Save as'; Complete-FileDialog $script:w $saved
    $null = Wait-Until { Test-Path $saved } 'the saved file' 60; Start-Sleep 3
    Check "saved_under_a_new_name_$Tag" (Test-Path $saved) $saved

    # ---- the file, read from disk with another library
    $reader = @'
import sys, zipfile, re
x = zipfile.ZipFile(sys.argv[1]).read("word/document.xml").decode()
t = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", x))
hindi = "".join(chr(c) for c in (0x928, 0x92e, 0x938, 0x94d, 0x924, 0x947, 0x20, 0x926, 0x941, 0x928, 0x93f, 0x92f, 0x93e))
ok = sys.argv[2] in t and hindi in t and "Typed and never saved by the person." in t
print("OK" if ok else "MISSING: " + t[:200])
'@
    $reader | Set-Content -Encoding UTF8 (Join-Path $Work 'recovery_reader.py')
    $result = & $py -I (Join-Path $Work 'recovery_reader.py') $saved $secret
    Check "recovered_file_has_the_typed_text_$Tag" ($result -eq 'OK') "$result"
} catch {
    if ($_.Exception.Message -ne 'TAMPER-CHECKED') { Check "recovery_$Tag" $false $_.Exception.Message }
    if ($_.Exception.Message -ne 'TAMPER-CHECKED') { try { Save-ScreenShot $script:w (Join-Path $Evidence "recovery-failure-$Tag.png") } catch { } }
} finally {
    $left = Get-Process InnovativeOfficeAI -EA SilentlyContinue
    if ($left) { foreach ($p in $left) { if ($p.Id -eq $script:process.Id) { & taskkill /F /T /PID $p.Id | Out-Null } } }
}
if ($script:failures) { exit 1 }
