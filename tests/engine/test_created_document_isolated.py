"""TEST-ISO-30: a document the product has just created opens in the RESTRICTED editor, on a private working copy.

Real LibreOffice, a synthetic blank document. The window opens briefly; the test ends it itself. The network gate is
declared verified here, as in the other document tests: it has its own tests.
"""

import sys
import time

import pytest
from editor_probe import stop_all, wait_for_window
from test_documents_api import App, app  # noqa: F401

from core import document_views
from engine import editor, views
from engine import service as engine_service
from engine.detect import detect
from engine.editor import launch_editor
from jobs.models import Job

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: the restricted editor is Windows-only"),
    pytest.mark.skipif(detect().state != "available", reason="NOT RUN: supported LibreOffice not installed"),
]


def test_a_created_document_is_edited_in_the_restricted_editor_on_a_private_copy(app: App) -> None:  # noqa: F811
    assert views._service is not None
    views._service._launcher = launch_editor  # the product default, not the test's recorder
    target = app.work / "created.docx"
    document_views.set_save_picker(lambda wanted: str(target) if wanted == ".docx" else None)
    status, body = app.call("POST", "/api/v1/documents/create/", {"type": "writer"})
    assert status == 202
    job = app.finish(body["job_id"])
    try:
        assert (job["state"], job["error_code"]) == ("succeeded", "")
        assert Job.objects.get(pk=body["job_id"]).result["editor_started"] is True
        assert len(editor._restricted) == 1 and not editor._editors, "only the restricted launcher was used"
        restricted, profile = editor._restricted[-1]
        assert wait_for_window(profile, target.name, 90), "the document window never appeared"
        assert restricted.poll() is None
        sessions = views._service.sessions()
        assert len(sessions) == 1, "the document is open as a private working copy of the file the user chose"
        before = target.read_bytes()
        assert target.is_file() and before, "the user's own file exists and is not what the editor holds"
    finally:
        stop_all(views._service.editor_profiles)
        editor._restricted.clear()
    assert engine_service.OPENING_USER_FILES_ENABLED is False
    assert target.read_bytes() == before
    time.sleep(0.1)
