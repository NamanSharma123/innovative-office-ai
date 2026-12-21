# Shared helpers for driving the installed application window through Windows UI Automation (no mocks, no browser).
# Dot-source it: . scripts\qa\uia_common.ps1
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Drawing, System.Windows.Forms
Add-Type @'
using System; using System.Runtime.InteropServices;
public static class UiaWin {
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint flags);
}
'@
[UiaWin]::SetProcessDPIAware() | Out-Null
$script:ae = [System.Windows.Automation.AutomationElement]
$script:tree = [System.Windows.Automation.TreeScope]
function Wait-Until([scriptblock]$Probe, [string]$What, [int]$Seconds = 60) {
    $end = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $end) { $found = & $Probe; if ($found) { return $found }; Start-Sleep -Milliseconds 250 }
    throw "timed out waiting for $What"
}
function Get-AppWindow([int]$ProcessId, [int]$Seconds = 60) {
    Wait-Until {
        $script:ae::RootElement.FindFirst($script:tree::Children, (New-Object System.Windows.Automation.AndCondition(
            (New-Object System.Windows.Automation.PropertyCondition($script:ae::ProcessIdProperty, $ProcessId)),
            (New-Object System.Windows.Automation.PropertyCondition($script:ae::ControlTypeProperty, [System.Windows.Automation.ControlType]::Window)))))
    } 'the application window' $Seconds
}
function Find-Control($Root, [string]$Name, $Type) {
    $c = New-Object System.Windows.Automation.AndCondition(
        (New-Object System.Windows.Automation.PropertyCondition($script:ae::NameProperty, $Name)),
        (New-Object System.Windows.Automation.PropertyCondition($script:ae::ControlTypeProperty, $Type)))
    $Root.FindFirst($script:tree::Descendants, $c)
}
function Invoke-Control($Root, [string]$Name, $Type = [System.Windows.Automation.ControlType]::Button, [int]$Seconds = 60) {
    $e = Wait-Until { $x = Find-Control $Root $Name $Type; if ($x -and $x.Current.IsEnabled) { $x } } "'$Name'" $Seconds
    $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
}
function Save-WindowShot($Window, [string]$Path) {
    Start-Sleep -Milliseconds 500
    $r = $Window.Current.BoundingRectangle
    $bmp = New-Object System.Drawing.Bitmap([int]$r.Width, [int]$r.Height)
    $g = [System.Drawing.Graphics]::FromImage($bmp); $dc = $g.GetHdc()
    [UiaWin]::PrintWindow([IntPtr]$Window.Current.NativeWindowHandle, $dc, 2) | Out-Null
    $g.ReleaseHdc($dc); $bmp.Save($Path, [System.Drawing.Imaging.ImageFormat]::Png); $g.Dispose(); $bmp.Dispose()
}

# ---- real keyboard, mouse, screen and file-dialog helpers (used for the embedded editor, which UIA cannot see into) ----
Add-Type @'
using System; using System.Runtime.InteropServices;
public static class Kbd {
  [StructLayout(LayoutKind.Sequential)] public struct KI { public ushort vk, scan; public uint flags, time; public IntPtr extra; public uint pad1, pad2; }
  [StructLayout(LayoutKind.Sequential)] public struct IN { public uint type; public KI ki; }
  [DllImport("user32.dll", SetLastError = true)] static extern uint SendInput(uint n, IN[] inputs, int size);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint dx, uint dy, uint d, IntPtr e);
  // One keyboard event per UTF-16 unit: the same path an input method uses, so Hindi arrives as typed characters.
  public static void Text(string s) {
    foreach (char c in s) {
      var down = new IN { type = 1, ki = new KI { scan = c, flags = 0x0004 } };
      var up = new IN { type = 1, ki = new KI { scan = c, flags = 0x0004 | 0x0002 } };
      SendInput(2, new[] { down, up }, Marshal.SizeOf(typeof(IN)));
      System.Threading.Thread.Sleep(15);
    }
  }
  public static void Click(int x, int y) { SetCursorPos(x, y); mouse_event(2, 0, 0, 0, IntPtr.Zero); mouse_event(4, 0, 0, 0, IntPtr.Zero); }
}
public static class Dlg {
  [DllImport("user32.dll", CharSet = CharSet.Unicode, EntryPoint = "SendMessageW")] public static extern IntPtr SetText(IntPtr h, int m, IntPtr w, string t);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, int m, IntPtr w, IntPtr l);
  delegate bool Child(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr p, Child each, IntPtr l);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr h, System.Text.StringBuilder n, int s);
  [DllImport("user32.dll")] static extern IntPtr GetParent(IntPtr h);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  static string ClassOf(IntPtr h) { var n = new System.Text.StringBuilder(256); GetClassName(h, n, 256); return n.ToString(); }
  public static IntPtr FileNameBox(IntPtr dialog) {
    IntPtr found = IntPtr.Zero;
    EnumChildWindows(dialog, (h, l) => { if (ClassOf(h) == "Edit" && IsWindowVisible(h) && ClassOf(GetParent(h)) == "ComboBox") { found = h; return false; } return true; }, IntPtr.Zero);
    return found;
  }
}
'@
function Send-Text([string]$Text) { [Kbd]::Text($Text) }
function Send-Chord([string]$Keys) { [System.Windows.Forms.SendKeys]::SendWait($Keys) }   # e.g. '^b' (Ctrl+B), '{ENTER}'
function Set-WindowMaximized($Window) {
    $Window.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).SetWindowVisualState([System.Windows.Automation.WindowVisualState]::Maximized)
    Start-Sleep 2
}
function Save-ScreenShot($Window, [string]$Path) {
    $r = $Window.Current.BoundingRectangle
    $b = New-Object System.Drawing.Bitmap([int]$r.Width, [int]$r.Height); $g = [System.Drawing.Graphics]::FromImage($b)
    $g.CopyFromScreen([int]$r.X, [int]$r.Y, 0, 0, $b.Size); $b.Save($Path); $g.Dispose(); $b.Dispose()
}
function Complete-FileDialog($Window, [string]$Path) {
    $dialog = Wait-Until { $Window.FindFirst($script:tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition($script:ae::ClassNameProperty, '#32770'))) } 'the file dialog'
    $h = [IntPtr]$dialog.Current.NativeWindowHandle
    $box = Wait-Until { $f = [Dlg]::FileNameBox($h); if ($f -ne [IntPtr]::Zero) { $f } } 'the file name box'
    Start-Sleep -Milliseconds 300
    [Dlg]::PostMessage($box, 0x00B1, [IntPtr]0, [IntPtr](-1)) | Out-Null
    [Dlg]::SetText($box, 0x00C2, [IntPtr]1, $Path) | Out-Null
    Start-Sleep -Milliseconds 300
    [Dlg]::PostMessage($h, 0x0111, [IntPtr]1, [IntPtr]::Zero) | Out-Null
}
