"""The guides name only screens, buttons and messages that the product really has."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUIDES = sorted((ROOT / "docs" / "guides").glob("*.md"))
SOURCES = ((ROOT / "apps" / "frontend" / "src", ("*.ts", "*.tsx")), (ROOT / "apps" / "desktop", ("*.py",)),
           (ROOT / "scripts" / "packaging", ("*.py",)),
           # Names such as "Save as DOCX" are put together on the page; this check finds and presses them there.
           (ROOT / "scripts" / "qa", ("editor_tour.py",)))


def plain(text: str) -> str:
    return " ".join(text.replace("&apos;", "'").replace("\\'", "'").split())


@pytest.fixture(scope="module")
def product() -> str:
    parts = [path.read_text(encoding="utf-8") for folder, kinds in SOURCES for kind in kinds
             for path in folder.rglob(kind) if ".test." not in path.name]
    return plain("\n".join(parts))


def test_all_five_guides_exist() -> None:
    assert [path.name for path in GUIDES] == [
        "ADMINISTRATOR-MANUAL.md", "INSTALLATION-GUIDE.md", "RELEASE-NOTES.md", "TROUBLESHOOTING.md", "USER-MANUAL.md"]


@pytest.mark.parametrize("name", ["USER-MANUAL.md", "TROUBLESHOOTING.md"])
def test_every_named_button_and_message_is_in_the_product(name: str, product: str) -> None:
    text = (ROOT / "docs" / "guides" / name).read_text(encoding="utf-8")
    # Bold names of more than five words are warnings of the guide itself.
    buttons = {item for item in re.findall(r"\*\*([^*]+)\*\*", text) if len(item.split()) <= 5}
    messages = set(re.findall(r'^\| "([^"]+)"', text, re.M))
    assert buttons and (messages or name == "USER-MANUAL.md")
    missing = sorted(item for item in buttons | messages if plain(item) not in product)
    assert missing == []


def test_setup_options_and_folders_are_the_real_ones() -> None:
    setup = (ROOT / "scripts" / "packaging" / "windows_setup.py").read_text(encoding="utf-8")
    guide = (ROOT / "docs" / "guides" / "ADMINISTRATOR-MANUAL.md").read_text(encoding="utf-8")
    options = re.findall(r"^\| `(--[a-z-]+)", guide, re.M)
    assert options and all(f'"{option}"' in setup for option in options)
    assert set(re.findall(r'add_argument\("(--[a-z-]+)"', setup)) == set(options)
    preview = (ROOT / "scripts" / "packaging" / "desktop_preview.py").read_text(encoding="utf-8")
    places = (ROOT / "docs" / "guides" / "INSTALLATION-GUIDE.md").read_text(encoding="utf-8")
    assert ".ioai-gtk-preview" in preview and "~/.ioai-gtk-preview" in places
    assert "InnovativeOfficeAI-Preview" in preview and r"%LOCALAPPDATA%\InnovativeOfficeAI-Preview" in places
