<#
 One launch-to-shutdown cycle of the INSTALLED application, started the way a person starts it (the Start-menu shortcut),
 with Writer, Sheets and Slides each created, edited with the real keyboard, saved through the real dialogs and checked
 afterwards inside the saved files. Synthetic content only; nothing is mocked and no security gate is changed.
   -Shortcut  the .lnk (default: the Start-menu entry)    -Out  folder for the saved files   -Evidence  folder for screenshots/metrics
   -Tag       names the files of this cycle (writer-<Tag>.docx ...)      -KeepOpen  leave the application open at the end
 Prints PASS/FAIL lines and writes <Evidence>\metrics-<Tag>.json. Exit 0 only when every check passed.
#>
param(
    [string]$Shortcut = (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Innovative Office AI (alpha).lnk'),
    [Parameter(Mandatory)][string]$Out, [Parameter(Mandatory)][string]$Evidence, [Parameter(Mandatory)][string]$Tag,
    [switch]$KeepOpen
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'uia_common.ps1')
New-Item -ItemType Directory -Force $Out, $Evidence | Out-Null
$script:failures = 0; $metrics = [ordered]@{}
function Check($name, $ok, $detail = '') { if (-not $ok) { $script:failures++ }; "{0} {1} {2}" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $name, $detail }
$btn = [System.Windows.Automation.ControlType]::Button; $link = [System.Windows.Automation.ControlType]::Hyperlink
$group = 'Innovative Office AI - engine network isolation'
function Get-AppMB { [int]((Get-Process InnovativeOfficeAI, soffice.bin, msedgewebview2 -ErrorAction SilentlyContinue | Measure-Object WorkingSet64 -Sum).Sum / 1MB) }

Check "rules_present_before_launch_$Tag" ((Get-NetFirewallRule -DisplayGroup $group -EA SilentlyContinue | Measure-Object).Count -eq 64) '64 expected'
if (Get-Process InnovativeOfficeAI -EA SilentlyContinue) { throw 'The application is already running: close it first.' }
$clock = [Diagnostics.Stopwatch]::StartNew()
Start-Process -FilePath $Shortcut
$process = Wait-Until { Get-Process InnovativeOfficeAI -EA SilentlyContinue | Select-Object -First 1 } 'the application process' 60
$w = Get-AppWindow $process.Id 90
$metrics.window_seconds = [math]::Round($clock.Elapsed.TotalSeconds, 1)
Check "window_opens_$Tag" $true "$($metrics.window_seconds) s via shortcut"
Set-WindowMaximized $w; [UiaWin]::SetForegroundWindow([IntPtr]$w.Current.NativeWindowHandle) | Out-Null
$r = $w.Current.BoundingRectangle
function Click-At($x, $y) { [Kbd]::Click([int]($r.X + $x), [int]($r.Y + $y)) }
Start-Sleep 3; $metrics.idle_mb = Get-AppMB

function Open-New($section, $button) {
    Invoke-Control $w $section $link; Start-Sleep 2
    $t = [Diagnostics.Stopwatch]::StartNew()
    Invoke-Control $w $button $btn 120
    $null = Wait-Until { $s = Find-Control $w 'Save' $btn; if ($s -and $s.Current.IsEnabled) { $s } } "$section ready" 180
    Start-Sleep 3; [math]::Round($t.Elapsed.TotalSeconds, 1)
}
function Alert-Shown { $null -ne (Find-Control $w 'The request failed.' ([System.Windows.Automation.ControlType]::Text)) }
function Save-Doc($file) {
    Invoke-Control $w 'Save as'; Complete-FileDialog $w (Join-Path $Out $file)
    $null = Wait-Until { Test-Path (Join-Path $Out $file) } "$file written" 60; Start-Sleep 4
}

try {
    # ---- Writer
    $metrics.writer_ready_seconds = Open-New 'Writer' 'New Writer document'
    Check "writer_gate_open_$Tag" $true "editor ready in $($metrics.writer_ready_seconds) s"
    Check "writer_no_failed_request_banner_$Tag" (-not (Alert-Shown))
    Click-At 1080 659; Start-Sleep 1
    Send-Chord '^b'; Send-Text "Writer cycle $Tag"; Send-Chord '^b'; Send-Chord '{ENTER}'
    Send-Text 'English line: The quick brown fox jumps over the lazy dog 12345.'; Send-Chord '{ENTER}'
    Send-Text ('Hindi line: ' + (-join [char[]](0x0928,0x092E,0x0938,0x094D,0x0924,0x0947,0x0020,0x0926,0x0941,0x0928,0x093F,0x092F,0x093E,0x002C,0x0020,0x092F,0x0939,0x0020,0x090F,0x0915,0x0020,0x092A,0x0930,0x0940,0x0915,0x094D,0x0937,0x0923,0x0020,0x0939,0x0948,0x0964)))
    Send-Chord '{ENTER}'; Send-Chord '^i'; Send-Text 'Italic closing line.'; Send-Chord '^i'
    Start-Sleep 2; Save-ScreenShot $w (Join-Path $Evidence "writer-$Tag.png")
    Save-Doc "writer-$Tag.docx"
    Invoke-Control $w 'Save as PDF'; Complete-FileDialog $w (Join-Path $Out "writer-$Tag.pdf")
    $null = Wait-Until { Test-Path (Join-Path $Out "writer-$Tag.pdf") } 'pdf' 90; Start-Sleep 3
    $metrics.writer_mb = Get-AppMB
    Invoke-Control $w 'Close document'; Start-Sleep 5

    # ---- Sheets
    $metrics.sheets_ready_seconds = Open-New 'Sheets' 'New Sheets document'
    Check "sheets_gate_open_$Tag" $true "editor ready in $($metrics.sheets_ready_seconds) s"
    Check "sheets_no_failed_request_banner_$Tag" (-not (Alert-Shown))
    Click-At 415 421; Start-Sleep 1; Send-Chord '^{HOME}'
    Send-Text 'Item'; Send-Chord '{TAB}'; Send-Text 'Amount'; Send-Chord '{ENTER}'; Send-Chord '{HOME}'
    foreach ($row in @(@('Rent', 1200), @('Food', 850), @('Travel', 325.5))) { Send-Text $row[0]; Send-Chord '{TAB}'; Send-Text ([string]$row[1]); Send-Chord '{ENTER}'; Send-Chord '{HOME}' }
    Send-Text 'Total'; Send-Chord '{TAB}'; Send-Text '=SUM(B2:B4)'; Send-Chord '{ENTER}'; Send-Chord '{HOME}'
    Send-Text 'Average'; Send-Chord '{TAB}'; Send-Text '=AVERAGE(B2:B4)'; Send-Chord '{ENTER}'
    Start-Sleep 2; Save-ScreenShot $w (Join-Path $Evidence "sheets-$Tag.png")
    Save-Doc "sheets-$Tag.xlsx"; $metrics.sheets_mb = Get-AppMB
    Invoke-Control $w 'Close document'; Start-Sleep 5

    # ---- Slides
    $metrics.slides_ready_seconds = Open-New 'Slides' 'New Slides document'
    Check "slides_gate_open_$Tag" $true "editor ready in $($metrics.slides_ready_seconds) s"
    Check "slides_no_failed_request_banner_$Tag" (-not (Alert-Shown))
    foreach ($pair in @(@("Review $Tag", 'Revenue grew steadily this quarter'), @('Next Steps', 'Hire two engineers and ship version two'))) {
        Click-At 1000 455; Start-Sleep 1; Send-Text $pair[0]; Send-Chord '{ESC}'; Send-Chord '{ESC}'; Start-Sleep 1
        Click-At 1000 660; Start-Sleep 1; Send-Text $pair[1]; Send-Chord '{ESC}'; Send-Chord '{ESC}'; Start-Sleep 1
        if ($pair[0] -like 'Review*') { Invoke-Control $w 'New slide'; Start-Sleep 3 }
    }
    Invoke-Control $w 'Duplicate'; Start-Sleep 3
    Save-ScreenShot $w (Join-Path $Evidence "slides-$Tag.png")
    Save-Doc "slides-$Tag.pptx"; $metrics.slides_mb = Get-AppMB
    Invoke-Control $w 'Close document'; Start-Sleep 4
    Invoke-Control $w 'Recent' $link; Start-Sleep 2
    $names = ($w.FindAll($script:tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition($script:ae::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text))) | ForEach-Object { $_.Current.Name }) -join '|'
    foreach ($f in "writer-$Tag.docx", "sheets-$Tag.xlsx", "slides-$Tag.pptx") { Check "recent_lists_${f}" ($names -like "*$f*") }
} catch {
    Check "cycle_$Tag" $false $_.Exception.Message
    try { Save-ScreenShot $w (Join-Path $Evidence "failure-$Tag.png") } catch { }
}

