# Windows editor acceptance

The Windows changes cover editor process ownership, endpoint monitoring, output validation, firewall
policy checks and setup integrity. The fixed command dispatcher and document-opening gate remain in place.
The earlier targeted runs used synthetic inputs. Installed application and independent network acceptance
are **NOT RUN**. DNS, SMB, editor process isolation and real-engine command verification remain open.

Use only an authorized disposable Windows 11 x64 guest, a clean snapshot and an isolated dual-stack
Canary. Keep all firewall profiles, antivirus and UAC enabled. Do not change system-wide services.
Use synthetic documents and a standard account for the application. Keep evidence outside Git.
For editor-only checks omit AI packages. Keep the scripts tree intact for the VM readiness check.
Use the matching backend and tests/engine/link_fixtures.py for developer fixture generation.

## Matching packages

Use Python 3.14 in a reviewed checkout. Get trusted archive hashes and the build commit from the
owner's private handover. Set the environment variables below from the trusted manifest. Do not derive
the expected values from the files under test.

~~~powershell
.venv\Scripts\python.exe scripts\security\firewall\check_media.py --app C:\Lab\app.zip --engine C:\Lab\engine.zip --app-sha256 $env:IOAI_APP_SHA256 --engine-sha256 $env:IOAI_ENGINE_SHA256
~~~

Exit 0 confirms archive hashes, required executable entries and setup script bytes only. A trusted
build record must independently tie the compiled application to the reviewed commit. The firewall
script must match both setup wrappers and the backend pin. Rebuild both archives together.

## Independent switch capture

Use only an authorized disposable lab. Keep
the guest packet log and a separate full switch capture. Use one positive-control capture and one
protected capture per fixture and address family. Keep ordinary connectivity controls outside the
protected fixture interval. Preserve both attempts even when one fails.

For DNS use a unique uncached lab-only name per attempt and an isolated resolver with query logging.
Use identical content except for that unique name. Compare DNS A and AAAA queries and resolver logs.
For SMB use a disposable identity and an isolated test share. Do not use any personal or domain credentials.
Include DNS Client, System, WebClient, the engine and its children in attribution. Also inspect traffic
to destinations other than the Canary. No service changes or blanket operating-system rules are authorized.

Example with synthetic addresses for a DNS resolver and an SMB server follows. Use the actual guest MAC
and the actual destination IP. For media use TCP with the listener port and the Canary IP. Repeat with
both IP families and review the corresponding server logs.

~~~powershell
.venv\Scripts\python.exe scripts\security\firewall\review_capture.py dns-control.pcapng dns-protected.pcapng --guest-mac 02:00:00:00:00:01 --canary 192.0.2.10 --port 53 --protocol udp
.venv\Scripts\python.exe scripts\security\firewall\review_capture.py smb-control.pcapng smb-protected.pcapng --guest-mac 02:00:00:00:00:01 --canary fd00::10 --port 445 --protocol tcp
~~~

The reviewer accepts a single little-endian PCAPNG section with full Ethernet enhanced packets.
Exit 1 flags traffic to the selected destination and port. Exit 2 requires review or fresh evidence.
It never issues an acceptance pass. Transport controls only establish that a SYN or UDP payload was
observed. Verify application-level controls in server logs, capture timing, dropped packets, identity,
process attribution, tunneled traffic and IPv6 extension headers separately. Preserve capture hashes
and canary.log privately. A silent capture or an unresolved packet cannot establish isolation.

## Remaining limits

- Startup isolation and same-user process protections require independent review.
- Loss of isolation stops the owned editor and preserves existing working files. Unsaved in-memory
  edits can be lost. The monitor samples state and cannot prove continuous isolation.
- Direct external insertion, alternative URL dispatch, computed hyperlink targets and ambiguous
  relationships are restricted. Check native toolbar, keyboard and menu compatibility in the lab.
- Run junction, hard-link, concurrent Save and cross-user tests on the installed candidate.
- B22 needs real Writer formatting, Sheets formula result and formatting, Slides slide count and refusal
  of forbidden commands. The opt-in engine tests do not replace installed-window acceptance.

Run the opt-in saved-output checks in tests/engine/test_embedded_dispatch_output.py only in an approved interactive lab.

