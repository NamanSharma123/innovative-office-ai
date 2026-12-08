INNOVATIVE OFFICE AI - INTERNAL ALPHA (UNSIGNED)

For internal testing on test computers only. This is NOT a commercial release. Do not distribute it.
It is not code-signed, so Windows may warn or block it. Do not turn off Windows security to run it.

REQUIREMENTS (not included)
  Windows 10/11 x64
  Microsoft Edge WebView2 Runtime
  .NET Framework 4.7.2 or later
  LibreOffice 26.8.3 x64 installed in Program Files

INSTALL (PowerShell, no administrator rights)
  1. Compare the SHA-256 of the .zip with the value given to you separately.
  2. Extract the .zip.
  3. powershell -ExecutionPolicy Bypass -File .\Install.ps1
     Another folder:  ... -File .\Install.ps1 -Target D:\Apps\IOAI-alpha

  Silent options: -NoShortcut -LogFile <file>
  Upgrade an installed copy:  ... -File .\Install.ps1 -Upgrade   (data is kept; the old copy returns if it fails)
  OEM defaults:  -Provision defaults.json   e.g. {"theme":"light","retention_hours":48,"low_disk_gb":5}

TRANSLATION (optional add-on, supplied as a separate .zip)
  Extract it, close the application, then:
  powershell -ExecutionPolicy Bypass -File .\Install-Translation.ps1      (add -Target <folder> if you chose one)
  The result is a machine draft: have a person check it.

UPDATES AND REPAIR
A signed update is imported in Settings and installs after you close the application. Updates are only accepted
by a build that was made with the company's public key; this internal alpha has none.
If an upgrade was interrupted and the program no longer starts, run Install.ps1 -Upgrade from the downloaded
package again (with the same -Target). It first puts the previous copy back.

EDITOR PROTECTION (needed before documents can be created; test computers first)
  Adds Windows Firewall rules that stop the LibreOffice programs in Program Files using the network, also when
  LibreOffice is used without this application. Nothing else is changed. Needs an administrator.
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
  - No process sandbox. No cross-account test, packet capture or clean-computer test has been run.
  - Script installer only: no MSI, repair or downgrade protection. English only. Windows only.
