"""Secure Locker vault API. Files come from and go to the operating system's dialogs; the page never sees a path. The
password is used once, never stored or logged; the unlocked state lives only in this process and locks by itself."""

import contextlib
import logging
import sys
import threading
from pathlib import Path
from typing import Any

from django.conf import settings
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views, editions, secret_service
from core.document_access import GRANTS, AccessError, validate_output_path
from core.errors import error_response, reason_response
from core.locker import LockerError
from core.locker_views import LOCKABLE
from core.logging_config import log_event
from core.vault import IDLE_CHOICES, Vault

logger = logging.getLogger("ioai.vault")

MAX_BATCH = 100

_lock = threading.Lock()
_vault: Vault | None = None


def current_vault() -> Vault:
    global _vault
    with _lock:
        if _vault is None:
            _vault = Vault(Path(settings.IOAI_DATA_DIR) / "locker-vault")
        return _vault


def set_vault(vault: Vault | None) -> None:
    global _vault
    with _lock:
        _vault = vault


class VaultStatusSerializer(serializers.Serializer[Any]):
    exists = serializers.BooleanField()
    unlocked = serializers.BooleanField()
    count = serializers.IntegerField()
    idle_minutes = serializers.IntegerField()
    seconds_left = serializers.IntegerField()
    retry_after = serializers.IntegerField()
    # "unavailable" where the computer has no supported key store.
    keychain = serializers.ChoiceField(choices=["unavailable", "off", "on"])


class VaultPasswordSerializer(serializers.Serializer[Any]):
    password = serializers.CharField(max_length=200, trim_whitespace=False)


class VaultItemSerializer(serializers.Serializer[Any]):
    id = serializers.RegexField(r"^[0-9a-f]{32}$")


class VaultKeychainSerializer(serializers.Serializer[Any]):
    enabled = serializers.BooleanField()


class VaultRemoveSerializer(VaultItemSerializer):
    confirm = serializers.BooleanField()


class VaultSettingsSerializer(serializers.Serializer[Any]):
    idle_minutes = serializers.ChoiceField(choices=list(IDLE_CHOICES))


class VaultEmptySerializer(serializers.Serializer[Any]):
    pass


def _data(serializer: type[serializers.Serializer[Any]], request: Request) -> dict[str, Any] | None:
    if not isinstance(request.data, dict):
        return None
    instance = serializer(data=request.data)
    if set(request.data) - set(instance.fields) or not instance.is_valid():
        return None
    return dict(instance.validated_data)


_STATUS = {
    "vault_locked": 409, "wrong_password": 401, "too_many_attempts": 429, "vault_exists": 409, "no_vault": 404,
    "keychain_off": 409, "keychain_refused": 401, "keychain_unavailable": 503,
    "unknown_item": 404, "item_missing": 404, "vault_full": 409, "file_too_large": 413,
}


def _refuse(request: Request, error: LockerError) -> Any:
    return reason_response(request._request, _STATUS.get(error.code, 422), error.code)


def _status(vault: Vault) -> dict[str, Any]:
    unlocked = vault.unlocked()
    return {
        "exists": vault.exists(), "unlocked": unlocked, "count": vault.count() if unlocked else 0,
        "idle_minutes": vault.idle_seconds // 60, "seconds_left": vault.seconds_left(),
        "retry_after": vault.retry_after(),
        "keychain": "unavailable" if not _key_store() else "on" if vault.remembered() else "off",
    }


KEYCHAIN_SERVICE = "com.innovativeofficeai.locker.v1"


def _key_store() -> bool:
    """The Keychain of a Mac, or the login keyring of a Linux desktop that has one."""
    return sys.platform == "darwin" or (sys.platform.startswith("linux") and secret_service.available())


def _device_key(create: bool) -> bytes:
    try:
        if sys.platform.startswith("linux"):
            return secret_service.key(KEYCHAIN_SERVICE, create)
        if sys.platform != "darwin":
            raise LockerError("keychain_unavailable")
        from engine.mac_checkpoints import keychain_key

        return keychain_key(KEYCHAIN_SERVICE, create)
    except (ImportError, ValueError) as error:
        raise LockerError("keychain_unavailable") from error


