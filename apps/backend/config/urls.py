"""Root URL configuration. API routes are added under /api/v1/ as they are implemented."""

import sys

from django.conf import settings
from django.urls import URLPattern, URLResolver, path

from core import ui_assets
from core.document_views import DocumentPickView
from core.locker_views import LockerPickView, LockerRunView
from core.offline_views import (
    ModelRemoveView,
    OfflineImportView,
    OfflineStateView,
    UpdateBackView,
    UpdateInstallView,
)
from core.vault_views import (
    VaultCreateView,
    VaultExportView,
    VaultImportView,
    VaultItemsView,
    VaultKeychainUnlockView,
    VaultKeychainView,
    VaultLockView,
    VaultRemoveView,
    VaultSettingsView,
    VaultStatusView,
    VaultUnlockView,
    VaultVerifyView,
)
from core.views import HealthView, SystemResourcesView, launch, metrics_exposition
from engine.assistant_views import (
    AssistantAttachView,
    AssistantExportView,
    AssistantOutputView,
    AssistantRunView,
    AssistantStateView,
    ConversationDeleteView,
    ConversationDetailView,
    ConversationListView,
)
from engine.embed.views import (
    EditorActivateView,
    EditorCloseView,
    EditorCommandView,
    EditorExportPdfView,
    EditorOpenView,
    EditorOverlayView,
    EditorRecoveryDiscardView,
    EditorRecoveryListView,
    EditorRecoveryRestoreView,
    EditorRegionView,
    EditorSaveAsView,
    EditorSaveView,
    EditorStartView,
    EditorStatusView,
    EditorWarmView,
)
from engine.formula_views import FormulaBuildView
from engine.maintenance_views import SettingsView, StorageCleanView, StorageView
from engine.ocr_views import (
    OcrLookView,
    OcrPickView,
    OcrRunView,
    OcrSaveView,
    OcrStateView,
    OcrTextView,
)
from engine.pdf_views import PdfLookView, PdfOpenResultView, PdfPickView, PdfPrintView, PdfRunView, PdfStateView
from engine.protection_views import ProtectionCheckView, ProtectionSetupView, ProtectionView
from engine.translate_views import (
    TranslateDocumentView,
    TranslateRunView,
    TranslateSaveView,
    TranslateStateView,
    TranslateTextView,
)
from engine.views import (
    DocumentCreateView,
    DocumentOpenView,
    EngineView,
    GenerateDocumentView,
    MacroPolicyView,
    RecentDocumentsView,
    RecentDuplicateView,
    RecentFavoriteView,
    RecentForgetView,
    RecentLocateView,
    RecentPinView,
    RecentRevealView,
    RecoveryActionView,
    RecoveryListView,
    SessionActionView,
    SessionListView,
    SessionMacrosView,
    SessionModuleReadView,
    SessionModulesView,
)
from jobs.views import DatabaseBackupView, JobCancelView, JobDetailView, JobListView

