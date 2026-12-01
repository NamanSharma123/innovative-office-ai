# Clean-VM offline validation (P1-14 procedure; NOT RUN)
Needs: a throwaway Windows 11 x64 VM with a snapshot, no personal data, and no developer tools; the packaged build (P1-14 prerequisite) and the LibreOffice 26.8.3 installer on offline media. Until a package exists this procedure cannot produce the Phase 1 proof; a source-tree rehearsal is not that proof.

## Capture design
- The capture must see **all** processes (application, WebView2, `soffice.bin`, installers), not one program.
- Preferred: capture on the **host or virtual switch** (the guest cannot hide traffic from it). Connect the VM only to an isolated virtual network with no route outside and a DHCP/DNS sink that logs queries.
- Inside the guest, as a second view (administrator): `pktmon start --capture --pkt-size 0 --file-name C:\evidence\guest.etl`, later `pktmon stop` and `pktmon etl2pcap C:\evidence\guest.etl`. Loopback traffic may not appear in either view; loopback is allowed.
- Also enable logging of blocked and allowed connections in Windows Firewall, and record `Get-NetTCPConnection` with owning process names during each step.

## Positive control (required before any "no traffic" claim)
1. With capture running, open `http://192.0.2.1/control` in a command-line request. The attempt must appear in the capture.
2. Run the linked-document control from `tests/engine/test_editor_security.py` with its endpoint changed to the isolated network's logging server. The control case must show requests **from LibreOffice**; the hardened cases must show none.
If either control is missing, the run is invalid.

## Steps (capture from before step 1 to after step 7)
1. Restore the clean snapshot; disconnect any internet route.
2. Install LibreOffice, then the product, from offline media.
3. First launch; wait 10 minutes idle.
4. Create a Writer, Sheets and Slides document with Hindi names; edit, save, close, reopen in LibreOffice.
5. Open Help and About in LibreOffice; leave it idle 10 minutes.
6. Type `http://192.0.2.1/x.docx` into the product's save dialog and into LibreOffice's File > Open (known risk R-B/J8): record what happens.
7. Back up application data; close; reboot; launch again; uninstall.

## Evidence and pass rule
Keep the host and guest captures, DNS log, firewall log, process list, versions, installer hashes and the git commit under `reports/offline/<date>/`. PASS only if: both controls were seen; and no DNS query, TCP or UDP flow to a non-loopback address is attributable to the product or its child processes in steps 2 to 7, except step 6, which is reported separately. Traffic owned by Windows itself is listed, with the process that owns it, not silently excluded.
