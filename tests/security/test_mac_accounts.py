"""Two accounts of one Mac. Each runs the real service in its own process with its own home folder and its own key.

macOS keeps one Keychain for each account; here each account has a different key in its place. A second real account
needs an administrator and is NOT RUN here: what stands in for it is that no file or folder grants others anything.
"""

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mac folders and Keychain")
ROOT = Path(__file__).resolve().parents[2]
CODE = r"""
import json, os, sys, tempfile
from pathlib import Path
os.umask(0o077)  # as the launcher does before anything else
name, act = sys.argv[1:3]
import django
django.setup()
from engine import mac_checkpoints, mac_live, mac_templates
from engine.assistant_history import History
from core.vault import Vault
from core.private_dirs import ensure_private_directory
from ioai_launcher import app_dirs
from ioai_launcher.server import LocalServer
from jobs import recent
asked = []
def key(service, create):
    asked.append(service)
    return (name.encode() * 32)[:32]
mac_checkpoints.keychain_key = key
data = app_dirs.data_directory()
server = LocalServer(data, logs_directory=app_dirs.log_directory())
session = server.start()
temporary = ensure_private_directory(ensure_private_directory(app_dirs.cache_directory()) / "tmp")
uid, talk = "a" * 32, "b" * 32
copies, templates = mac_checkpoints.Store(data), mac_templates.Store(data)
history, vault = History(data / "assistant-history"), Vault(data / "locker-vault")
out = {"data": str(data), "logs": str(app_dirs.log_directory()), "cache": str(app_dirs.cache_directory()),
       "temporary": tempfile.gettempdir(), "token": session.token}
if act == "make":
    import io
    from PIL import Image
    picture = io.BytesIO()
    Image.new("RGB", (960, 1230), "white").save(picture, "PNG")
    secret = Path(sys.argv[3])
    secret.write_text("salary of " + name)
    recent.record_export(secret)
    copies.write("writer", uid, b"unsaved words of " + name.encode())
    templates.add("writer", "Letter of " + name, b"document of " + name.encode(), picture.getvalue())
    history.append(talk, {"user": "question of " + name, "assistant": "answer"})
    vault.create("a long password of " + name)
    vault.add(secret, "salary.txt")
    vault.lock()
    with tempfile.NamedTemporaryFile(delete=False) as file:
        file.write(b"temporary words of " + name.encode())
def attempt(what):
    try:
        return what()
    except Exception as error:
        return "refused: " + type(error).__name__
out["recent"] = [entry.name if hasattr(entry, "name") else str(entry.path) for entry in recent.recent_files()]
out["copy"] = attempt(lambda: copies.read("writer", uid).decode())
out["templates"] = attempt(lambda: [entry.get("name") for entry in templates.entries()[0]])
out["history"] = history.read(talk) and history.read(talk)["title"]
out["vault"] = vault.exists() and attempt(lambda: vault.unlock("a long password of " + name) or "open")
out["services"] = sorted(set(asked))
server.stop()
print("RESULT" + json.dumps(out))
"""

# The product replaces the usual report of an unexpected error with a log line without details.
GUARD = """
import sys, traceback
code = sys.argv.pop(1)
try:
    exec(compile(code, "account", "exec"))
except Exception:
    print(traceback.format_exc())
"""


def account(home: Path, name: str, act: str, *more: str) -> dict[str, Any]:
    environment = {"PATH": "/usr/bin:/bin", "HOME": str(home), "CFFIXED_USER_HOME": str(home), "LANG": "en_US.UTF-8",
                   "PYTHONPATH": f"{ROOT / 'apps/backend'}:{ROOT / 'apps/desktop'}",
                   "TMPDIR": str(home), "DJANGO_SETTINGS_MODULE": "config.settings.desktop"}
    done = subprocess.run([sys.executable, "-c", GUARD, CODE, name, act, *more], env=environment,  # noqa: S603 - this file
                          capture_output=True, text=True, timeout=60)
    assert "RESULT" in done.stdout, (done.stdout + done.stderr)[-1500:]
    found: dict[str, Any] = json.loads(done.stdout.split("RESULT", 1)[1])
    return found


