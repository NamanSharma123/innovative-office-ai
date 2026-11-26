"""P1-01 UNO probe. Run with LibreOffice's bundled python.exe only.

Usage: <LO>/program/python.exe -s -P -B uno_probe.py WORK_DIR, with PYTHON* variables removed from the
parent environment first. Do not use -I: LibreOffice's launcher locates uno through PYTHON* variables.
Starts a headless soffice with a dedicated profile and a named pipe (no TCP listener),
writes DOCX, XLSX and PPTX, reloads the DOCX with macros disabled, then terminates it.
"""
import json
import pathlib
import platform
import subprocess
import sys
import time
import uuid

import uno
from com.sun.star.beans import PropertyValue


def prop(name, value):
    item = PropertyValue()
    item.Name, item.Value = name, value
    return item


def main() -> int:
    work = pathlib.Path(sys.argv[1]).resolve()
    work.mkdir(parents=True, exist_ok=True)
    pipe = f"ioai-probe-{uuid.uuid4().hex}"
    soffice = pathlib.Path(sys.executable).parent / "soffice.exe"
    if not soffice.exists():
        soffice = pathlib.Path(uno.__file__).parent / "soffice.exe"
    process = subprocess.Popen([
        str(soffice), f"-env:UserInstallation={(work / 'profile').as_uri()}", "--headless", "--invisible",
        "--nologo", "--nodefault", "--norestore", "--nolockcheck", f"--accept=pipe,name={pipe};urp;",
    ])
    result: dict[str, object] = {"bundled_python": platform.python_version()}
    desktop = None
    try:
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
        deadline = time.monotonic() + 90
        while True:
            try:
                context = resolver.resolve(f"uno:pipe,name={pipe};urp;StarOffice.ComponentContext")
                break
            except Exception:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.5)
        desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
        hidden = (prop("Hidden", True), prop("MacroExecutionMode", 0))
        cases = [
            ("swriter", "probe.docx", "MS Word 2007 XML"),
            ("scalc", "probe.xlsx", "Calc MS Excel 2007 XML"),
            ("simpress", "probe.pptx", "Impress MS PowerPoint 2007 XML"),
        ]
        for factory, name, filter_name in cases:
            document = desktop.loadComponentFromURL(f"private:factory/{factory}", "_blank", 0, hidden)
            if factory == "swriter":
                document.Text.setString("UNO probe नमस्ते")
            elif factory == "scalc":
                sheet = document.Sheets.getByIndex(0)
                sheet.getCellByPosition(0, 0).setValue(2)
                sheet.getCellByPosition(1, 0).setFormula("=A1*21")
            target = work / name
            document.storeToURL(target.as_uri(), (prop("FilterName", filter_name),))
            document.close(True)
            result[name] = target.stat().st_size
        reopened = desktop.loadComponentFromURL((work / "probe.docx").as_uri(), "_blank", 0, hidden)
        result["reopen_text_ok"] = reopened.Text.getString() == "UNO probe नमस्ते"
        reopened.close(True)
    finally:
        if desktop is not None:
            try:
                desktop.terminate()
            except Exception as error:  # bridge may drop during shutdown
                result["terminate_note"] = type(error).__name__
        try:
            process.wait(timeout=60)
            result["soffice_exit"] = process.returncode
        except subprocess.TimeoutExpired:
            process.kill()
            result["soffice_exit"] = "killed after timeout"
    print(json.dumps(result))
    return 0 if result.get("reopen_text_ok") and result.get("soffice_exit") == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
