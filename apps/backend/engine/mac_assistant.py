"""ARM64 CPU inference with pinned b13056 binaries and a private, one-answer process."""
import os
import platform
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import psutil

from core.private_dirs import verify_private_directory
from engine import assistant
from engine.assistant_models import ModelSpec
from jobs import macos_worker
from jobs.registry import JobFailed

# Official llama-b13056-bin-macos-arm64.tar.gz, SHA-256
# e85d607fc55a8bc051df0238c930c7432756f93bf31623ad06a346dea1fc86b1.
# Each library is copied under the install name referenced by the executable.
RUNTIME = {
    "runtime/libggml-base.1.dylib": "240b162427e9ab01810cbb54e05e6bf2852253adb9e19b7ef62e7657990c103c",
    "runtime/libggml-blas.1.dylib": "4b9151acb5060111cb53a78b0e05ae12f713fb2aeb8f7932072ba4818d1e26bc",
    "runtime/libggml-cpu.1.dylib": "547cabafb36b9f1b006cf7d706c9f41504243ae9394e55f97827e20b0c5bc70f",
    "runtime/libggml-metal.1.dylib": "c2ab58fcfad9f73f83698166481369639a223328c5c960ee8c5bcfa5cc636385",
    "runtime/libggml-rpc.1.dylib": "c44f37da121750c6a0a241b462a4f2ebaa3d0a54fabdcd245925e437049fb110",
    "runtime/libggml.1.dylib": "584c41dd68ce78b360f4e979217b1510b4b95624de2374fbec8e8db97d46980d",
    "runtime/libllama-common.1.dylib": "667e399848d8f49889aa3f17199d1a6474e4c51277294fb8eff2affe4e6a1f41",
    "runtime/libllama-completion-impl.dylib": "a3f9544cba1f76cebc1076b9fcaa836b30ba2b1f3fcf8336d8e0f1a00bde701b",
    "runtime/libllama.1.dylib": "b9fa1b3c3925f13749371cc6a27db19da6e581cb5a234eb11d1238cbd2d1dbb4",
    "runtime/llama-completion": "3c190feb33577352ec6035943d9b2efab868ae3369b0fc73796ea8593bce763c",
}


def supported() -> bool:
    return sys.platform == "darwin" and platform.machine() == "arm64"


def status(folder: Path, spec: ModelSpec) -> str:
    if not folder.exists():
        return "missing"
    pins = {spec.file: spec.sha256, **RUNTIME}
    try:
        runtime = folder / "runtime"
        if folder.is_symlink() or runtime.is_symlink():
            return "changed"
        for root in (folder, runtime):
            verify_private_directory(root)
        if {p.name for p in runtime.iterdir()} != {Path(name).name for name in RUNTIME}:
            return "changed"
        for name in pins:
            path = folder / name
            if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
                return "changed"
        if not os.access(runtime / "llama-completion", os.X_OK):
            return "changed"
    except OSError:
        return "changed"
    return assistant.installed(folder, pins)


def run(folder: Path, spec: ModelSpec, work: Path, prompt: str, options: list[str],
        stop: threading.Event, deadline: float, receive: Callable[[str], None]) -> None:
    from engine.assistant_service import MEMORY_LIMIT_BYTES, _stream

    if not supported() or status(folder, spec) != "ready":
        raise JobFailed("model_changed")
    runtime = (folder / "runtime").resolve(strict=True)
    model = (folder / spec.file).resolve(strict=True)
    program = runtime / "llama-completion"
    job = work.resolve(strict=True)
    source = job / "prompt.txt"
    with source.open("xb") as output:
        output.write(prompt.encode("utf-8", errors="replace"))
    # Same deny-default policy used by the launcher isolation probe. CODE is
    # restricted to one model, RUNTIME contains only the pinned executables.
    command = [
        macos_worker.SANDBOX, "-D", f"PROGRAM={program}", "-D", f"RUNTIME={runtime}",
        "-D", f"CODE={model}", "-D", f"JOB={job}", "-p", macos_worker._PROFILE,
        str(program), "--model", str(model), "--file", str(source), *options,
        "--color", "off", "--no-conversation", "--no-display-prompt", "--simple-io",
        "--no-warmup", "--offline", "--device", "none", "--n-gpu-layers", "0",
    ]
    env = {"HOME": str(job), "TMPDIR": str(job), "LANG": "en_US.UTF-8", "GGML_METAL_DEVICE_DISABLE": "1"}
    with subprocess.Popen(  # noqa: S603 - pinned local binary and fixed sandbox
        command, cwd=job, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, start_new_session=True,
    ) as process:
        child = psutil.Process(process.pid)

        class Limits:
            def is_set(self) -> bool:
                try:
                    if child.memory_info().rss > MEMORY_LIMIT_BYTES:
                        raise JobFailed("out_of_memory")
                except psutil.NoSuchProcess:
                    pass
                return stop.is_set()

            def close(self) -> None:
                if process.poll() is None:
                    process.kill()
                process.wait()

        limits = Limits()
        try:
            _stream(process, limits, limits, deadline, receive)
        finally:
            limits.close()
