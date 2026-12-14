"""Dedicated, hardened LibreOffice user profiles (SR-08, SR-16).

Macros are disabled and automatic link updates, online update checks and crash reports are switched off.
These are application settings, not a sandbox, and not proof that LibreOffice makes no connections.
The update-check keys exist only where LibreOffice's updater component is installed. Document macro security
does not apply to calls made through the scripting API, so application code must never invoke document scripts.
"""

from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

_OOR = "http://openoffice.org/2001/registry"
_SCRIPTING = "/org.openoffice.Office.Common/Security/Scripting"
_MISC = "/org.openoffice.Office.Common/Misc"
_UPDATE_CHECK = (
    "/org.openoffice.Office.Jobs/Jobs/org.openoffice.Office.Jobs:Job['UpdateCheck']/Arguments"
)

SETTINGS: tuple[tuple[str, str, str], ...] = (
    # Very high macro security, and macro execution off altogether.
    (_SCRIPTING, "MacroSecurityLevel", "3"),
    (_SCRIPTING, "DisableMacrosExecution", "true"),
    (_SCRIPTING, "DisableActiveContent", "true"),
    # Content linked from untrusted locations is not loaded.
    (_SCRIPTING, "BlockUntrustedRefererLinks", "true"),
    # Never update external links on load (Writer: 0 = never; Calc: 1 = never).
    ("/org.openoffice.Office.Writer/Content/Update", "Link", "0"),
    ("/org.openoffice.Office.Calc/Content/Update", "Link", "1"),
    (_UPDATE_CHECK, "AutoCheckEnabled", "false"),
    (_UPDATE_CHECK, "AutoDownloadEnabled", "false"),
    (_MISC, "CrashReport", "false"),
    (_MISC, "FirstRun", "false"),
    (_MISC, "ShowTipOfTheDay", "false"),
    # Recovery information every minute (LibreOffice's smallest interval; its default is ten), so that less typed
    # work is lost if the editor ends unexpectedly. The copies stay in this private profile.
    ("/org.openoffice.Office.Recovery/AutoSave", "Enabled", "true"),
    ("/org.openoffice.Office.Recovery/AutoSave", "TimeIntervall", "1"),
    # No "non-standard file format" question at every Ctrl+S of a DOCX, XLSX or PPTX: the working copy stays in the
    # Office format the user opened by design. The questions that guard work stay on: unsaved changes on close,
    # read-only and locked files, and macros (off above). Only this dedicated profile; no other LibreOffice is touched.
    ("/org.openoffice.Office.Common/Save/Document", "WarnAlienFormat", "false"),
)


# The restricted visible editor alone (owner decision 2026-12-14, ADR 0005 addendum). With DisableActiveContent on,
# LibreOffice does not load its own charts either, and saving then DROPS the charts a file already had. The documented
# scope of the setting is embedded OLE objects and DDE; the validator refuses files carrying those before they are
# opened, link updates stay "never", macros stay off and the process keeps its restricted token.
EDITOR_SETTINGS: tuple[tuple[str, str, str], ...] = tuple(
    (path, name, "false" if name == "DisableActiveContent" else value) for path, name, value in SETTINGS
)


def _item(path: str, name: str, value: str) -> str:
    return (
        f"<item oor:path={quoteattr(path)}><prop oor:name={quoteattr(name)} oor:op=\"fuse\">"
        f"<value>{escape(value)}</value></prop></item>"
    )


def _existing_items(target: Path) -> list[str]:
    """Keeps a user's other preferences. An unreadable file is replaced."""
    if not target.is_file():
        return []
    try:
        root = ET.fromstring(target.read_bytes())  # noqa: S314 - our own profile file, no DTD processing
    except ET.ParseError:
        return []
    ours = {(path, name) for path, name, _ in SETTINGS}
    ET.register_namespace("oor", _OOR)
    kept = []
    for item in root.findall("item"):
        prop = item.find("prop")
        key = (item.get(f"{{{_OOR}}}path", ""), prop.get(f"{{{_OOR}}}name", "") if prop is not None else "")
        if key not in ours:
            kept.append(ET.tostring(item, encoding="unicode"))
    return kept


def write_hardened_profile(directory: Path, settings: tuple[tuple[str, str, str], ...] = SETTINGS) -> Path:
    """Call before LibreOffice starts with this profile; a running instance overwrites the file on exit."""
    user = directory / "user"
    user.mkdir(parents=True, exist_ok=True)
    target = user / "registrymodifications.xcu"
    items = [*_existing_items(target), *(_item(*setting) for setting in settings)]
    document = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<oor:items xmlns:oor="{_OOR}" xmlns:xs="http://www.w3.org/2001/XMLSchema" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n' + "\n".join(items) + "\n</oor:items>\n"
    )
    target.write_text(document, encoding="utf-8")
    return directory