@pytest.fixture(scope="module")
def accounts(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path, dict[str, Any], dict[str, Any]]:
    root = tmp_path_factory.mktemp("Users").resolve()
    asha, ravi = root / "asha", root / "ravi"
    asha.mkdir()
    ravi.mkdir()
    return asha, ravi, account(asha, "asha", "make", str(asha / "salary.txt")), account(ravi, "ravi", "look")


def test_everything_is_in_the_accounts_own_library(accounts: tuple[Path, Path, dict[str, Any], dict[str, Any]]) -> None:
    asha, ravi, first, second = accounts
    for home, found in ((asha, first), (ravi, second)):
        library = home / "Library"
        assert Path(found["data"]).resolve() == library / "Application Support/InnovativeOfficeAI"
        assert Path(found["logs"]).resolve() == library / "Logs/InnovativeOfficeAI"
        assert Path(found["cache"]).resolve() == library / "Caches/InnovativeOfficeAI"
        assert Path(found["temporary"]).resolve().is_relative_to(library)
        assert (home / "Library/Logs/InnovativeOfficeAI/app.log").is_file()
    assert first["token"] != second["token"]


def test_a_second_account_starts_with_nothing_of_the_first(
    accounts: tuple[Path, Path, dict[str, Any], dict[str, Any]],
) -> None:
    _, _, first, second = accounts
    assert first["recent"] and first["copy"] == "unsaved words of asha" and first["templates"] == ["Letter of asha"]
    assert first["history"] == "question of asha" and first["vault"] == "open"
    assert second["recent"] == [] and second["copy"].startswith("refused") and second["templates"] == []
    assert second["history"] is None and second["vault"] is False


def test_no_file_or_folder_grants_other_accounts_anything(
    accounts: tuple[Path, Path, dict[str, Any], dict[str, Any]],
) -> None:
    asha, _, first, _ = accounts
    places = [Path(first[name]) for name in ("data", "logs", "cache")]
    seen = 0
    for place in places:
        for item in (place, *place.rglob("*")):
            about = item.lstat()
            assert about.st_uid == os.getuid(), item
            assert stat.S_IMODE(about.st_mode) & 0o077 == 0, item
            seen += 1
    assert seen > 15


def test_files_of_one_account_copied_into_another_stay_closed(
    accounts: tuple[Path, Path, dict[str, Any], dict[str, Any]], tmp_path: Path,
) -> None:
    """As an administrator or a backup could do. The other account's key does not open them."""
    asha = accounts[0]
    ravi = tmp_path.resolve() / "ravi"
    ravi.mkdir()
    shutil.copytree(asha / "Library", ravi / "Library")
    found = account(ravi, "ravi", "look")
    assert found["copy"].startswith("refused") and found["templates"] in ([], [None]) and found["history"] is None
    assert found["vault"].startswith("refused")


def test_what_is_personal_is_not_readable_on_the_disk(
    accounts: tuple[Path, Path, dict[str, Any], dict[str, Any]],
) -> None:
    asha, _, first, _ = accounts
    data = Path(first["data"])
    for folder in ("live-recovery", "templates", "assistant-history", "locker-vault"):
        files = [item for item in (data / folder).rglob("*") if item.is_file()]
        assert files, folder
        for item in files:
            assert b"asha" not in item.read_bytes(), item
    for item in Path(first["logs"]).rglob("*"):
        text = item.read_bytes()
        assert b"salary" not in text and b"question of" not in text and first["token"].encode() not in text


def test_each_kind_of_secret_has_its_own_keychain_entry(
    accounts: tuple[Path, Path, dict[str, Any], dict[str, Any]],
) -> None:
    services = accounts[2]["services"]
    assert len(services) >= 2 and all(name.startswith("com.innovativeofficeai.") for name in services)
