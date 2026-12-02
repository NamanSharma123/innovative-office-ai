# ADR 0004: Enforceable network isolation for LibreOffice
Status: **Proposed. Implemented in part (read-only verification and a fail-safe gate); the enforcement itself (firewall rules) is prepared and NOT installed anywhere.** 2026-12-02. Needs owner approval before any system-level change.

## Decision input (owner, 2026-12-02)
External runtime network traffic is not an acceptable product limitation. Pursue enforceable isolation; evaluate application-specific Windows Firewall protection in a controlled environment; keep investigating AppContainer; validation is an additional layer, never the only one; do not adopt the low-integrity engine as the boundary.

## Problem, as measured
A linked video in PPTX or ODP is requested over the network by LibreOffice **even with the hardened profile**, in the visible editor and the headless engine (`reports/video-20261202/attribution.json`):
- The only process that owned a TCP connection to the test server was **`soffice.bin`**. It had loaded `mfplay.dll`, `mfnetsrc.dll`, `mfnetcore.dll`, `mfplat.dll`, `mfreadwrite.dll`, `wininet.dll`, `winhttp.dll`, `dnsapi.dll`, `mswsock.dll`. The request header was `NSPlayer/… WMFSDK/…`. So the requester is Windows Media Foundation's network source running **inside** the LibreOffice process, not a separate or brokered system process (one sample of one run; DNS lookups are made by the DNS Client service on a process's behalf and were not captured).
- No LibreOffice link, trust, update-mode or proxy setting stopped it. Settings are therefore never the network boundary.

## Options
| Option | Network | Per-process, no system-wide change | Needs administrator | Works with LibreOffice | Verdict |
|---|---|---|---|---|---|
| **A. Program-specific Windows Firewall block rules** for every LibreOffice program | blocks TCP/UDP, IPv4/IPv6 for those programs | **yes** (rules name the programs only) | **yes, once** (installer, OEM image) | yes: UNO uses a named pipe, not TCP | **Recommended primary control.** Not yet installed or tested |
| B. AppContainer, no capabilities | would block everything | yes | no | **No.** Measured: LibreOffice's hard-coded global pipe names are denied (error 5) while `LOCAL\` pipes work; no `OSL_PIPE_*` is ever created and startup idles. Microsoft documents that AppContainer pipes must use the `\\.\pipe\LOCAL\` form. Cannot be fixed without changing LibreOffice or weakening Windows protections | Blocked. Keep investigating only if LibreOffice changes |
| C. Low-integrity token | **does not block** network or reads | yes | no | yes | Not a network control (trial, ADR 0002) |
| D. Validator refusing linked media | none | n/a | no | yes | A layer, not a boundary (ADR 0003) |
| E. Windows Sandbox / VM | blocks | yes | feature + virtualization | heavy | Not acceptable as a mandatory customer dependency |
| F. Domain Group Policy firewall | blocks | per machine | domain admin | yes | Optional for enterprise deployments, not for standalone |
| G. WDAC / AppLocker | no network control | | | | Not applicable |

## Design (Windows)
1. **Rules** (`scripts/security/firewall/IoaiEngineFirewall.ps1`): for each `.exe` and `.bin` in the LibreOffice program folder (29 on 26.8.3.1), one outbound block and one inbound block rule, all profiles, all protocols, in the display group `Innovative Office AI - engine network isolation`. Nothing else is touched: no other program, no port rule, no profile or default-policy change. Remove deletes only that group.
2. **Verification inside the product** (`engine/netguard.py`, implemented): a read-only query (works without administrator) of the **effective** policy (`ActiveStore`, so Group Policy is included) that checks that the rules exist, are enabled, are Block/Outbound/all-profiles, are unrestricted by address, port, protocol, interface type, service or authentication, cover every program (paths compared after resolution), that the firewall profiles are on and that policy does not ignore local rules. **The filter-reading part has only been run against zero rules on the development machine; the first VM install must confirm that `Status` reports `protected`.** State is `protected`, `missing`, `ineffective`, `unknown` or `unsupported`; any failure to find out is `unknown`, never `protected`. It is shown in `GET /api/v1/engine/`.
3. **Fail-safe gate** (implemented): `EngineService.open_in_editor` refuses to open a user's document unless the state is `protected` (and, separately, the validator accepts the file). Opening is still disabled by the constant. Creating a blank document is not gated, because it opens no external content; this is a documented choice, open for owner decision.
4. **What verification does not prove.** It reads rule properties and policy flags. Only a capture on a test machine proves that traffic is blocked (`docs/testing/firewall-network-isolation.md`). No claim of zero external traffic is made.

