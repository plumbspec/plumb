"""A family of processes: start a child so that what it goes on to start can be found, and end them all.

A process's link to its parent does not outlast the parent, and an interrupt takes the parent first:
Ctrl-C reaches every process of the terminal's foreground group, so `dotnet test` can already be leaving
when the launcher reads the tree to stop it, and the test host it started is then nobody's child and is not
found (`dev07-1-3-ur12`). What survives that is a container the family is put in at the start, which can then
be ended whole.

Which container is the platform's. Elsewhere than Windows it is a process group of its own, led by the child;
on Windows it is a job object set to end with this process. Each is a class with the same two calls,
``start`` and ``stop``, and :func:`for_os` picks one, so nothing that runs a child asks which platform it is.
The Windows class is given what it touches (the job-object calls, ``Popen``, ``taskkill``) rather than
reaching for them, which is how its decisions are tried on a machine that is not Windows.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from typing import Callable


class Posix:
    """A process group of its own, which the child leads and everything it starts stays in.

    Whoever its parent has since become, the group holds it — and being no longer the terminal's, it is not
    sent the keyboard's interrupt: the launcher is, and stops the family itself, once, instead of the family
    and the launcher racing each other to it.
    """

    def start(self, *args, **kwargs) -> subprocess.Popen:
        kwargs.setdefault("start_new_session", True)
        child = subprocess.Popen(*args, **kwargs)
        if kwargs.get("start_new_session"):
            child._plumb_group = child.pid
        return child

    def stop(self, child: subprocess.Popen) -> None:
        """Stop ``child`` and everything it started.

        `subprocess.run` kills the one process it started on the way out, and `dotnet test` starts the VSTest
        console, which starts the test host: killing the first re-parents the other two to init, where they go
        on running tests against a build the next board reads. The tree is read *before* anything is signalled,
        because once the parent is gone the link to its children is gone with it. Asked first and told after a
        short wait, since a test host in the middle of a test is not always listening, and one that is stopped
        cannot hear a request at all.
        """
        group = getattr(child, "_plumb_group", None)
        # Both: the group is whoever is still in it, and the tree is whoever left it (a test that made a
        # session of its own) but is still somebody's descendant.
        members = [child.pid, *process_tree(child.pid)]
        for sig, grace in ((signal.SIGTERM, 5.0), (signal.SIGKILL, 5.0)):
            if group is not None:
                try:
                    os.killpg(group, sig)
                except OSError:
                    pass
            for pid in members:
                try:
                    os.kill(pid, sig)
                except OSError:
                    pass
            deadline = time.time() + grace
            while time.time() < deadline:
                child.poll()
                if not any(alive(pid) for pid in members) and not group_alive(group):
                    return
                time.sleep(0.05)


class Jobs:
    """The Windows job-object calls: a job set to end its processes when closed, and ending one.

    Kept apart so that nothing else in the module imports ``ctypes``, which has no ``WinDLL`` off Windows.
    """

    def holding(self, pid: int):
        """A job object, set to end its processes when closed, with `pid` in it; None if it cannot be had.

        Not having one is not a reason to refuse a run — a launcher already inside a job that does not nest
        (Windows 7) is the one case — so ``stop`` goes on to the tree read it always did.
        """
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Counters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", Counters),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]

        kill_on_close, extended_limits = 0x2000, 9
        set_quota, terminate = 0x0100, 0x0001            # PROCESS_SET_QUOTA, PROCESS_TERMINATE
        job = kernel.CreateJobObjectW(None, None)
        if not job:
            return None
        info = Extended()
        info.BasicLimitInformation.LimitFlags = kill_on_close
        process = kernel.OpenProcess(set_quota | terminate, False, pid)
        if (not process or not kernel.SetInformationJobObject(job, extended_limits, ctypes.byref(info),
                                                              ctypes.sizeof(info))
                or not kernel.AssignProcessToJobObject(job, process)):
            if process:
                kernel.CloseHandle(process)
            kernel.CloseHandle(job)
            return None
        kernel.CloseHandle(process)
        return job

    def end(self, job) -> None:
        """End every process in the job, however far from the child they have since been re-parented."""
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.TerminateJobObject(job, 1)


class Windows:
    """A job object, set to end with this process, so a launcher that is killed leaves nothing behind either."""

    def __init__(self, jobs: Jobs | None = None, popen: Callable = subprocess.Popen,
                 run: Callable = subprocess.run):
        self._jobs, self._popen, self._run = jobs or Jobs(), popen, run

    def start(self, *args, **kwargs) -> subprocess.Popen:
        child = self._popen(*args, **kwargs)
        child._plumb_job = self._jobs.holding(child.pid)
        return child

    def stop(self, child: subprocess.Popen) -> None:
        job = getattr(child, "_plumb_job", None)
        if job:
            self._jobs.end(job)
        # Still asked of `taskkill`, for a child that is in no job (the job could not be had) and for a
        # family that has not been through ``start``.
        self._run(["taskkill", "/F", "/T", "/PID", str(child.pid)], capture_output=True)


# ---- reading the process table (POSIX) ---------------------------------------------------------


def process_tree(root: int) -> list[int]:
    """Every process under ``root`` right now, deepest last. Empty where the table cannot be read."""
    try:
        table = subprocess.run(["ps", "-eo", "pid=,ppid="], capture_output=True, encoding="utf-8",
                               errors="replace", timeout=10).stdout.splitlines()
    except (OSError, subprocess.SubprocessError, KeyboardInterrupt):
        # A second Ctrl-C while the tree is being read must not abandon the stop: the runner alone
        # is still better than nothing, and the caller signals the one it was given regardless.
        return []
    parents: dict[int, list[int]] = {}
    for line in table:
        pair = line.split()
        if len(pair) == 2 and pair[0].isdigit() and pair[1].isdigit():
            parents.setdefault(int(pair[1]), []).append(int(pair[0]))
    found, pending = [], [root]
    while pending:
        for pid in parents.get(pending.pop(), []):
            if pid not in found:
                found.append(pid)
                pending.append(pid)
    return found


def group_alive(group: int | None) -> bool:
    """Whether any process is still in the group, a zombie not counting (nobody is left to wait on it)."""
    if group is None:
        return False
    try:
        members = [name for name in os.listdir("/proc") if name.isdigit()]
    except OSError:
        try:
            os.killpg(group, 0)                  # no /proc to read: the group answers for itself
            return True
        except OSError:
            return False
    for name in members:
        try:
            with open(f"/proc/{name}/stat") as stat:
                state, _parent, pgrp = stat.read().rsplit(")", 1)[1].split()[:3]
        except (OSError, ValueError):
            continue                             # it went between the listing and the read
        if int(pgrp) == group and state != "Z":
            return True
    return False


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # A process that has exited and not yet been waited on still answers; a zombie is gone.
    try:
        with open(f"/proc/{pid}/stat") as stat:
            return stat.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


# ---- the platform this runs on -----------------------------------------------------------------


def for_os(name: str) -> Posix | Windows:
    """The family for an operating system by the name Python gives it: ``nt`` is Windows, any other POSIX."""
    return Windows() if name == "nt" else Posix()


def _here() -> Posix | Windows:
    return for_os(os.name)


def spawn(*args, **kwargs) -> subprocess.Popen:
    """`subprocess.Popen`, except that what the child goes on to start is kept track of."""
    return _here().start(*args, **kwargs)


def stop_tree(child: subprocess.Popen) -> None:
    """Stop ``child`` and everything it started (`dev07-1-3-ur12`)."""
    _here().stop(child)
