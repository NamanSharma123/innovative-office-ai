"""Keys in the login keyring of a Linux desktop, by the freedesktop.org Secret Service interface.

GNOME Keyring, KWallet and KeePassXC offer it on the person's own session bus; GLib, which the window already needs,
speaks it. Nothing leaves this computer. The key crosses the bus unencrypted ("plain"): the bus belongs to this account,
and any program that may listen on it could ask the keyring itself. A desktop without a keyring, or one where the
person declines to open it, raises ValueError, and the caller goes on with the password.
"""

import base64
import contextlib
import secrets
import time
from typing import Any

_BUS, _ROOT = "org.freedesktop.secrets", "/org/freedesktop/secrets"
_FACE = "org.freedesktop.Secret"
_CALL_MS = 10_000
PROMPT_SECONDS = 90  # the keyring may ask the person for its password


class _Keyring:
    def __init__(self) -> None:
        from gi.repository import Gio, GLib

        self.gio, self.glib = Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

    def call(self, path: str, face: str, method: str, form: str = "()", *given: Any, name: str = _BUS) -> Any:
        return self.bus.call_sync(name, path, face, method, self.glib.Variant(form, given), None,
                                  self.gio.DBusCallFlags.NONE, _CALL_MS, None).unpack()

    def offered(self) -> bool:
        bus = ("/org/freedesktop/DBus", "org.freedesktop.DBus")
        return any(_BUS in self.call(*bus, method, name="org.freedesktop.DBus")[0]
                   for method in ("ListNames", "ListActivatableNames"))

    def ask(self, prompt: str) -> None:
        """Shows the keyring's own question, if it has one, and waits for the person."""
        if prompt == "/":
            return
        context = self.glib.MainContext.new()
        context.push_thread_default()
        answers: list[bool] = []
        try:
            watch = self.bus.signal_subscribe(
                _BUS, f"{_FACE}.Prompt", "Completed", prompt, None, self.gio.DBusSignalFlags.NONE,
                lambda *signal: answers.append(bool(signal[5].unpack()[0])))
            try:
                self.call(prompt, f"{_FACE}.Prompt", "Prompt", "(s)", "")
                end = time.monotonic() + PROMPT_SECONDS
                while not answers and time.monotonic() < end:
                    if not context.iteration(False):
                        time.sleep(0.05)
            finally:
                self.bus.signal_unsubscribe(watch)
        finally:
            context.pop_thread_default()
        if answers != [False]:  # dismissed, or no answer
            raise ValueError("key unavailable")

    def collection(self) -> str:
        """The person's default keyring, opened."""
        path = str(self.call(_ROOT, f"{_FACE}.Service", "ReadAlias", "(s)", "default")[0])
        if path == "/":
            raise ValueError("key unavailable")
        self.ask(self.call(_ROOT, f"{_FACE}.Service", "Unlock", "(ao)", [path])[1])
        return path

    def items(self, collection: str, service: str) -> list[str]:
        return list(self.call(collection, f"{_FACE}.Collection", "SearchItems", "(a{ss})", {"service": service})[0])

    def session(self) -> str:
        return str(self.call(_ROOT, f"{_FACE}.Service", "OpenSession", "(sv)", "plain", self.glib.Variant("s", ""))[1])

    def read(self, item: str) -> bytes:
        session = self.session()
        try:
            value = self.call(item, f"{_FACE}.Item", "GetSecret", "(o)", session)[0][2]
        finally:
            self.call(session, f"{_FACE}.Session", "Close")
        return base64.b64decode(bytes(value), validate=True)

    def add(self, collection: str, service: str, key: bytes) -> None:
        session = self.session()
        try:
            about = {f"{_FACE}.Item.Label": self.glib.Variant("s", "Innovative Office AI"),
                     f"{_FACE}.Item.Attributes": self.glib.Variant("a{ss}", {"service": service})}
            # As text: some keyrings show or keep only text.
            secret = (session, b"", base64.b64encode(key), "text/plain")
            self.ask(self.call(collection, f"{_FACE}.Collection", "CreateItem", "(a{sv}(oayays)b)", about, secret,
                               True)[1])
        finally:
            self.call(session, f"{_FACE}.Session", "Close")


@contextlib.contextmanager
def _keyring() -> Any:
    """Every refusal of the keyring, whatever its words, is the same to the caller."""
    try:
        from gi.repository import GLib
    except ImportError as error:
        raise ValueError("key unavailable") from error
    try:
        yield _Keyring()
    except GLib.Error as error:
        raise ValueError("key unavailable") from error


def available() -> bool:
    """Whether this desktop offers a keyring. Asks the bus only; the person is not asked anything."""
    try:
        with _keyring() as keyring:
            return bool(keyring.offered())
    except ValueError:
        return False


def key(service: str, create: bool) -> bytes:
    with _keyring() as keyring:
        collection = keyring.collection()
        found = keyring.items(collection, service)
        if not found and create:
            keyring.add(collection, service, secrets.token_bytes(32))
            found = keyring.items(collection, service)
        if len(found) != 1:
            raise ValueError("key unavailable")
        value = bytes(keyring.read(found[0]))
    if len(value) != 32:
        raise ValueError("key unavailable")
    return value


def forget(service: str) -> None:
    with _keyring() as keyring:
        for item in keyring.items(keyring.collection(), service):
            keyring.ask(keyring.call(item, f"{_FACE}.Item", "Delete")[0])