# ---- The saved files, read from disk (not through the application)
$py = (Join-Path (Split-Path $PSScriptRoot -Parent | Split-Path -Parent) '.venv\Scripts\python.exe')
$checker = @'
import re, sys, zipfile, os
out, tag = sys.argv[1], sys.argv[2]
def p(name, ok, detail=""): print(("PASS " if ok else "FAIL ") + name + " " + detail)
hindi = "\u0928\u092e\u0938\u094d\u0924\u0947 \u0926\u0941\u0928\u093f\u092f\u093e, \u092f\u0939 \u090f\u0915 \u092a\u0930\u0940\u0915\u094d\u0937\u0923 \u0939\u0948\u0964"
try:
    x = zipfile.ZipFile(os.path.join(out, f"writer-{tag}.docx")).read("word/document.xml").decode()
    t = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", x))
    p(f"docx_content_{tag}", f"Writer cycle {tag}" in t and "quick brown fox" in t and hindi in t and "Italic closing line." in t and bool(re.search(r"<w:b[ />]", x)) and bool(re.search(r"<w:i[ />]", x)), "English + exact Hindi + bold + italic")
except Exception as e: p(f"docx_content_{tag}", False, str(e))
try:
    import pypdfium2 as pdfium
    d = pdfium.PdfDocument(os.path.join(out, f"writer-{tag}.pdf")); tx = d[0].get_textpage().get_text_range()
    p(f"pdf_content_{tag}", "quick brown fox" in tx and "\u0928\u092e\u0938\u094d\u0924\u0947" in tx, f"{len(d)} page(s)")
