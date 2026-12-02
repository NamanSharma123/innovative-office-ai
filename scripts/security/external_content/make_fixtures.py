"""Writes the synthetic remote-content fixtures for the clean-VM capture (docs/testing/external-content-capture.md).

  python make_fixtures.py <output-folder> <base-url>

Every file refers to <base-url>/<fixture-name>.<ext>, so a capture shows which fixture caused which request.
Use a name or address you control on the capture network, for example http://canary.lab.test:8080. Developer
tool; never packaged. Contains no user data.
"""

import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tests" / "engine"))

from link_fixtures import FIXTURES  # noqa: E402


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    output, base = Path(sys.argv[1]), sys.argv[2].rstrip("/")
    parts = urlsplit(base)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        print("the base URL must start with http:// or https://")
        return 2
    output.mkdir(parents=True, exist_ok=True)
    listing = []
    for name, (_, build) in FIXTURES.items():
        folder = output / name
        folder.mkdir(exist_ok=True)
        # The fixture appends its own extension to this path.
        path = build(folder, f"{base}/{name}")
        listing.append(f"{path.relative_to(output)}\t{base}/{name}.*")
    (output / "MANIFEST.txt").write_text("file\texpected request path\n" + "\n".join(listing) + "\n", encoding="utf-8")
    print(f"wrote {len(listing)} fixtures to {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
