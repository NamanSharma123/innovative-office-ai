"""Synthetic Windows IPC checks. No LibreOffice, firewall changes or interaction with other programs."""

import ctypes
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

import psutil
import pytest

from engine.detect import Engine
from engine.embed.agent import AgentError, EditorAgent, InstancePipeLock, listening_endpoints
from engine.embed.session import EmbeddedSession, SessionError

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows named pipes")


@pytest.mark.parametrize("correct_server", [True, False])
def test_pipe_acl_requires_the_expected_process(tmp_path: Path, correct_server: bool) -> None:
    lock = InstancePipeLock(tmp_path)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateNamedPipeW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    pipe = kernel.CreateNamedPipeW(lock.path, 3 | 0x80000, 0, 1, 4096, 4096, 0, None)
    assert pipe != wintypes.HANDLE(-1).value
    try:
        lock.expect(os.getpid() if correct_server else os.getpid() + 1)
        lock.start()
        deadline = time.monotonic() + 3
        while not lock.failed and not lock.locked.wait(0.01) and time.monotonic() < deadline:
            pass
        assert lock.locked.is_set() == correct_server
        assert lock.failed != correct_server
        lock.expect(os.getpid() + 2)
        assert not lock.locked.is_set()
    finally:
        lock.close()
        kernel.CloseHandle(pipe)


def test_unreadable_sockets_are_not_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    def denied(pid: int) -> None:
        raise psutil.AccessDenied(pid)

    monkeypatch.setattr(psutil, "Process", denied)
    with pytest.raises(AgentError, match="editor_not_isolated"):
        listening_endpoints(os.getpid())


def test_new_document_rechecks_warm_editor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agent = EditorAgent(tmp_path, tmp_path)
    try:
        agent.pipe_lock.expect(os.getpid())
        agent.pipe_lock.locked.set()
        monkeypatch.setattr("engine.embed.agent.listening_endpoints", lambda pid: 1)
        with pytest.raises(AgentError, match="editor_not_isolated"):
            agent.call("new", {"kind": "writer"})
    finally:
        agent.close()


def test_closed_spare_cannot_start_late(tmp_path: Path) -> None:
    session = EmbeddedSession(Engine("missing"), tmp_path, tmp_path, lambda: None, lambda _: pytest.fail())
    session.close()
    with pytest.raises(SessionError, match="editor_ended"):
        session.prepare()
    assert not session.folder.exists()


def test_previous_process_cannot_signal_readiness_or_queue_save(tmp_path: Path) -> None:
    agent = EditorAgent(tmp_path, tmp_path)
    try:
        reader, writer = os.pipe()
        with os.fdopen(writer, "wb") as stream:
            stream.write(b'{"event":"connected"}\n{"event":"request","name":"save"}\n')
        agent._read(reader, -1)
        assert not agent._connected.is_set()
        assert agent.take_request() is None
    finally:
        agent.close()


def test_instance_name_must_be_absent_before_resume(tmp_path: Path) -> None:
    lock = InstancePipeLock(tmp_path)
    lock.require_unused_name()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateNamedPipeW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    pipe = kernel.CreateNamedPipeW(lock.path, 3 | 0x80000, 0, 1, 4096, 4096, 0, None)
    assert pipe != wintypes.HANDLE(-1).value
    try:
        with pytest.raises(OSError, match="instance pipe"):
            lock.require_unused_name()
    finally:
        kernel.CloseHandle(pipe)
    lock.require_unused_name()


def test_monitor_refuses_real_loopback_listener(tmp_path: Path) -> None:
    import socket

    agent = EditorAgent(tmp_path, tmp_path)
    try:
        agent.pipe_lock.expect(os.getpid())
        agent.pipe_lock.locked.set()
        agent._connected.set()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            assert listening_endpoints(os.getpid()) >= 1
            with pytest.raises(AgentError, match="editor_not_isolated"):
                agent.verify_running()
    finally:
        agent.close()
