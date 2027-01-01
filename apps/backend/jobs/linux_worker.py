"""Restricted Linux worker for x86-64: Landlock for files, seccomp for everything else. No extra program is needed.

The worker closes itself in before it reads its request, so before any byte of a user's file. It can then read the
program files, read and write its own job folder, and nothing else: no network, no new process, no signal to another
process, no change to the permissions of any file. If one step fails, the worker ends and the job is refused.
Needs Linux 6.2 (Landlock 3). Anything older, or another processor, is refused.
"""

import ctypes
import importlib
import os
import platform
import struct
import sys
import sysconfig
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jobs.registry import JobFailed

# What a run may start inside the sandbox.
_TARGETS = ("jobs.worker_main", "engine.validator_worker")
_MODULE, _JOB, _MEMORY = "IOAI_WORKER_MODULE", "IOAI_WORKER_JOB", "IOAI_WORKER_MEMORY"
_MAX_FILE_BYTES = 600 * 1024 * 1024

# Landlock access rights, version 3.
_EXECUTE, _WRITE, _READ, _LIST = 1, 2, 4, 8
_REMOVE, _MAKE_DIR, _MAKE_FILE, _MOVE, _TRUNCATE = 16 | 32, 128, 256, 1 << 13, 1 << 14
_ALL = (1 << 15) - 1
_SYSTEM = ("/usr/lib", "/usr/lib64", "/lib", "/lib64", "/etc/ld.so.cache", "/usr/share/zoneinfo", "/dev/urandom",
           "/usr/share/tesseract-ocr")

_LANDLOCK_CREATE, _LANDLOCK_ADD, _LANDLOCK_RESTRICT, _SECCOMP = 444, 445, 446, 317
_EPERM, _ENOSYS = 1, 38
_CLONE, _CLONE3, _TGKILL, _PRLIMIT = 56, 435, 234, 302
# Refused system calls, x86-64 numbers.
_REFUSED = (
    # network: socket, connect, accept, sendto, sendmsg, bind, listen, socketpair, accept4, sendmmsg
    41, 42, 43, 44, 46, 49, 50, 53, 288, 307,
    # processes: fork, vfork, execve, execveat, kill, tkill, rt_sigqueueinfo, rt_tgsigqueueinfo
    57, 58, 59, 322, 62, 200, 129, 297,
    # other processes: ptrace, process_vm_readv, process_vm_writev, pidfd_send_signal, pidfd_open, pidfd_getfd, kcmp,
    # process_madvise, migrate_pages, move_pages, setpriority, sched_setparam, sched_setscheduler, sched_setaffinity,
    # sched_setattr, ioprio_set, setpgid
    101, 310, 311, 424, 434, 438, 312, 440, 256, 279, 141, 142, 144, 203, 314, 251, 109,
    # permissions and labels, which Landlock does not cover: chmod, fchmod, fchmodat, fchmodat2, chown, fchown, lchown,
    # fchownat, utime, utimes, futimesat, utimensat, setxattr, lsetxattr, fsetxattr, setxattrat, removexattr (3)
    90, 91, 268, 452, 92, 93, 94, 260, 132, 235, 261, 280, 188, 189, 190, 463, 197, 198, 199,
    # mounts and namespaces: pivot_root, chroot, mount, umount2, unshare, setns, open_tree, move_mount, fsopen,
    # fsconfig, fsmount, fspick, mount_setattr
    155, 161, 165, 166, 272, 308, 428, 429, 430, 431, 432, 433, 442,
    # kernel: init_module, finit_module, delete_module, kexec_load, kexec_file_load, bpf, perf_event_open, userfaultfd,
    # io_uring (3), add_key, request_key, keyctl, name_to_handle_at, open_by_handle_at, acct, swapon, swapoff, reboot,
    # quotactl, syslog, settimeofday, clock_settime, clock_adjtime, adjtimex, sethostname, setdomainname, personality
    175, 313, 176, 246, 320, 321, 298, 323, 425, 426, 427, 248, 249, 250, 303, 304, 163, 167, 168, 169,
    179, 103, 164, 227, 305, 159, 170, 171, 135,
    # shared memory and queues with other programs: shmget, shmat, shmctl, semget, semop, semctl, msgget, msgsnd,
    # msgrcv, msgctl, mq_open, mq_unlink
    29, 30, 31, 64, 65, 66, 68, 69, 70, 71, 240, 241,
)


def _roots() -> tuple[Path, ...]:
    """Program files the worker may read."""
    if getattr(sys, "frozen", False):
        return (Path(sys.executable).resolve().parent,)
    from jobs.process_runner import BACKEND_ROOT

    return (Path(sys.base_prefix).resolve(), Path(sysconfig.get_paths()["purelib"]).resolve(), BACKEND_ROOT.resolve())


def _command(args: list[str], environment: dict[str, str], job: Path, memory: int) -> tuple[list[str], dict[str, str]]:
    """The same worker, started through this module."""
    if any(job.is_relative_to(root) or root.is_relative_to(job) for root in _roots()):
        raise JobFailed("worker_unavailable")
    if args[-1] not in _TARGETS:
        raise JobFailed("worker_unavailable")
    return [*args[:-1], "jobs.linux_worker"], {
        **environment, _MODULE: args[-1], _JOB: str(job), _MEMORY: str(memory),
    }


