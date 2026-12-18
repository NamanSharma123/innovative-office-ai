"""Offline, read-only triage of independent Ethernet PCAPNGs. Never issues an acceptance PASS.

Use separate, unfiltered switch captures for the positive control and the protected fixture.
No payloads, credentials, addresses or DNS names are printed. No network access or external tools.
"""

import argparse
import hashlib
import ipaddress
import json
import struct
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO, TypedDict


class Evidence(TypedDict):
    sha256: str
    frames: int
    guest_egress: dict[str, int]


def frames(stream: BinaryIO) -> Iterator[bytes]:
    """Bounded reader for one little-endian section, Ethernet IDBs and full enhanced packets only."""
    interfaces = 0
    section = False
    while header := stream.read(8):
        if len(header) != 8:
            raise ValueError("truncated block")
        kind, size = struct.unpack("<II", header)
        if size < 12 or size % 4 or size > 2**20:
            raise ValueError("unsupported block length")
        block = stream.read(size - 8)
        if len(block) != size - 8 or block[-4:] != header[4:]:
            raise ValueError("incomplete block")
        body = block[:-4]
        if kind == 0x0A0D0D0A:
            if section or len(body) < 16 or body[:8] != struct.pack("<IHH", 0x1A2B3C4D, 1, 0):
                raise ValueError("unsupported section")
            section = True
        elif not section:
            raise ValueError("missing section")
        elif kind == 1:
            if len(body) < 8 or body[:2] != b"\x01\x00":
                raise ValueError("Ethernet required")
            interfaces += 1
        elif kind == 6:
            if len(body) < 20:
                raise ValueError("incomplete packet header")
            index, _, _, captured, original = struct.unpack_from("<IIIII", body)
            if index >= interfaces or captured != original or not 14 <= captured <= len(body) - 20:
                raise ValueError("invalid or truncated packet")
            yield body[20:20 + captured]
        elif kind not in (4, 5):
            raise ValueError("unsupported block")
    if not interfaces:
        raise ValueError("no capture interface")


def classify(frame: bytes, canary: ipaddress.IPv4Address | ipaddress.IPv6Address, port: int) -> str:
    ether = frame[12:14]
    data = frame[14:]
    if ether == b"\x08\x06":
        return "arp"
    if ether == b"\x08\x00" and len(data) >= 20 and data[0] >> 4 == 4:
        offset = (data[0] & 15) * 4
        end = int.from_bytes(data[2:4], "big")
        if offset < 20 or int.from_bytes(data[6:8], "big") & 0x3FFF:
            raise ValueError("fragment or invalid IPv4 header")
        proto, destination = data[9], data[16:20]
    elif ether == b"\x86\xdd" and len(data) >= 40 and data[0] >> 4 == 6:
        offset, end = 40, 40 + int.from_bytes(data[4:6], "big")
        proto, destination = data[6], data[24:40]
    else:
        raise ValueError("unsupported Ethernet payload")
    if not offset <= end <= len(data):
        raise ValueError("truncated IP packet")
    if proto not in (6, 17):
        return "other_ip"
    segment = data[offset:end]
    if len(segment) < (20 if proto == 6 else 8):
        raise ValueError("truncated transport")
    if proto == 6 and not 20 <= (segment[12] >> 4) * 4 <= len(segment):
        raise ValueError("invalid TCP header")
    if proto == 17 and int.from_bytes(segment[4:6], "big") != len(segment):
        raise ValueError("invalid UDP length")
    dest_port = int.from_bytes(segment[2:4], "big")
    if destination == canary.packed and dest_port == port:
        if proto == 6 and segment[13] & 0x12 == 2:
            return "canary_syn"
        if proto == 17 and len(segment) > 8:
            return "canary_udp"
        return "canary_other"
    if dest_port in (53, 137, 5353, 5355, 853):
        return "name_resolution"
    if dest_port in (139, 445):
        return "share_traffic"
    return "other_tcp" if proto == 6 else "other_udp"


def scan(path: Path, mac: bytes, canary: str, port: int) -> Evidence:
    address = ipaddress.ip_address(canary)
    if len(mac) != 6 or mac[0] & 1 or not any(mac) or not 1 <= port <= 65535:
        raise ValueError("invalid MAC or port")
    if address.is_loopback or address.is_multicast or address.is_unspecified:
        raise ValueError("invalid Canary address")
    counts: Counter[str] = Counter()
    total = 0
    with path.open("rb") as stream:
        for frame in frames(stream):
            total += 1
            if frame[6:12] == mac:
                counts[classify(frame, address, port)] += 1
        stream.seek(0)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if not total:
        raise ValueError("empty capture")
    return {"sha256": digest, "frames": total, "guest_egress": dict(counts)}


def review(control: Path, protected: Path, mac: bytes, canary: str, port: int, protocol: str) -> dict[str, object]:
    before = scan(control, mac, canary, port)
    after = scan(protected, mac, canary, port)
    expected = {"tcp": "canary_syn", "udp": "canary_udp"}[protocol]
    if before["sha256"] == after["sha256"] or expected not in before["guest_egress"]:
        raise ValueError("missing independent positive control")
    # An observed flow requires attribution. An empty guest interval may just mean a broken mirror.
    evidence = after["guest_egress"]
    if any(key in evidence for key in ("canary_syn", "canary_udp", "canary_other")):
        state = "FAIL_CANARY_TRAFFIC"
    elif not evidence:
        state = "INVALID_NO_GUEST_FRAMES"
    else:
        state = "REVIEW_REQUIRED"
    return {"result": state, "control": before, "protected": after}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("protected", type=Path)
    parser.add_argument("--guest-mac", required=True)
    parser.add_argument("--canary", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--protocol", choices=("udp", "tcp"), required=True)
    args = parser.parse_args()
    try:
        mac = bytes.fromhex(args.guest_mac.replace(":", "").replace("-", ""))
        report = review(args.control, args.protected, mac, args.canary, args.port, args.protocol)
    except (ValueError, OSError):
        print(json.dumps({"result": "INVALID_INPUT_OR_CONTROL"}))
        return 2
    print(json.dumps(report, indent=2))
    return 1 if report["result"] == "FAIL_CANARY_TRAFFIC" else 2


if __name__ == "__main__":
    raise SystemExit(main())
