INNOVATIVE OFFICE AI - INTERNAL ALPHA (UNSIGNED)

For internal testing on test computers only. This is NOT a commercial release. Do not distribute it.
It is not code-signed, so Windows may warn or block it. Do not turn off Windows security to run it.

REQUIREMENTS (not included)
  Windows 10/11 x64
  Microsoft Edge WebView2 Runtime
  .NET Framework 4.7.2 or later
  For creating documents: the editor component (separate .zip, see EDITOR COMPONENT)

INSTALL (PowerShell, no administrator rights)
  1. Compare the SHA-256 of the .zip with the value given to you separately.
  2. Extract the .zip.
  3. powershell -ExecutionPolicy Bypass -File .\Install.ps1
     Another folder:  ... -File .\Install.ps1 -Target D:\Apps\IOAI-alpha

  Silent options: -NoShortcut -LogFile <file>
  Upgrade an installed copy:  ... -File .\Install.ps1 -Upgrade   (data is kept; the old copy returns if it fails)
  OEM defaults:  -Provision defaults.json   e.g. {"theme":"light","retention_hours":48,"low_disk_gb":5}

EDITOR COMPONENT (needed for Writer, Sheets and Slides; supplied as a separate .zip; needs an administrator)
  The product's own copy of LibreOffice 26.8.3, kept in Program Files\Innovative Office AI\LibreOffice. A LibreOffice
  you installed yourself is not used and not changed. On a test computer, extract the .zip and run:
  powershell -ExecutionPolicy Bypass -File .\Install-Engine.ps1 -Action Install
  This also adds the firewall rules below. -Action Status only reads; -Action Remove takes the copy and rules away.

TRANSLATION (optional add-on, supplied as a separate .zip)
  Extract it, close the application, then:
  powershell -ExecutionPolicy Bypass -File .\Install-Translation.ps1      (add -Target <folder> if you chose one)
  The result is a machine draft: have a person check it.

WRITING ASSISTANT (optional add-on, supplied as a separate .zip, about 1.3 GB)
  Extract it, close the application, then:
  powershell -ExecutionPolicy Bypass -File .\Install-Assistant.ps1       (add -Target <folder> if you chose one)
  Needs the Microsoft Visual C++ Redistributable (x64), 8 GB of memory and about 2 GB of it free.
  It runs on this computer with no network. The model is loaded for each answer, so an answer starts after
  several seconds. It is a small model: it makes mistakes, spreadsheet formulas are often wrong, and its
  Hindi is limited. Check everything before you use it. Uninstalling the application removes it.

UPDATES AND REPAIR
A signed update is imported in Settings and installs after you close the application. Updates are only accepted
by a build that was made with the company's public key; this internal alpha has none.
If an upgrade was interrupted and the program no longer starts, run Install.ps1 -Upgrade from the downloaded
package again (with the same -Target). It first puts the previous copy back.

EDITOR PROTECTION (needed before documents can be created; test computers first)
  Windows Firewall rules that stop the editor component's programs using the network. They name only the product's
  own copy; other programs, including a LibreOffice you installed yourself, are not affected. Needs an administrator.
  The editor component installer adds them. To add or repair them again:
  Either:  ... -File .\Install.ps1 -EditorProtection
  or:      in the application, Writer > Set up protection
  or:      powershell -ExecutionPolicy Bypass -File "<installation folder>\Set-EditorProtection.ps1" -Action Install
           (-Action Status only reads; -Action Remove takes the rules away; run Install again to repair)

UNINSTALL
  powershell -ExecutionPolicy Bypass -File "<installation folder>\Uninstall.ps1"
  Documents and application data are kept.
  Add -RemoveEditorProtection to remove the firewall rules too (Windows asks unless already elevated). Without
  it they stay, because another copy on the computer may rely on them.

DATA LOCATION
  %LOCALAPPDATA%\InnovativeOfficeAI
  To use another local drive, set the user environment variable IOAI_DATA_DIR to a new, empty folder.
  A folder that is relative, on a network or removable drive, inside OneDrive, reached through a link, or
  readable by other accounts is refused with "data_directory_unavailable".

DIAGNOSTICS
  Self-check without a window:   app\InnovativeOfficeAI.exe --check
  In the application:            Settings > Diagnostics
  Logs:                          <data location>\logs  (no document text; review before sharing)

KNOWN LIMITATIONS
  - Creating documents needs the editor protection above. It has never been applied or verified on a real
    or virtual test computer, and the rules do not cover SMB, name lookups or this computer's own addresses.
  - Opening existing or recent files is turned off.
  - Macros cannot be run.
  - A linked video in PPTX/ODP is fetched by LibreOffice despite its hardened settings.
  - Documents are created by a restricted process, but the visible editor window is not restricted yet. No
    cross-account test, packet capture or clean-computer test has been run.
  - Script installer only: no MSI, repair or downgrade protection. English only. Windows only.