def run(args: list[str], environment: dict[str, str], workdir: Path, request: dict[str, Any],
        memory: int, stop: threading.Event, deadline: float, report: Callable[[int], None]) -> dict[str, Any]:
    from jobs import macos_worker

    job = workdir.resolve(strict=True)
    command, prepared = _command(args, environment, job, memory)
    return macos_worker.supervise(command, prepared, job, request, memory, stop, deadline, report)


def _filter(own: int) -> bytes:
    """A seccomp program. Unknown processors and the x32 numbering are refused as well."""
    load, equal, above, bits, end = 0x20, 0x15, 0x35, 0x45, 0x06
    allow, refuse, absent, kill = 0x7FFF0000, 0x00050000 | _EPERM, 0x00050000 | _ENOSYS, 0x80000000
    number, processor, first = 0, 4, 16  # places in struct seccomp_data; `first` is the first argument
    program: list[tuple[int, int, int, int]] = [
        (load, 0, 0, processor), (equal, 1, 0, 0xC000003E), (end, 0, 0, kill),
        (load, 0, 0, number), (above, 0, 1, 0x40000000), (end, 0, 0, refuse),
        # glibc then uses clone, whose flags can be read here.
        (equal, 0, 1, _CLONE3), (end, 0, 0, absent),
        # Threads only.
        (equal, 0, 4, _CLONE), (load, 0, 0, first), (bits, 1, 0, 0x00010000), (end, 0, 0, refuse), (end, 0, 0, allow),
        # A signal to itself (abort), and limits of itself.
        (equal, 0, 4, _TGKILL), (load, 0, 0, first), (equal, 1, 0, own), (end, 0, 0, refuse), (end, 0, 0, allow),
        (equal, 0, 4, _PRLIMIT), (load, 0, 0, first), (equal, 1, 0, 0), (end, 0, 0, refuse), (end, 0, 0, allow),
    ]
    for call in _REFUSED:
        program += [(equal, 0, 1, call), (end, 0, 0, refuse)]
    program.append((end, 0, 0, allow))
    return b"".join(struct.pack("=HBBI", *step) for step in program)


def _restrict_files(libc: Any, job: Path, readable: tuple[Path, ...], moves: bool) -> None:
    if libc.syscall(_LANDLOCK_CREATE, None, ctypes.c_size_t(0), 1) < 3:
        raise OSError("Landlock 3 is needed")
    handled = ctypes.create_string_buffer(struct.pack("=Q", _ALL), 8)
    rules = libc.syscall(_LANDLOCK_CREATE, handled, ctypes.c_size_t(8), 0)
    if rules < 0:
        raise OSError("Landlock rules")
    read, write = _READ | _LIST, _READ | _LIST | _WRITE | _REMOVE | _MAKE_DIR | _MAKE_FILE | _TRUNCATE
    if moves:   # only between folders of this job
        write |= _MOVE
    wanted = [(path, read) for path in (*_roots(), *readable)]
    wanted += [(Path(name), read) for name in _SYSTEM if Path(name).exists()]
    wanted += [(Path("/dev/null"), _READ | _WRITE), (job, write)]
    for path, rights in wanted:
        folder = os.open(path, os.O_PATH | os.O_CLOEXEC)  # type: ignore[attr-defined, unused-ignore]
        try:
            if not path.is_dir():
                rights &= _EXECUTE | _WRITE | _READ | _TRUNCATE
            rule = ctypes.create_string_buffer(struct.pack("=Qi", rights, folder), 12)
            if libc.syscall(_LANDLOCK_ADD, rules, 1, rule, 0) != 0:
                raise OSError("Landlock rule")
        finally:
            os.close(folder)
    if libc.syscall(_LANDLOCK_RESTRICT, rules, 0) != 0:
        raise OSError("Landlock")
    os.close(rules)


def _restrict_calls(libc: Any) -> None:
    class Program(ctypes.Structure):
        _fields_ = (("length", ctypes.c_ushort), ("steps", ctypes.c_void_p))

    steps = _filter(os.getpid())
    memory = ctypes.create_string_buffer(steps, len(steps))
    program = Program(len(steps) // 8, ctypes.addressof(memory))
    # Filter mode, for every thread.
    if libc.syscall(_SECCOMP, 1, 1, ctypes.byref(program)) != 0:
        raise OSError("seccomp")


def restrict(job: Path, memory: int, readable: tuple[Path, ...] = (), moves: bool = False) -> None:
    """Closes this process in. Raises if any step fails. `readable`: more program files it needs."""
    if sys.platform != "linux" or platform.machine() != "x86_64" or struct.calcsize("P") != 8:
        raise OSError("unsupported processor")
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_DATA, (memory, memory))
    resource.setrlimit(resource.RLIMIT_FSIZE, (_MAX_FILE_BYTES, _MAX_FILE_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    # End with the application; never gain rights from a program file.
    if libc.prctl(1, 9, 0, 0, 0) != 0 or libc.prctl(38, 1, 0, 0, 0) != 0:
        raise OSError("prctl")
    _restrict_files(libc, job, readable, moves)
    _restrict_calls(libc)


def main() -> int:
    module = os.environ.pop(_MODULE, "")
    if module not in _TARGETS:
        return 2
    try:
        restrict(Path(os.environ.pop(_JOB)), int(os.environ.pop(_MEMORY)))
    except (OSError, ValueError, KeyError):
        return 3
    return int(importlib.import_module(module).main())


if __name__ == "__main__":
    sys.exit(main())