Use a fresh snapshot and a new absolute report folder for each numeric address, one IPv4 and one IPv6.
Exit 1 indicates failure. Exit 2 leaves required evidence pending. A socket denial (10013) only confirms
the local error. Timeouts, routing failures and refused connections cannot establish enforcement.
Check that no packet filters or recording sessions are active before starting. Do not run a second guest
capture over this script. The simultaneous independent switch capture must include the control request.
Preserve logs outside the guest before restoring the snapshot, including after any interrupted install.
The script compares unrelated rule names, enablement and actions. Keep the full policy exports from section 4a.

## Branch verification in the approved lab only

These commands are a proposed procedure. They have not run on an installed build of this branch.
Keep the original evidence for older builds separate. Verify both archives against trusted hashes, extract
their roots to the paths below and confirm the packaged firewall script matches the backend pin.
The application and engine must be built together. Do not replace a script inside an earlier archive.

Run the automated test on separate clean snapshots with the lab administrator's authorization.
The sample addresses must match the actual isolated Canary. Start the independent capture first.

~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\qa\vm\Test-VmReadiness.ps1 -Report C:\IOAI-Evidence
# Stop on NOT READY. Run only one line per clean snapshot and preserve evidence externally before restore.
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\security\firewall\Test-EditorProtection.ps1 -Package C:\Lab\Engine -TestHost 192.168.50.10 -TestPort 8080 -Report C:\IOAI-Evidence\v4 -IUnderstandThisIsATestComputer
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\security\firewall\Test-EditorProtection.ps1 -Package C:\Lab\Engine -TestHost fd00::10 -TestPort 8080 -Report C:\IOAI-Evidence\v6 -IUnderstandThisIsATestComputer
~~~

For the installed build, start from another clean snapshot. Run the engine installation as the guest
administrator and the application installation and launch as the standard user. Stop on any nonzero
installer exit. Verify protection in the application. Defer all document workflows until the mandatory
security results have been reviewed and accepted. Never enable a test override in the installed product.

~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File C:\Lab\Engine\Install-Engine.ps1 -Action Install
powershell -NoProfile -ExecutionPolicy Bypass -File C:\Lab\Engine\Install-Engine.ps1 -Action Status
powershell -NoProfile -ExecutionPolicy Bypass -File C:\Lab\Alpha\Install.ps1 -Target "$env:LOCALAPPDATA\Programs\IOAI-Lab" -NoShortcut
& "$env:LOCALAPPDATA\Programs\IOAI-Lab\app\InnovativeOfficeAI.exe"
~~~

Close the application. Uninstall as the standard user and remove the engine as the guest administrator.
Compare policy exports and confirm zero product rules. Preserve evidence privately, then restore the
clean snapshot. If a step fails, preserve the failure and restore the snapshot without manual repairs.

~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Programs\IOAI-Lab\Uninstall.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File C:\Lab\Engine\Install-Engine.ps1 -Action Remove
~~~

## Acceptance checklist

- Keep all firewall profiles enabled. Simulate disabled profiles in unit tests only. Use read-only
  status checks in the guest before authorized rule installation.
- Plan two rules for each enumerated program. Check that installing twice leaves the same coverage.
  Compare unrelated applications against isolated lab services and inspect policy exports before
  and after removal. Never attach an Internet connection to the test switch.
- Check installation, detection, repair and removal using the product group only. The application
  must refuse a blank document when protection is incomplete. Confirm that repair restores coverage.
- Use a separate approved image for third-party firewall compatibility. Report missing services or
  unavailable provider tests as NOT RUN.
- Require an independent baseline, observable controls and process attribution for each network test.
  An attributable external lookup, connection or authentication attempt fails isolation. Verify that
  authenticated application loopback works and unauthorized requests are refused.
- Verify the installed application separately after mandatory security approval. Check native window
  placement, Save, Save As, reopening, export, recent files, original preservation and clean shutdown.

## Verification history

Development checks used synthetic files, local IPC and read-only firewall queries. The first targeted
suite had 305 passes and 33 skips. The expanded suite had 362 passes and 52 skips. These historical
counts apply to the development suites. Independent Windows lab and installed application acceptance
remain open. Rebuild both packages from the reviewed revision before testing.