def _forget_device_key() -> None:
    if sys.platform == "darwin":
        from engine.mac_checkpoints import forget_keychain_key

        forget_keychain_key(KEYCHAIN_SERVICE)
    elif sys.platform.startswith("linux"):
        # The wrapped key is already gone, so a key left in a keyring that will not open unlocks nothing.
        with contextlib.suppress(ValueError):
            secret_service.forget(KEYCHAIN_SERVICE)


class VaultStatusView(GenericAPIView[Any]):
    serializer_class = VaultStatusSerializer

    def get(self, request: Request) -> Any:
        return Response(_status(current_vault()))


class VaultCreateView(GenericAPIView[Any]):
    serializer_class = VaultStatusSerializer

    def post(self, request: Request) -> Any:
        data = _data(VaultPasswordSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        refused = editions.refusal(request, "locker")
        if refused is not None:
            return refused
        vault = current_vault()
        try:
            vault.create(data["password"])
        except LockerError as error:
            return _refuse(request, error)
        except OSError:
            return reason_response(request._request, 500, "save_failed")
        log_event(logger, "vault_created")
        return Response(_status(vault), status=201)


class VaultUnlockView(GenericAPIView[Any]):
    serializer_class = VaultStatusSerializer

    def post(self, request: Request) -> Any:
        data = _data(VaultPasswordSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        vault = current_vault()
        try:
            vault.unlock(data["password"])
        except LockerError as error:
            log_event(logger, "vault_unlock_refused", logging.WARNING, error_code=error.code)
            return _refuse(request, error)
        log_event(logger, "vault_unlocked")
        return Response(_status(vault))


class VaultKeychainView(GenericAPIView[Any]):
    """Turns opening with this Mac's Keychain, or a Linux desktop's login keyring, on or off. On needs the open vault.
    Off removes the wrapped key and the entry in the key store."""

    serializer_class = VaultStatusSerializer

    def post(self, request: Request) -> Any:
        data = _data(VaultKeychainSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        vault = current_vault()
        try:
            if data["enabled"]:
                if not vault.unlocked():
                    raise LockerError("vault_locked")
                vault.remember(_device_key(True))
            else:
                vault.stop_remembering()
                _forget_device_key()
        except LockerError as error:
            return _refuse(request, error)
        except OSError:
            return reason_response(request._request, 500, "save_failed")
        log_event(logger, "vault_keychain_on" if data["enabled"] else "vault_keychain_off")
        return Response(_status(vault))


class VaultKeychainUnlockView(GenericAPIView[Any]):
    serializer_class = VaultStatusSerializer

    def post(self, request: Request) -> Any:
        if _data(VaultEmptySerializer, request) is None:
            return error_response(request._request, 400)
        vault = current_vault()
        try:
            if not vault.remembered():
                raise LockerError("keychain_off")
            vault.unlock_with(_device_key(False))
        except LockerError as error:
            log_event(logger, "vault_unlock_refused", logging.WARNING, error_code=error.code)
            return _refuse(request, error)
        except OSError:
            return reason_response(request._request, 500, "vault_damaged")
        log_event(logger, "vault_unlocked")
        return Response(_status(vault))


class VaultLockView(GenericAPIView[Any]):
    serializer_class = VaultStatusSerializer

    def post(self, request: Request) -> Any:
        if _data(VaultEmptySerializer, request) is None:
            return error_response(request._request, 400)
        vault = current_vault()
        vault.lock()
        log_event(logger, "vault_locked")
        return Response(_status(vault))


class VaultItemsView(GenericAPIView[Any]):
    serializer_class = VaultEmptySerializer

    def get(self, request: Request) -> Any:
        try:
            return Response({"items": current_vault().listing()})
        except LockerError as error:
            return _refuse(request, error)


class VaultRefusedFileSerializer(serializers.Serializer[Any]):
    name = serializers.CharField()
    reason = serializers.CharField()


class VaultImportResultSerializer(serializers.Serializer[Any]):
    imported = serializers.BooleanField()
    name = serializers.CharField(allow_null=True)
    added = serializers.ListField(child=serializers.CharField())
    refused = VaultRefusedFileSerializer(many=True)


class VaultImportView(GenericAPIView[Any]):
    """Asks which files, then encrypts each into the vault. The originals are only read. One file that cannot be added
    does not stop the others; each is reported."""

    serializer_class = VaultImportResultSerializer

    def post(self, request: Request) -> Any:
        if _data(VaultEmptySerializer, request) is None:
            return error_response(request._request, 400)
        refused = editions.refusal(request, "locker")
        if refused is not None:
            return refused
        vault = current_vault()
        if not vault.unlocked():
            return reason_response(request._request, 409, "vault_locked")
        many, single = document_views.many_picker(), document_views.any_picker()
        if many is None and single is None:
            return error_response(request._request, 503)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        added: list[str] = []
        problems: list[dict[str, str]] = []
        first: Any = None
        try:
            one = single() if many is None and single is not None else None
            chosen = many() if many is not None else [one] if one is not None else []
            if len(chosen) > MAX_BATCH:
                return reason_response(request._request, 422, "too_many_files")
            for raw in chosen:
                try:
                    grant = GRANTS.grant(raw, LOCKABLE)
                    vault.add(GRANTS.resolve(grant.document_id), grant.name)
                    added.append(grant.name)
                    continue
                except AccessError as error:
                    code, response = error.code, reason_response(request._request, 400, error.code)
                except LockerError as error:
                    code, response = error.code, _refuse(request, error)
                except OSError:
                    code, response = "save_failed", reason_response(request._request, 500, "save_failed")
                first = first or response
                problems.append({"name": Path(raw).name[:200], "reason": code})
        finally:
            document_views.dialog_lock.release()
        if added:
            log_event(logger, "vault_item_added", count=len(added))
        elif first is not None and len(problems) == 1:
            return first
        body = {"imported": bool(added), "name": added[0] if added else None, "added": added, "refused": problems}
        return Response(body, status=201 if added else 200)


class VaultExportView(GenericAPIView[Any]):
    """Asks where to save, then writes the decrypted file there after checking it against its recorded SHA-256."""

    serializer_class = VaultEmptySerializer

    def post(self, request: Request) -> Any:
        data = _data(VaultItemSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        vault = current_vault()
        try:
            names = {row["id"]: str(row["name"]) for row in vault.listing()}
            name = names.get(data["id"])
            if name is None:
                raise LockerError("unknown_item")
            suffix = Path(name).suffix.lower()
            saver = document_views.save_picker()
            if saver is None:
                return error_response(request._request, 503)
            if not document_views.dialog_lock.acquire(blocking=False):
                return error_response(request._request, 429)
            try:
                chosen = saver(suffix or ".bin")
            finally:
                document_views.dialog_lock.release()
            if chosen is None:
                return Response({"saved": False, "name": None})
            wanted = suffix or ".bin"
            target = validate_output_path(chosen, wanted, (wanted,))
            vault.export(data["id"], target)
        except AccessError as error:
            return reason_response(request._request, 409 if error.code == "target_exists" else 400, error.code)
        except LockerError as error:
            return _refuse(request, error)
        except FileExistsError:
            return reason_response(request._request, 409, "target_exists")
        except OSError:
            return reason_response(request._request, 500, "save_failed")
        log_event(logger, "vault_item_exported")
        return Response({"saved": True, "name": target.name})


class VaultVerifyView(GenericAPIView[Any]):
    serializer_class = VaultEmptySerializer

    def post(self, request: Request) -> Any:
        data = _data(VaultItemSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        try:
            current_vault().verify(data["id"])
        except LockerError as error:
            return _refuse(request, error)
        except OSError:
            return reason_response(request._request, 500, "save_failed")
        return Response({"verified": True})


class VaultRemoveView(GenericAPIView[Any]):
    serializer_class = VaultEmptySerializer

    def post(self, request: Request) -> Any:
        data = _data(VaultRemoveSerializer, request)
        if data is None or data["confirm"] is not True:
            return error_response(request._request, 400)
        try:
            current_vault().remove(data["id"])
        except LockerError as error:
            return _refuse(request, error)
        except OSError:
            return reason_response(request._request, 500, "save_failed")
        log_event(logger, "vault_item_removed")
        return Response({"removed": True})


class VaultSettingsView(GenericAPIView[Any]):
    serializer_class = VaultStatusSerializer

    def post(self, request: Request) -> Any:
        data = _data(VaultSettingsSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        vault = current_vault()
        try:
            vault.set_idle_minutes(int(data["idle_minutes"]))
        except LockerError as error:
            return _refuse(request, error)
        except OSError:
            return reason_response(request._request, 500, "save_failed")
        return Response(_status(vault))