urlpatterns: list[URLPattern | URLResolver] = [
    # Public UI shell, allow-listed by core.ui_assets. Routes use fixed templates in metrics labels.
    path("", ui_assets.serve, name="ui-index"),
    path("launch", launch, name="launch"),
    path("app", ui_assets.serve, name="ui-app"),
    path("app/", ui_assets.serve, name="ui-app-slash"),
    path("assets/<str:name>", ui_assets.serve, name="ui-asset"),
    path("api/v1/health/", HealthView.as_view(), name="health"),
    path("api/v1/documents/pick/", DocumentPickView.as_view(), name="documents-pick"),
    path("api/v1/documents/create/", DocumentCreateView.as_view(), name="documents-create"),
    path("api/v1/generate/document/", GenerateDocumentView.as_view(), name="generate-document"),
    path("api/v1/editor/documents/", EditorStartView.as_view(), name="editor-start"),
    path("api/v1/editor/status/", EditorStatusView.as_view(), name="editor-status"),
    path("api/v1/editor/region/", EditorRegionView.as_view(), name="editor-region"),
    path("api/v1/editor/overlay/", EditorOverlayView.as_view(), name="editor-overlay"),
    path("api/v1/editor/command/", EditorCommandView.as_view(), name="editor-command"),
    path("api/v1/editor/warm/", EditorWarmView.as_view(), name="editor-warm"),
    path("api/v1/editor/save/", EditorSaveView.as_view(), name="editor-save"),
    path("api/v1/editor/save-as/", EditorSaveAsView.as_view(), name="editor-save-as"),
    path("api/v1/editor/export-pdf/", EditorExportPdfView.as_view(), name="editor-export-pdf"),
    path("api/v1/editor/close/", EditorCloseView.as_view(), name="editor-close"),
    path("api/v1/editor/open/", EditorOpenView.as_view(), name="editor-open"),
    path("api/v1/editor/recovery/", EditorRecoveryListView.as_view(), name="editor-recovery"),
    path("api/v1/editor/recovery/restore/", EditorRecoveryRestoreView.as_view(), name="editor-recovery-restore"),
    path("api/v1/editor/recovery/discard/", EditorRecoveryDiscardView.as_view(), name="editor-recovery-discard"),
    path("api/v1/editor/activate/", EditorActivateView.as_view(), name="editor-activate"),
    path("api/v1/documents/open/", DocumentOpenView.as_view(), name="documents-open"),
    path("api/v1/documents/recent/", RecentDocumentsView.as_view(), name="documents-recent"),
    path("api/v1/documents/recent/pin/", RecentPinView.as_view(), name="documents-recent-pin"),
    path("api/v1/documents/recent/favorite/", RecentFavoriteView.as_view(), name="documents-recent-favorite"),
    path("api/v1/documents/recent/duplicate/", RecentDuplicateView.as_view(), name="documents-recent-duplicate"),
    path("api/v1/documents/recent/reveal/", RecentRevealView.as_view(), name="documents-recent-reveal"),
    path("api/v1/documents/recent/locate/", RecentLocateView.as_view(), name="documents-recent-locate"),
    path("api/v1/documents/recent/forget/", RecentForgetView.as_view(), name="documents-recent-forget"),
    path("api/v1/documents/sessions/", SessionListView.as_view(), name="documents-sessions"),
    path("api/v1/documents/recovery/", RecoveryListView.as_view(), name="documents-recovery"),
    path(
        "api/v1/documents/recovery/<str:action>/", RecoveryActionView.as_view(), name="documents-recovery-action"
    ),
    # The specific routes first: the generic action route would otherwise take /macros/ and /modules/.
    path(
        "api/v1/documents/sessions/<str:session_id>/modules/", SessionModulesView.as_view(),
        name="documents-session-modules",
    ),
    path(
        "api/v1/documents/sessions/<str:session_id>/modules/read/", SessionModuleReadView.as_view(),
        name="documents-session-module-read",
    ),
    path(
        "api/v1/documents/sessions/<str:session_id>/macros/", SessionMacrosView.as_view(),
        name="documents-session-macros",
    ),
    path(
        "api/v1/documents/sessions/<str:session_id>/<str:action>/", SessionActionView.as_view(),
        name="documents-session-action",
    ),
    path("api/v1/pdf/", PdfStateView.as_view(), name="pdf"),
    path("api/v1/pdf/pick/", PdfPickView.as_view(), name="pdf-pick"),
    path("api/v1/pdf/look/", PdfLookView.as_view(), name="pdf-look"),
    path("api/v1/pdf/run/", PdfRunView.as_view(), name="pdf-run"),
    path("api/v1/pdf/result/", PdfOpenResultView.as_view(), name="pdf-result"),
    path("api/v1/pdf/print/", PdfPrintView.as_view(), name="pdf-print"),
    path("api/v1/ocr/", OcrStateView.as_view(), name="ocr"),
    path("api/v1/ocr/pick/", OcrPickView.as_view(), name="ocr-pick"),
    path("api/v1/ocr/look/", OcrLookView.as_view(), name="ocr-look"),
    path("api/v1/ocr/run/", OcrRunView.as_view(), name="ocr-run"),
    path("api/v1/ocr/result/<slug:job_id>/", OcrTextView.as_view(), name="ocr-result"),
    path("api/v1/ocr/save/", OcrSaveView.as_view(), name="ocr-save"),
    path("api/v1/formulas/build/", FormulaBuildView.as_view(), name="formula-build"),
    path("api/v1/assistant/", AssistantStateView.as_view(), name="assistant"),
    path("api/v1/assistant/run/", AssistantRunView.as_view(), name="assistant-run"),
    path("api/v1/assistant/output/<slug:job_id>/", AssistantOutputView.as_view(), name="assistant-output"),
    path("api/v1/assistant/attach/", AssistantAttachView.as_view(), name="assistant-attach"),
    path("api/v1/assistant/export/", AssistantExportView.as_view(), name="assistant-export"),
    path("api/v1/assistant/conversations/", ConversationListView.as_view(), name="assistant-conversations"),
    # Before the identifier route, which would otherwise take "delete".
    path(
        "api/v1/assistant/conversations/delete/", ConversationDeleteView.as_view(),
        name="assistant-conversations-delete",
    ),
    path(
        "api/v1/assistant/conversations/<slug:conversation>/", ConversationDetailView.as_view(),
        name="assistant-conversation",
    ),
    path("api/v1/translate/", TranslateStateView.as_view(), name="translate"),
    path("api/v1/translate/run/", TranslateRunView.as_view(), name="translate-run"),
    path("api/v1/translate/document/", TranslateDocumentView.as_view(), name="translate-document"),
    path("api/v1/translate/result/<slug:job_id>/", TranslateTextView.as_view(), name="translate-result"),
    path("api/v1/translate/save/", TranslateSaveView.as_view(), name="translate-save"),
    path("api/v1/locker/pick/", LockerPickView.as_view(), name="locker-pick"),
    path("api/v1/locker/run/", LockerRunView.as_view(), name="locker-run"),
    path("api/v1/vault/", VaultStatusView.as_view(), name="vault"),
    path("api/v1/vault/create/", VaultCreateView.as_view(), name="vault-create"),
    path("api/v1/vault/unlock/", VaultUnlockView.as_view(), name="vault-unlock"),
    path("api/v1/vault/keychain/", VaultKeychainView.as_view(), name="vault-keychain"),
    path("api/v1/vault/keychain/unlock/", VaultKeychainUnlockView.as_view(), name="vault-keychain-unlock"),
    path("api/v1/vault/lock/", VaultLockView.as_view(), name="vault-lock"),
    path("api/v1/vault/items/", VaultItemsView.as_view(), name="vault-items"),
    path("api/v1/vault/import/", VaultImportView.as_view(), name="vault-import"),
    path("api/v1/vault/export/", VaultExportView.as_view(), name="vault-export"),
    path("api/v1/vault/verify/", VaultVerifyView.as_view(), name="vault-verify"),
    path("api/v1/vault/remove/", VaultRemoveView.as_view(), name="vault-remove"),
    path("api/v1/vault/settings/", VaultSettingsView.as_view(), name="vault-settings"),
    path("api/v1/offline/", OfflineStateView.as_view(), name="offline"),
    path("api/v1/offline/import/", OfflineImportView.as_view(), name="offline-import"),
    path("api/v1/offline/update/install/", UpdateInstallView.as_view(), name="offline-update-install"),
    path("api/v1/offline/update/back/", UpdateBackView.as_view(), name="offline-update-back"),
    path("api/v1/offline/models/remove/", ModelRemoveView.as_view(), name="offline-model-remove"),
    path("api/v1/macros/policy/", MacroPolicyView.as_view(), name="macros-policy"),
    path("api/v1/engine/", EngineView.as_view(), name="engine"),
    path("api/v1/protection/", ProtectionView.as_view(), name="protection"),
    path("api/v1/protection/check/", ProtectionCheckView.as_view(), name="protection-check"),
    path("api/v1/protection/setup/", ProtectionSetupView.as_view(), name="protection-setup"),
    path("api/v1/settings/", SettingsView.as_view(), name="settings"),
    path("api/v1/system/storage/", StorageView.as_view(), name="system-storage"),
    path("api/v1/system/storage/clean/", StorageCleanView.as_view(), name="system-storage-clean"),
    path("api/v1/system/backup/", DatabaseBackupView.as_view(), name="system-backup"),
    path("api/v1/jobs/", JobListView.as_view(), name="jobs"),
    path("api/v1/jobs/pages/<int:page>/", JobListView.as_view()),
    path("api/v1/jobs/<str:job_id>/", JobDetailView.as_view(), name="job-detail"),
    path("api/v1/jobs/<str:job_id>/cancel/", JobCancelView.as_view(), name="job-cancel"),
    path("api/v1/system/resources/", SystemResourcesView.as_view(), name="system-resources"),
]

if sys.platform in ("darwin", "linux", "win32"):
    from engine.mac_live import LiveOffice
    from engine.mac_templates import TemplatesView
    from engine.mac_workspace import Workspace

    urlpatterns.append(path("api/v1/macos/live/", LiveOffice.as_view(), name="mac-live"))
    urlpatterns.append(path("api/v1/macos/templates/", TemplatesView.as_view(), name="mac-templates"))
    urlpatterns.append(path("api/v1/macos/workspace/", Workspace.as_view(), name="mac-workspace"))

# Absent from the product profile; see config.settings.engineering.
if settings.IOAI_METRICS_EXPOSITION:
    urlpatterns.append(path("metrics", metrics_exposition, name="metrics"))

handler400 = "core.errors.bad_request"
handler403 = "core.errors.permission_denied"
handler404 = "core.errors.not_found"
handler500 = "core.errors.server_error"