## Gaps of option A, and what covers them
| Gap | Why | Compensation | Status |
|---|---|---|---|
| **Loopback** | Windows Firewall does not filter loopback | The application's own authenticated localhost traffic is unaffected (good); a LibreOffice request to 127.0.0.1 is not blocked either, but reaches only local listeners | Accepted; test that localhost still works |
| **SMB / UNC and WebDAV (WebClient)** | SMB is sent by the kernel (System process), WebDAV by the WebClient service, not by `soffice.bin` | Validator refuses UNC and `file:` references and external relationships; no blanket port-445 rule because that would be a system-wide change you excluded | **Open: untested; likely a gap.** Needs the capture. Any further control for SMB (for example an outbound port 445 rule) would be system-wide or per-user policy and has not been evaluated; it needs your approval and a separate design |
| **DNS** | Lookups are made by the DNS Client service for the program | The TCP/UDP data connection is blocked, so only the host name can leak | **Open: untested.** Capture must show whether queries from the service appear |
| **Path-based rules** | A rule names a path; a LibreOffice update to another folder bypasses it | Product check turns `ineffective`, opening is refused until the rules are reinstalled; Program Files is administrator-writable only (checked by detection) | Implemented |
| **User with administrator rights** | Can edit or disable the rules | Out of scope (V2-SEC) | Accepted |
| **Firewall off or managed by another product** | Rules may be inactive | Profile state is checked; third-party firewalls that replace the Windows one are not seen | Open |
| **A second copy of LibreOffice** | User or OEM bundles another | Rules are created for the folder the product uses; any other copy is outside the product | Documented |
| **WinHTTP automatic proxy discovery (WPAD) and other service-side lookups** | They run in a Windows service on a program's behalf | Capture must show whether the service sends anything for the canary name | **Open: untested** |
| **Browser started by an allowed hyperlink** | Clicking an http link starts the default browser through the shell; the program rules do not cover the browser (by design) | Documented: a click is the user's own action. Not a LibreOffice request | Accepted, documented |
| **Media Foundation brokered fetches** | Some Windows media components can fetch through helper processes | The single capture sample showed in-process fetching; the capture must confirm no svchost/other process connects to the canary | Open |

## Deployment questions (to answer with the team; none tested)
- **Standalone installer:** a custom action runs the script with `-Apply` once, elevated. Daily use stays unelevated (V2-OFFLINE: no administrator for daily use). If the user installs without administrator rights, the product reports `missing` and refuses to open user files, and says why.
- **OEM / golden image:** the rules contain only program paths, no machine identifier, token, user or activation data, so they clone safely. Test on a generalized image and on a cloned PC.
- **Silent deployment:** `powershell -File IoaiEngineFirewall.ps1 -Action Install -ProgramDir "<path>" -Apply` returns documented exit codes (0, 10, 11, 12, 13).
- **Update and repair:** idempotent (replaces the group's rules). A LibreOffice update that changes the folder requires running it again; the signed update procedure must include this step.
- **Uninstall:** `-Action Remove` deletes only the product's group. Uninstall must leave no rule behind (to be tested).
- **Other platforms:** Linux can isolate a process without administrator rights using a network namespace (`unshare -n`) or `bwrap --unshare-net`; macOS needs the App Sandbox or `sandbox-exec` profile. Neither is designed or tested; nothing is claimed.

## Order of work
1. **Owner approval** to install the rules on a **test VM** (not this machine).
2. Team runs `docs/testing/firewall-network-isolation.md`: baseline control, install, rerun all fixtures with a capture, localhost and pipe checks, fail-safe checks, removal.
3. Decide the gaps (SMB, DNS) from the capture, not from assumptions.
4. Only then: installer integration, and a design for creation-time gating if wanted.
