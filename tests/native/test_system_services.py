"""What the application asks of the system and of the real office engine outside an open document: a translation as a
PDF, a file shown in its folder, and a person's own templates under this account's real key."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.native import office_engine

HANDLER = """[Desktop Entry]
Type=Application
Name=Folder test
Exec={script} %u
MimeType=inode/directory;
"""
# The windows of File Explorer: the folder each one shows and what is selected in it.
SHOWN = """
$all = @((New-Object -ComObject Shell.Application).Windows() | Where-Object { $_.Document.Folder } | ForEach-Object {
  @{ folder = $_.Document.Folder.Self.Path; chosen = @($_.Document.SelectedItems() | ForEach-Object { $_.Path }) } })
ConvertTo-Json -Compress -Depth 4 -InputObject $all
"""
CLOSE = """(New-Object -ComObject Shell.Application).Windows() |
  Where-Object { $_.Document.Folder.Self.Path -eq $env:IOAI_SHOWN } | ForEach-Object { $_.Quit() }"""


class SystemServices(unittest.TestCase):
    def setUp(self):
        import django

        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.desktop")
        django.setup()
        from django.test import override_settings

        from core.private_dirs import ensure_private_directory

        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.data = ensure_private_directory(self.folder / "data")
        self.enterContext(override_settings(IOAI_DATA_DIR=str(self.data)))

    @unittest.skipUnless(office_engine.AVAILABLE, office_engine.NEEDED)
    def test_a_translation_is_saved_as_a_pdf(self):
        from pypdf import PdfReader

        from engine import mac_documents, translate_views

        target = self.folder / "out.pdf"
        with patch.object(mac_documents, "paths", return_value=office_engine.paths()):
            translate_views._write({"format": "pdf", "text": "अवकाश सूचना\nCard number 42"}, target)
        pages = PdfReader(target).pages
        text = pages[0].extract_text()
        self.assertEqual(len(pages), 1)
        self.assertIn("Card number 42", text)
        self.assertRegex(text, "[अ-ह]")

    def reveal(self, path: Path) -> int:
        """The request that "Show in folder" sends, for a file in the list of recent files."""
        from django.utils import timezone
        from rest_framework.test import APIRequestFactory

        from engine import views
        from jobs.database import configure, open_database
        from jobs.models import RecentFile

        open_database(self.data)
        self.addCleanup(configure, None)
        entry = RecentFile.objects.create(path=str(path), name=path.name, opened_at=timezone.now())
        view = views.RecentRevealView()
        request = view.initialize_request(APIRequestFactory().post("/", {"recent_id": entry.pk}, format="json"))
        with patch.object(views, "_service", object()):
            return int(view.post(request).status_code)

    @unittest.skipUnless(sys.platform == "win32", "NOT RUN: Windows only")
    def test_file_explorer_shows_the_folder_with_the_file_selected(self):
        place = self.folder / "Reports & letters, 2027"  # characters that a command line would take apart
        place.mkdir()
        file = place / "letter (1).docx"
        file.write_bytes(b"not opened")
        shell = [str(Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"), "-NoProfile",
                 "-Command"]
        self.addCleanup(subprocess.run, [*shell, CLOSE], env={**os.environ, "IOAI_SHOWN": str(place)}, check=False)
        self.assertEqual(self.reveal(file), 200)
        reply, found, end = "", [], time.monotonic() + 30
        while time.monotonic() < end:
            reply = subprocess.run([*shell, SHOWN], capture_output=True, text=True, check=False).stdout  # noqa: S603
            found = [item for item in json.loads(reply or "[]") if Path(item["folder"]) == place]
            if found and found[0]["chosen"]:
                break
            time.sleep(0.5)
        if found and not found[0]["chosen"]:
            reply += self.other_ways(file, shell)
        self.assertEqual([Path(name) for item in found for name in item["chosen"]], [file],
                         f"File Explorer shows: {reply}")

    def other_ways(self, file: Path, shell: list[str]) -> str:
        """Only to learn more after a failure: whether asking again, or asking in another way, selects the file."""
        import ctypes

        from engine import windows_shell

        place = {**os.environ, "IOAI_SHOWN": str(file.parent)}

        def look(name: str) -> str:
            time.sleep(4)
            return f"\n{name}: " + subprocess.run([*shell, SHOWN], capture_output=True, text=True,  # noqa: S603
                                                   check=False).stdout

        def close() -> None:
            subprocess.run([*shell, CLOSE], env=place, check=False)  # noqa: S603
            time.sleep(2)

        def apart() -> None:
            """The folder and the file as two names."""
            windows, address = ctypes.WinDLL("shell32"), ctypes.c_void_p
            windows.ILCreateFromPathW.argtypes, windows.ILCreateFromPathW.restype = [ctypes.c_wchar_p], address
            windows.ILFindLastID.argtypes, windows.ILFindLastID.restype = [address], address
            windows.SHOpenFolderAndSelectItems.argtypes = [address, ctypes.c_uint, address, ctypes.c_uint32]
            with windows_shell._com(windows_shell._ONE_THREAD):
                folder = windows.ILCreateFromPathW(str(file.parent))
                item = windows.ILCreateFromPathW(str(file))
                child = (address * 1)(windows.ILFindLastID(item))
                windows.SHOpenFolderAndSelectItems(folder, 1, child, 0)
                time.sleep(2)

        windows_shell.show_in_folder(file)
        said = look("asked again")
        close()
        apart()
        said += look("two names, and waiting")
        close()
        subprocess.Popen(f'explorer.exe /select,"{file}"')  # noqa: S603 - the test's own file
        return said + look("command line")

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("xdg-open"), "NOT RUN: Linux with xdg-open only")
    def test_the_file_manager_is_given_the_folder(self):
        """The system's own xdg-open, with a program in place of the file manager that writes down what it is given."""
        place = self.folder / "Reports & letters, 2027"
        place.mkdir()
        (place / "letter (1).docx").write_bytes(b"not opened")
        said, script = self.folder / "said", self.folder / "manager.sh"
        script.write_text(f'#!/bin/sh\nprintf "%s" "$1" > "{said}"\n')
        script.chmod(0o700)
        applications = self.folder / "share/applications"
        applications.mkdir(parents=True)
        (applications / "folder-test.desktop").write_text(HANDLER.format(script=script))
        (applications / "mimeapps.list").write_text("[Default Applications]\ninode/directory=folder-test.desktop\n")
        alone = {"XDG_DATA_HOME": str(self.folder / "share"), "XDG_CONFIG_HOME": str(self.folder / "config"),
                 "XDG_CURRENT_DESKTOP": "", "DESKTOP_SESSION": "", "DISPLAY": ":0"}
        with patch.dict(os.environ, alone):
            self.assertEqual(self.reveal(place / "letter (1).docx"), 200)
        end = time.monotonic() + 10
        while not said.exists() and time.monotonic() < end:
            time.sleep(0.1)
        self.assertIn(said.read_text(), (str(place), place.as_uri()))

    @unittest.skipIf(sys.platform == "darwin", "NOT RUN: a Mac keeps this key in the person's Keychain")
    def test_own_templates_open_again_with_the_key_of_this_account(self):
        from PIL import Image

        from engine import mac_templates

        picture = io.BytesIO()
        Image.new("RGB", (96, 123), "white").save(picture, "PNG")
        uid = mac_templates.Store(self.data).add("writer", "My letter", b"a document", picture.getvalue())
        again = mac_templates.Store(self.data)
        # `read` also checks the document; that is shown with real ones in test_mac_ribbon.
        self.assertEqual(again._open(again._path("writer", uid))[:2], ("My letter", b"a document"))
        self.assertEqual([item["name"] for item in again.entries()[0]], ["My letter"])
        stored = next((self.data / "templates").iterdir())
        self.assertNotIn(b"a document", stored.read_bytes())
        changed = bytearray(stored.read_bytes())
        changed[-1] ^= 1
        stored.write_bytes(changed)
        with self.assertRaises(Exception):  # noqa: B017 - which error says so belongs to the library
            again._open(again._path("writer", uid))


if __name__ == "__main__":
    unittest.main()
