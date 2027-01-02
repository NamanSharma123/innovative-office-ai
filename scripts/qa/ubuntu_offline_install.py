"""Installs the offline kit on a bare Ubuntu 24.04 with no network, uses the application, upgrades and removes it.

    python scripts/qa/ubuntu_offline_install.py <kit folder> <folder for the pictures of the window>

The computer is a container without any network, Python, Git or Node.js; the application runs as an ordinary user.
It shares the build computer's kernel and has no desktop, so this is not a test on a real clean computer. A virtual
screen is added from a separate folder for the last step only. Generated files only.
"""

import json
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts" / "packaging"), str(ROOT / "apps" / "backend")]

from ubuntu_offline_kit import DOCKER, IMAGE, download  # noqa: E402

SLUG = "innovative-office-ai-preview"
PROGRAM = f"/opt/{SLUG}"
EXE = f"{PROGRAM}/InnovativeOfficeAI"
USER = "1500:1500"
failures = 0
# What a person chose before an upgrade: none of it is the default.
CHOICES = {"theme": "dark", "retention_hours": 48, "low_disk_gb": 3, "ribbon_compact": True}


def check(name: str, passed: bool, detail: str = "") -> None:
    global failures
    failures += not passed
    print(f"{'PASS' if passed else 'FAIL'} {name}" + ("" if passed else f": {detail[-1500:]}"), flush=True)


class Computer:
    def __init__(self, *folders: str) -> None:
        mounts = [part for folder in folders for part in ("-v", folder)]
        self.name = subprocess.run(  # noqa: S603 - fixed tool
            # The home folder is a volume on a real disk: the application refuses a container's layered one.
            [DOCKER, "run", "-d", "--rm", "--network", "none", "-v", "/home/person", *mounts, IMAGE, "sleep", "1200"],
            check=True, capture_output=True, text=True).stdout.strip()

    def run(self, *command: str, user: str = "0", send: str | None = None, timeout: int = 300,
            **environment: str) -> subprocess.CompletedProcess[str]:
        options = [part for key, value in environment.items() for part in ("-e", f"{key}={value}")]
        return subprocess.run(  # noqa: S603 - fixed tool, a container made above
            [DOCKER, "exec", "-i", "-u", user, *options, self.name, *command],
            input=send, capture_output=True, text=True, timeout=timeout, check=False)

    def close(self) -> None:
        subprocess.run([DOCKER, "kill", self.name], capture_output=True, check=False)  # noqa: S603


