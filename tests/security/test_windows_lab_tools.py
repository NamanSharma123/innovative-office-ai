"""Synthetic evidence for the offline lab reviewers. No actual network or product acceptance."""

import hashlib
import ipaddress
import struct
import zipfile
from pathlib import Path

import pytest

from scripts.security.firewall import check_media, review_capture

MAC = bytes.fromhex("020000000001")
IP4, IP6 = "192.0.2.10", "fd00::10"


def block(kind: int, body: bytes) -> bytes:
    body += bytes(-len(body) % 4)
    length = len(body) + 12
    return struct.pack("<II", kind, length) + body + struct.pack("<I", length)


def capture(path: Path, *packets: bytes) -> Path:
    header = block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
    interface = block(1, struct.pack("<HHI", 1, 0, 65535))
    data = b"".join(block(6, struct.pack("<IIIII", 0, 0, i, len(p), len(p)) + p) for i, p in enumerate(packets))
    path.write_bytes(header + interface + data)
    return path


def packet(address: str, port: int, udp: bool = False) -> bytes:
    dest = ipaddress.ip_address(address).packed
    proto = 17 if udp else 6
    segment = struct.pack(">HH", 45000, port)
    segment += struct.pack(">HH", 16, 0) + bytes(8) if udp else bytes(8) + b"\x50\x02" + bytes(6)
    if len(dest) == 4:
        header = b"\x08\x00\x45\x00" + struct.pack(">H", 20 + len(segment)) + bytes(5) + bytes([proto]) + bytes(6)
    else:
        header = b"\x86\xdd\x60\x00\x00\x00" + struct.pack(">HB", len(segment), proto) + bytes(17)
    return bytes(6) + MAC + header + dest + segment


@pytest.mark.parametrize("address", [IP4, IP6])
@pytest.mark.parametrize(("port", "udp"), [(53, True), (445, False), (8080, False)])
def test_detects_guest_egress_and_never_accepts_silence(tmp_path: Path, address: str, port: int, udp: bool) -> None:
    probe = packet(address, port, udp)
    other = packet(IP4, 8443)
    control = capture(tmp_path / "control", probe)
    path = tmp_path / "protected"
    args = (MAC, address, port, "udp" if udp else "tcp")
    assert review_capture.review(control, capture(path, other, probe), *args)["result"] == "FAIL_CANARY_TRAFFIC"
    assert review_capture.review(control, capture(path, other), *args)["result"] == "REVIEW_REQUIRED"
    assert review_capture.review(control, capture(path, bytes(14)), *args)["result"] == "INVALID_NO_GUEST_FRAMES"
    with pytest.raises(ValueError):
        review_capture.review(control, control, *args)
    with pytest.raises(ValueError):
        review_capture.review(capture(path, other), control, *args)


def test_service_traffic_remains_visible_even_with_a_different_destination(tmp_path: Path) -> None:
    path = capture(tmp_path / "capture", packet(IP4, 53, True), packet(IP6, 445))
    assert review_capture.scan(path, MAC, IP4, 8080)["guest_egress"] == {"name_resolution": 1, "share_traffic": 1}
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(ValueError):
        review_capture.scan(path, MAC, IP4, 8080)


@pytest.mark.parametrize("engine", [True, False])
@pytest.mark.parametrize("alter", ["none", "archive", "script", "setup", "duplicate"])
def test_matching_media_requires_both_pins_and_trusted_hash(tmp_path: Path, engine: bool, alter: str) -> None:
    root = check_media.ROOT / "scripts"
    script = (root / "security/firewall/IoaiEngineFirewall.ps1").read_bytes()
    pin = hashlib.sha256(script).hexdigest().upper().encode()
    path = tmp_path / "synthetic.zip"
    with zipfile.ZipFile(path, "w") as pack:
        if engine:
            installer = (root / "packaging/engine/Install-Engine.ps1").read_bytes()
            pinned = installer.replace(b"__FIREWALL_SHA256__", pin)
            pack.writestr("Install-Engine.ps1", pinned + bytes(alter == "setup"))
            pack.writestr("LibreOffice/program/soffice.bin", b"synthetic")
            name = check_media.SCRIPT
        else:
            helper = (root / "packaging/alpha/Set-EditorProtection.ps1").read_bytes()
            pack.writestr("alpha/Set-EditorProtection.ps1", helper + bytes(alter == "setup"))
            pack.writestr("alpha/app/InnovativeOfficeAI.exe", b"synthetic")
            name = "alpha/app/_internal/security/" + check_media.SCRIPT
        pack.writestr(name, script + bytes(alter == "script"))
        if alter == "duplicate":
            pack.writestr(name.upper(), script)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if alter == "none":
        check_media.verify(path, digest, engine=engine)
    else:
        with pytest.raises(ValueError):
            check_media.verify(path, "0" * 64 if alter == "archive" else digest, engine=engine)
