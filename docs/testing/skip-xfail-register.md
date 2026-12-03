# Register of skipped tests and expected failures
Status of the last full run `reports/checks/20261202T121626Z` (log `reports/check-20261202g.log`): **696 passed, 12 skipped, 15 expected failures (xfail, strict), 1 FAILED**. The 1 failure is `test_external_content_is_not_fetched_by_the_headless_engine[odp-media]` (a Group A case): its worker was stopped by the supervisor deadline (`JobStopped`) while the machine ran about three times slower than usual (run time 1:44 against 0:37 before). Run alone it reports the expected failure again (2 xfailed). The full check is therefore recorded as **FAIL (1 timing-sensitive test), not PASS**. Nothing here has been removed, weakened or converted to a pass.

(An earlier run on the same date listed 5 skips and 9 expected failures. Those were the first 4 + 5 cases below, before the Writer fixtures were rebuilt as Word writes them and all six constructs were tried in both paths.)

## Group A: known unblocked, measured FAIL (4 expected failures)
| | |
|---|---|
| Tests | `test_external_content_is_not_fetched_by_the_visible_editor[pptx-media]` and `[odp-media]`; `test_external_content_is_not_fetched_by_the_headless_engine[pptx-media]` and `[odp-media]` |
| Requirement affected | SR-08, SR-16, V2-OFFLINE: "zero external network traffic from the product or its child processes"; owner decision 2026-12-02: not an acceptable limitation |
| Reason | With the hardened profile a linked video is requested over the network (`NSPlayer/… WMFSDK/…`) by `soffice.bin` itself, through Windows Media Foundation. LibreOffice settings and proxy do not govern it. The permissive control also fetches (`test_the_permissive_control_makes_a_request[pptx-media / odp-media]` pass), so the failure is real, not a lab fault |
| Security impact | A linked-video document makes the user's computer contact a remote host when opened inside LibreOffice: discloses the IP address and time, and enables tracking. Reachable only inside the LibreOffice window while the application's own opening is disabled. **High if such a file is opened** |
| Required remediation | (1) Program-specific firewall block rules for every LibreOffice program (ADR 0004; installer prepared, **not installed**); (2) validator refuses linked media (done: `test_every_external_content_fixture_is_rejected[pptx-media/odp-media]` pass); (3) opening user files gated on verified protection (done). **Evidence for (1) must be the VM capture, not these tests**: they use loopback, which Windows Firewall does not filter, so they will keep failing even with the rules installed |
| Acceptance status | **NOT ACCEPTED.** Stays a strict expected failure. It may be retired only when the capture shows no request with the rules installed and the owner records that decision |

## Group B: no working positive control (12 expected failures, 12 skips)
Fixtures: `docx-includepicture-field`, `docx-includetext-field`, `docx-vml-image-link`, `docx-altchunk`, `docx-frame`, `docx-attached-template`. Each has two entries for the control (xfail: `test_the_permissive_control_makes_a_request[<fixture>-visible]` and `[<fixture>-headless]`, 12 in all) and two skipped protection tests (`..._visible_editor[<fixture>]`, `..._headless_engine[<fixture>]`, 12 in all).
| | |
|---|---|
| Requirement affected | SR-08 (no auto-fetch of remote resources) |
| Reason | With **every** protection switched off and the folder trusted, LibreOffice 26.8.3 makes **no request** for any of these constructs: not in the visible editor, not in the headless engine, and not with an explicit `updateLinks()` call. A "no request" result under the shipped profile would therefore prove nothing about the profile, so the control fails by design and the protection tests are skipped (NOT VERIFIED) |
| Security impact | None observed in this release (LibreOffice does not act on these constructs). Unknown for other releases, for other consumers of the same file, and for LibreOffice behaviour in situations not tried. The tests cannot demonstrate a protection |
| Required remediation | The validator refuses all six (tested); the network control applies to anything LibreOffice might do; repeat the check on every LibreOffice release (evidence is bound to the exact version, ADR 0003) |
| Acceptance status | **NOT VERIFIED, informational.** Not a protection claim and not a pass. Owner decision pending (threat model R-K). They stay as strict expected failures and skips |

## Previously open cases now resolved
| Case | Result |
|---|---|
| Headless linked ODT section | The engine only refreshes it on an explicit `updateLinks()`. With that call the permissive control fetches (3 requests, both paths) and the shipped profile does not: now **PASS** |
| Calc and Impress controls (earlier "no working control") | The cause was exporting every document with the Writer PDF filter. Fixed; all 13 spreadsheet and presentation fixtures have working controls |

## Other tests that report NOT RUN by design
None skipped in the last run besides group B. Tests that need an unavailable resource skip with a "NOT RUN:" reason (for example no LibreOffice, no Developer Mode symbolic links). They did not skip on the development machine.

## 2026-12-03: the odp-media failure of 2026-12-02
Cause found in the test, not shown to be a product change: for known-unblocked cases, a headless run stopped at its deadline **before any request** was counted as "nothing fetched", so the strict expected failure passed unexpectedly and failed the suite. It was neither evidence of blocking nor of fetching. The test now retries (3 attempts) and, if no run completes or makes a request, fails as `NOT VERIFIED`. The expected-failure marks are unchanged.