def make_inputs(folder: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(200, 100)
    writer.write(folder / "in.pdf")
    picture = Image.new("L", (1100, 220), 255)
    font = ImageFont.truetype("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 48)
    ImageDraw.Draw(picture).text((50, 70), "The office is open on Monday.", font=font, fill=0)
    picture.save(folder / "in.png")


def tools(computer: Computer) -> None:
    """Each tool in the installed program's own sandboxed worker, with the protocol the application uses."""
    def work(name: str, target: str, params: dict[str, object], sources: tuple[str, ...] = ()) -> str:
        job = f"/home/person/job-{name}"
        computer.run("mkdir", "-m", "700", job, user=USER)
        for source in sources:
            computer.run("cp", f"/inputs/{source}", job, user=USER)
        request = json.dumps({"target": target, "params": params, "workdir": job}).replace("JOB", job) + "\n"
        reply = computer.run(EXE, "--worker", "jobs.linux_worker", user=USER, send=request, HOME=job, TMPDIR=job,
                             IOAI_WORKER_MODULE="jobs.worker_main", IOAI_WORKER_JOB=job,
                             IOAI_WORKER_MEMORY=str(1024 ** 3))
        return f"{reply.stdout} {reply.stderr} " + computer.run("cat", f"{job}/result.json").stdout

    found = work("pdf", "engine.pdf:run", {"operation": "preview", "inputs": ["JOB/in.pdf"], "staging": "JOB",
                                           "options": {"page": 1}}, ("in.pdf",))
    check("installed PDF tool draws a page", '"page": 1' in found, found)
    found = work("ocr", "engine.ocr:recognize", {
        "image": "JOB/in.png", "language": "hin+eng", "program": "/usr/share/tesseract-ocr/5", "staging": "JOB",
        "language_dir": f"{PROGRAM}/_internal/language-data"}, ("in.png",))
    check("installed recognition reads a picture with Hindi and English", "office is open" in found, found)
    for direction, text in (("en-hi", "The office is open."), ("hi-en", "कार्यालय खुला है।")):
        found = work(direction, "engine.translate:translate", {
            "models": f"{PROGRAM}/_internal/translation-models", "direction": direction, "text": text,
            "staging": "JOB"})
        good = "office" in found if direction == "hi-en" else any("\u0900" <= letter <= "\u097f" for letter in found)
        check(f"installed translation {direction}", '"numbers_differ"' in found and good, found)


def editors(computer: Computer) -> None:
    """The installed engine draws and exports one document of each kind, closed in, as the application starts it."""
    from engine import mac_documents as office

    inside = f"{PROGRAM}/_internal"
    with tempfile.TemporaryDirectory() as raw:
        for index, kind in enumerate(office.KINDS):
            made = Path(raw) / kind
            made.mkdir()
            office._source(made, kind, "Title\nReport\nहिन्दी", "plain")
            source = next(made.iterdir())
            root, job = f"/home/person/office-{kind}", f"/home/person/office-{kind}/job"
            computer.run("sh", "-c", f"mkdir -m 700 {root} {job}; echo private > {root}/canary", user=USER)
            subprocess.run([DOCKER, "cp", str(source), f"{computer.name}:{job}/{source.name}"], check=True,  # noqa: S603
                           capture_output=True)
            computer.run("chown", "-R", USER, root)
            call = json.dumps([f"{inside}/libioai-office.so", f"{inside}/office-engine", job, "9", str(index), "0",
                               "pdf"])
            reply = computer.run("sh", "-c", f"cd {job} && exec {EXE} --worker jobs.linux_office", user=USER, HOME=job,
                                 TMPDIR=job, XDG_CACHE_HOME=job, XDG_CONFIG_HOME=job, USER="office", LANG="C.UTF-8",
                                 IOAI_OFFICE=call)
            files = computer.run("ls", job).stdout.split()
            check(f"installed {kind} draws and exports a document",
                  reply.returncode == 0 and {"page.raw", "output.pdf"} <= set(files),
                  f"{reply.returncode} {files} {reply.stderr}")


def going_back(computer: Computer, old: str, new: str) -> None:
    """After an upgrade, the older kit keeps its hands off unless it is told to go back."""
    def version() -> str:
        return computer.run("dpkg-query", "-W", "-f", "${Version}", SLUG).stdout

    reply = computer.run("sh", "/media/offline kit/Install.sh")
    check("the older kit does not replace a newer version by itself", reply.returncode == 3 and version() == new
          and "--go-back" in reply.stderr, f"{reply.returncode} {version()} {reply.stdout}{reply.stderr}")
    reply = computer.run("sh", "/media/offline kit/Install.sh", "--go-back")
    check("with --go-back the earlier version is installed again", reply.returncode == 0 and version() == old,
          f"{reply.returncode} {version()} {reply.stdout}{reply.stderr}")
    started(computer, "gone back")
    kept = json.loads(computer.run("cat", "/home/person/data/settings.json").stdout or "{}")
    mine = computer.run("cat", "/home/person/data/mine.txt").stdout
    check("the person's settings and files stay after going back", kept | CHOICES == kept and mine == "mine\n",
          f"{kept} {mine}")


def folders(computer: Computer) -> None:
    """Started without a folder of its own, the program follows the XDG rules and keeps its files from other people."""
    computer.run("useradd", "-m", "-u", "1600", "neighbour")
    for label, chosen, place in (
        ("XDG_DATA_HOME", {"XDG_DATA_HOME": "/home/person/elsewhere"}, "/home/person/elsewhere"),
        ("a relative XDG_DATA_HOME is ignored", {"XDG_DATA_HOME": "relative"}, "/home/person/.local/share"),
    ):
        reply = computer.run("sh", "-c", f"cd /home/person && {EXE} --check", user=USER, HOME="/home/person", **chosen)
        made = f"{place}/innovative-office-ai"
        found = computer.run("find", made, "-name", "app.sqlite3").stdout
        check(f"{label}: the files are there", '"ready": true' in reply.stdout and "app.sqlite3" in found,
              reply.stdout + reply.stderr + found)
        # Anything that the group or others may use, and what a second person on this computer can list.
        loose = computer.run("find", made, "-perm", "/077").stdout
        seen = computer.run("ls", made, user="1600:1600")
        check(f"{label}: only this person can open them", found != "" and not loose.strip() and seen.returncode != 0,
              loose + seen.stdout)
    left = computer.run("sh", "-c", "ls -d /home/person/relative; find /tmp /var/tmp -user person").stdout
    check("nothing is left in other places", not left.strip(), left)


def started(computer: Computer, label: str) -> None:
    reply = computer.run(EXE, "--check", "--isolation", "--data-dir", "/home/person/data", user=USER,
                         HOME="/home/person")
    try:
        state = json.loads(reply.stdout)
    except ValueError:
        state = {}
    check(f"{label}: starts, no network, as an ordinary user", state.get("ready") is True
          and state.get("clean_shutdown") is True and state.get("debug") is False, reply.stdout + reply.stderr)
    print("  ", reply.stdout.strip()[:600])

MOST_MEGABYTES = 1536  # the contract's provisional upper figure, 1.5 GB


def colours(picture: Path) -> int:
    """How many colours a screen picture of `xwd` holds. A window that never loaded has about four."""
    data = picture.read_bytes()
    header = struct.unpack(">25I", data[:100])
    start = header[0] + header[19] * 12  # the header with the window's name, then the colour table
    return len({pixel[0] for pixel in struct.iter_unpack("<I", data[start:start + header[12] * header[5]])})


def window(computer: Computer, pictures: Path) -> None:
    added = computer.run("sh", "-c", "dpkg -i /screen/*.deb 2>&1 | tail -5; command -v Xvfb xwininfo xwd").stdout
    shell = ("export HOME=/home/person LANG=C.UTF-8 DISPLAY=:7;"
             " Xvfb :7 -screen 0 1280x800x24 >/dev/null 2>&1 & sleep 2;"
             f" timeout -s INT 25 {PROGRAM}/start.sh > /home/person/window.log 2>&1 & sleep 18;"
             " DISPLAY=:7 xwininfo -root -tree; DISPLAY=:7 xwd -root -silent -out /home/person/window.xwd;"
             " ps -A -o args | grep -c '[I]nnovativeOfficeAI'")
    reply = computer.run("sh", "-c", shell, user=USER, LIBGL_ALWAYS_SOFTWARE="1")
    log = computer.run("cat", "/home/person/window.log").stdout
    subprocess.run([DOCKER, "cp", f"{computer.name}:/home/person/window.xwd", str(pictures)], check=False)  # noqa: S603
    picture = pictures / "window.xwd"
    found = colours(picture) if picture.is_file() else 0
    check("the installed window opens and shows its first screen",
          "Innovative Office AI" in reply.stdout and found > 1000,
          f"{found} colours\n" + added + reply.stdout + reply.stderr + log)


def main() -> int:
    kit, pictures = Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve()
    pictures.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as raw:
        inputs, screen, newer = (Path(raw) / name for name in ("inputs", "screen", "newer"))
        inputs.mkdir()
        Path(raw).chmod(0o755)
        make_inputs(inputs)
        download(screen, "xvfb", "x11-utils", "x11-apps", "procps")
        computer = Computer(f"{kit}:/media/offline kit:ro", f"{inputs}:/inputs:ro", f"{screen}:/screen:ro")
        try:
            reply = computer.run("sh", "-c", "cat /proc/net/dev | tail -n +3; command -v python3 git node curl wget")
            built = computer.run("sh", "-c", "command -v gcc cc g++ make cmake ld rustc cargo").stdout
            check("the computer has no developer tools", not built.strip(), built)
            check("the computer has no network, Python, Git or Node.js", reply.stdout.split(":")[0].strip() == "lo"
                  and "/" not in reply.stdout, reply.stdout)
            added = computer.run("useradd", "-m", "-u", "1500", "person")
            if added.returncode:
                raise SystemExit(added.stderr)
            computer.run("sh", "-c", "chown person:person /home/person && chmod 750 /home/person")
            before = time.monotonic()
            reply = computer.run("sh", "/media/offline kit/Install.sh")
            check("installs from the kit alone", reply.returncode == 0, reply.stdout + reply.stderr)
            print(f"   {time.monotonic() - before:.0f} seconds")
            if reply.returncode:
                return 1
            from package_inventory import problems

            copy = Path(raw) / "installed"
            subprocess.run([DOCKER, "cp", f"{computer.name}:{PROGRAM}", str(copy)], check=True)  # noqa: S603
            lacking = problems(copy)
            check("screens, templates, icons, fonts, licences and the list of parts are installed", not lacking,
                  str(lacking))
            shutil.rmtree(copy)
            size = int(computer.run("du", "-sm", PROGRAM).stdout.split()[0])
            check(f"the installed program takes {size} MB of the disk, at most {MOST_MEGABYTES}",
                  size <= MOST_MEGABYTES, str(size))
            started(computer, "installed")
            tools(computer)
            editors(computer)
            entry = computer.run("cat", f"/usr/share/applications/{SLUG}.desktop").stdout
            check("the menu entry points to the program", f"Exec=/{PROGRAM.strip('/')}/start.sh" in entry
                  and computer.run("test", "-x", f"{PROGRAM}/start.sh").returncode == 0, entry)
            folders(computer)  # before the window: its test screen leaves a folder of its own in /tmp
            window(computer, pictures)

            computer.run("sh", "-c", "echo mine > /home/person/data/mine.txt", user=USER)
            computer.run("sh", "-c", "umask 077; cat > /home/person/data/settings.json", user=USER,
                         send=json.dumps(CHOICES))
            shutil.copytree(kit, newer)
            upgrade(newer)
            computer.run("mkdir", "/newer")
            subprocess.run([DOCKER, "cp", f"{newer}/.", f"{computer.name}:/newer"], check=True)  # noqa: S603
            shutil.rmtree(newer)
            old = computer.run("dpkg-query", "-W", "-f", "${Version}", SLUG).stdout
            reply = computer.run("sh", "/newer/Install.sh")
            new = computer.run("dpkg-query", "-W", "-f", "${Version}", SLUG).stdout
            check("a newer kit upgrades it", reply.returncode == 0 and new == old + "+next", new + reply.stderr)
            started(computer, "upgraded")
            kept = json.loads(computer.run("cat", "/home/person/data/settings.json").stdout or "{}")
            check("the person's settings stay after an upgrade", kept | CHOICES == kept, str(kept))

            going_back(computer, old, new)
            reply = computer.run("apt-get", "remove", "-y", SLUG)
            left = computer.run("sh", "-c", f"ls -A {PROGRAM} /usr/share/applications/{SLUG}.desktop 2>/dev/null"
                                ).stdout
            check("removal takes the program and the menu entry away", reply.returncode == 0 and not left.strip(), left)
            check("the person's files stay", computer.run("cat", "/home/person/data/mine.txt").stdout == "mine\n"
                  and computer.run("test", "-f", "/home/person/data/db/app.sqlite3").returncode == 0)
        finally:
            computer.close()
    print("failures:", failures)
    return 1 if failures else 0


def upgrade(kit: Path) -> None:
    """The same program under a higher version number."""
    from ubuntu_offline_kit import sha256

    packages = kit / "packages"
    package = next(packages.glob(f"{SLUG}_*.deb"))
    tree = kit / "tree"
    subprocess.run(["/usr/bin/dpkg-deb", "-R", package, tree], check=True)  # noqa: S603
    control = tree / "DEBIAN" / "control"
    text = control.read_text(encoding="ascii")
    version = next(line for line in text.splitlines() if line.startswith("Version: "))
    control.write_text(text.replace(version, version + "+next"), encoding="ascii")
    package.unlink()
    subprocess.run(["/usr/bin/dpkg-deb", "--root-owner-group", "-Zgzip", "-z1", "--build", tree,  # noqa: S603
                    packages / f"{SLUG}_next_amd64.deb"], check=True, stdout=subprocess.DEVNULL)
    shutil.rmtree(tree)
    index = subprocess.run(["/usr/bin/dpkg-scanpackages", "--multiversion", "."], cwd=packages, check=True,  # noqa: S603
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    (packages / "Packages").write_bytes(index)
    (kit / "SHA256SUMS.txt").unlink()
    (kit / "SHA256SUMS.txt").write_text("".join(
        f"{sha256(file)}  {file.relative_to(kit).as_posix()}\n" for file in sorted(kit.rglob("*")) if file.is_file()
    ), encoding="ascii")


if __name__ == "__main__":
    sys.exit(main())