except Exception as e: p(f"pdf_content_{tag}", False, str(e))
try:
    z = zipfile.ZipFile(os.path.join(out, f"sheets-{tag}.xlsx")); sh = z.read("xl/worksheets/sheet1.xml").decode()
    f = re.findall(r"<f[^>]*>([^<]*)</f>", sh); v = re.findall(r"<f[^>]*>[^<]*</f><v>([^<]*)</v>", sh)
    p(f"xlsx_formulas_{tag}", f == ["SUM(B2:B4)", "AVERAGE(B2:B4)"] and abs(float(v[0]) - 2375.5) < 1e-9 and abs(float(v[1]) - 2375.5 / 3) < 1e-6, f"{f} -> {v}")
except Exception as e: p(f"xlsx_formulas_{tag}", False, str(e))
try:
    z = zipfile.ZipFile(os.path.join(out, f"slides-{tag}.pptx")); s = sorted(n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
    texts = [re.findall(r"<a:t>([^<]*)</a:t>", z.read(n).decode()) for n in s]
    p(f"pptx_content_{tag}", len(s) == 3 and texts[0][0] == f"Review {tag}" and texts[1][0] == "Next Steps" == texts[2][0], f"{len(s)} slides")
except Exception as e: p(f"pptx_content_{tag}", False, str(e))
'@
$checkFile = Join-Path $Evidence "check-$Tag.py"; Set-Content $checkFile $checker -Encoding UTF8
$env:PYTHONIOENCODING = 'utf-8'
$lines = & $py -I $checkFile $Out $Tag
$lines; $script:failures += @($lines | Where-Object { $_ -like 'FAIL*' }).Count

if (-not $KeepOpen) {
    $null = $process.CloseMainWindow(); $gone = $process.WaitForExit(30000)
    Start-Sleep 3
    Check "clean_shutdown_$Tag" ($gone -and -not (Get-Process InnovativeOfficeAI, soffice.bin, soffice -EA SilentlyContinue)) 'no application or editor process left'
    Check "rules_present_after_close_$Tag" ((Get-NetFirewallRule -DisplayGroup $group -EA SilentlyContinue | Measure-Object).Count -eq 64)
}
$metrics.failures = $script:failures
$metrics | ConvertTo-Json | Set-Content (Join-Path $Evidence "metrics-$Tag.json")
"metrics: " + ($metrics | ConvertTo-Json -Compress)
exit ([int]($script:failures -gt 0))
