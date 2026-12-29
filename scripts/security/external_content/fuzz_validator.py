"""Seeded mutation fuzz of engine.validator on synthetic files. Starts no office engine and opens no connection.

    python fuzz_validator.py <empty work folder> [cases]

Exit 1 if the validator raises, or accepts a file in which this script's own second reading finds a remote reference.
Cases that take over five seconds are listed for a person to repeat on an idle machine.
"""
import io, random, sys, time, tracemalloc, zipfile
from pathlib import Path
from xml.etree import ElementTree
ROOT = Path(__file__).resolve().parents[3]
work = Path(sys.argv[1])
rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 20000
sys.path[:0] = [str(ROOT / p) for p in ("apps/backend", "apps/desktop", "tests/engine", "tests")]
import docx, openpyxl
from pptx import Presentation
from link_fixtures import FIXTURES
from engine.validator import validate_stream

URL = "http://canary.invalid/x"
seeds = []
for name, (_, make) in FIXTURES.items():
    folder = work / name; folder.mkdir(parents=True, exist_ok=True)
    path = make(folder, URL); seeds.append((name, path.suffix, path.read_bytes(), False))
def clean(suffix, obj):
    path = work / ("clean" + suffix); obj.save(str(path)); seeds.append(("clean" + suffix, suffix, path.read_bytes(), True))
clean(".docx", docx.Document()); clean(".xlsx", openpyxl.Workbook()); clean(".pptx", Presentation())

def ok(data, suffix):
    return validate_stream(io.BytesIO(data), suffix)

for name, suffix, data, legit in seeds:
    result = ok(data, suffix)
    assert (not result.findings) == legit, (name, legit, result.findings)

def rezip(parts):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in parts:
            z.writestr(n, d, compress_type=zipfile.ZIP_STORED if n == "mimetype" else zipfile.ZIP_DEFLATED)
    return out.getvalue()

def flip(rng, data):
    data = bytearray(data)
    for _ in range(rng.choice((1, 1, 2, 4, 16, 64))):
        op = rng.randrange(4); i = rng.randrange(len(data))
        if op == 0: data[i] ^= 1 << rng.randrange(8)
        elif op == 1: data[i:i + 4] = rng.choice((b"\xff\xff\xff\xff", b"\0\0\0\0", b"\xff\xff\xff\x7f", b"PK\x03\x04"))
        elif op == 2: del data[i:i + rng.randrange(1, 64)]
        else: data[i:i] = data[rng.randrange(len(data)):][:rng.randrange(1, 64)]
        if not data: return b"x"
    return bytes(data)

TOKENS = [b"<!DOCTYPE a>", b"<!ENTITY x 'y'>", b' TargetMode="External"', b' xlink:href="' + URL.encode() + b'"', b"<a>" * 300,
          b"&#x26;", b"\0", b"<![CDATA[", b"<!--", b"-->", b"DDEAUTO ", b'=WEBSERVICE("' + URL.encode() + b'")', b"../../", b"\xff\xfe"]

def part_mutation(rng, data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = [(i.filename, z.read(i)) for i in z.infolist()]
    i = rng.randrange(len(parts)); n, d = parts[i]; op = rng.randrange(7)
    if op == 0 and d: d = flip(rng, d)
    elif op == 1: k = rng.randrange(len(d) + 1); d = d[:k] + rng.choice(TOKENS) + d[k:]
    elif op == 2:
        enc = rng.choice(("utf-16", "utf-16-le", "utf-16-be", "utf-32", "utf-7"))
        try: d = d.decode("utf-8").replace('encoding="UTF-8"', f'encoding="{enc}"').encode(enc)
        except (UnicodeError, LookupError): pass
    elif op == 3: n = rng.choice((n.upper(), "./" + n, n.replace("/", "\\"), n + ".", "/" + n, "x/../" + n))
    elif op == 4: parts.append((rng.choice((n, n.upper(), "word/vbaProject.bin", "Basic/a.xml", "../x")), d))
    elif op == 5: d = d * rng.choice((2, 50))
    else: d = b""
    parts[i] = (n, d)
    return rezip(parts)

def reaches_outside(data):
    """Independent check on accepted files: a remote reference that is not a user-clicked hyperlink."""
    found = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for n in z.namelist():
            try: root = ElementTree.fromstring(z.read(n))
            except Exception: continue
            for el in root.iter():
                tag = el.tag.rsplit("}", 1)[-1]
                if tag == "Relationship" and el.get("TargetMode", "").lower() == "external" and not el.get("Type", "").endswith("/hyperlink"):
                    found.append((n, "relationship"))
                href = el.get("{http://www.w3.org/1999/xlink}href", "")
                if href.lower().startswith(("http:", "https:", "ftp:", "file:", "\\\\", "//")) and tag != "a":
                    found.append((n, "xlink " + tag))
    return found

import warnings; warnings.simplefilter("ignore")
tracemalloc.start()
counts = {"cases": 0, "accepted": 0, "refused": 0, "raised": 0, "accepted_outside": 0, "slow": 0}
problems, slowest = [], 0.0
for number in range(rounds):
    rng = random.Random(number)
    name, suffix, data, _ = seeds[number % len(seeds)]
    try:
        mutated = flip(rng, data) if rng.random() < 0.4 else part_mutation(rng, data)
    except Exception:
        continue
    counts["cases"] += 1
    started = time.perf_counter()
    try:
        result = ok(mutated, suffix)
    except BaseException as error:
        counts["raised"] += 1; problems.append((number, name, type(error).__name__)); continue
    spent = time.perf_counter() - started; slowest = max(slowest, spent)
    if spent > 5: counts["slow"] += 1; problems.append((number, name, "slow", spent))
    if result.findings: counts["refused"] += 1
    else:
        counts["accepted"] += 1
        try: outside = reaches_outside(mutated)
        except Exception: outside = []
        if outside: counts["accepted_outside"] += 1; problems.append((number, name, outside[:3]))
print("seeds", len(seeds), counts, "slowest_s %.2f" % slowest, "peak_MB %.0f" % (tracemalloc.get_traced_memory()[1] / 1e6))
for item in problems[:30]: print(item)
sys.exit(1 if counts["raised"] or counts["accepted_outside"] else 0)
