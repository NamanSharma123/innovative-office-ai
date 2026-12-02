"""Opens one synthetic fixture in LibreOffice's own window with the hardened OR the permissive control profile.

  python open_fixture.py hardened   <fixture-file>
  python open_fixture.py permissive <fixture-file>

`hardened` is the profile the application uses. `permissive` is a CONTROL: link blocking is switched off and
the file's folder is marked trusted, so the capture must show a request, or the lab proves nothing. Each run
uses a new temporary profile. Developer tool; never packaged. Open only the synthetic fixtures.
"""

import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "apps" / "backend")]

from engine.detect import detect  # noqa: E402
from engine.editor import editor_command, editor_environment  # noqa: E402
from engine.profile import SETTINGS, write_hardened_profile  # noqa: E402

_SCRIPTING = "/org.openoffice.Office.Common/Security/Scripting"
PERMISSIVE = (
    ("/org.openoffice.Office.Common/Misc", "FirstRun", "false"),
    ("/org.openoffice.Office.Common/Misc", "ShowTipOfTheDay", "false"),
    (_SCRIPTING, "BlockUntrustedRefererLinks", "false"),
    ("/org.openoffice.Office.Calc/Content/Update", "Link", "0"),
    ("/org.openoffice.Office.Writer/Content/Update", "Link", "2"),
)


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in ("hardened", "permissive"):
        print(__doc__)
        return 2
    document = Path(sys.argv[2]).resolve()
    if not document.is_file() or document.suffix.lower() not in (".xlsx", ".ods", ".pptx", ".odp", ".docx", ".odt"):
        print("expected one synthetic .xlsx, .ods, .pptx, .odp, .docx or .odt fixture")
        return 2
    engine = detect()
    if engine.state != "available":
        print("NOT RUN: no supported LibreOffice")
        return 1
    profile = write_hardened_profile(
        Path(tempfile.mkdtemp(prefix="ioai-fixture-")) / f"profile-{secrets.token_hex(4)}",
        PERMISSIVE if sys.argv[1] == "permissive" else SETTINGS,
    )
    if sys.argv[1] == "permissive":
        registry = profile / "user" / "registrymodifications.xcu"
        trusted = (
            f'<item oor:path="{_SCRIPTING}"><prop oor:name="SecureURL" oor:op="fuse">'
            f"<value><it>{document.parent.as_uri()}</it></value></prop></item>\n"
        )
        registry.write_text(
            registry.read_text(encoding="utf-8").replace("</oor:items>", trusted + "</oor:items>"), encoding="utf-8"
        )
    print(f"{sys.argv[1]} profile: {profile}")
    subprocess.Popen(  # noqa: S603 - detected program, synthetic fixture
        editor_command(engine, profile, document), env=editor_environment(), cwd=str(profile),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    print("LibreOffice started. Close it yourself when the observation time is over.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
