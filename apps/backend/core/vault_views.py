"""Secure Locker vault API. Files come from and go to the operating system's dialogs; the page never sees a path. The
password is used once, never stored or logged; the unlocked state lives only in this process and locks by itself."""

import logging
import threading
from pathlib import Path
from typing import Any

from django.conf import settings
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import document_views, editions
from core.document_access import GRANTS, AccessError, validate_output_path
from core.errors import error_response, reason_response
from core.locker import LockerError
from core.locker_views import LOCKABLE
from core.logging_config import log_event
from core.vault import IDLE_CHOICES, Vault

logger = logging.getLogger("ioai.vault")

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


class VaultPasswordSerializer(serializers.Serializer[Any]):
    password = serializers.CharField(max_length=200, trim_whitespace=False)


class VaultItemSerializer(serializers.Serializer[Any]):
    id = serializers.RegexField(r"^[0-9a-f]{32}$")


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
    }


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


class VaultImportView(GenericAPIView[Any]):
    """Asks which file, then encrypts it into the vault. The original is only read."""

    serializer_class = VaultEmptySerializer

    def post(self, request: Request) -> Any:
        if _data(VaultEmptySerializer, request) is None:
            return error_response(request._request, 400)
        refused = editions.refusal(request, "locker")
        if refused is not None:
            return refused
        vault = current_vault()
        if not vault.unlocked():
            return reason_response(request._request, 409, "vault_locked")
        picker = document_views.any_picker()
        if picker is None:
            return error_response(request._request, 503)
        if not document_views.dialog_lock.acquire(blocking=False):
            return error_response(request._request, 429)
        try:
            chosen = picker()
            if chosen is None:
                return Response({"imported": False, "name": None})
            grant = GRANTS.grant(chosen, LOCKABLE)
            source = GRANTS.resolve(grant.document_id)
            vault.add(source, grant.name)
        except AccessError as error:
            return reason_response(request._request, 400, error.code)
        except LockerError as error:
            return _refuse(request, error)
        except OSError:
            return reason_response(request._request, 500, "save_failed")
        finally:
            document_views.dialog_lock.release()
        log_event(logger, "vault_item_added")
        return Response({"imported": True, "name": grant.name}, status=201)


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
