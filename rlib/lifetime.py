"""Start a helper program (Ollama) so that it ends when this process ends, however this process ends.

The server stops the Ollama it started when it shuts down cleanly, but that code never runs when the
server is killed (closing VS Code can do that), and Ollama would keep running with its model in GPU memory.

  Windows       the program goes into a job object that Windows closes, ending every process in it, when
                this process ends. Ollama's model runner, which Ollama starts later, joins the same job.
  Linux, macOS  the program runs under a small watchdog (this file, run as a script) that ends the
                program's whole process group, model runner included, as soon as this process is gone.

This file must not import rlib, because the watchdog runs it as a plain script:
  python lifetime.py PARENT_PID -- program [args ...]
"""
from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import time

log = logging.getLogger("rlib.lifetime")


def start_tied(cmd: list[str], env: dict | None = None) -> tuple[subprocess.Popen, object]:
    """Start `cmd` tied to this process. Returns (process, handle); keep the handle while the process runs.
    On Windows the handle is the job (None if tying failed). Elsewhere it is None and the process is the
    watchdog, which passes terminate() on to the program."""
    if sys.platform == "win32":
        proc = subprocess.Popen(cmd, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return proc, _windows_job(proc.pid)
    watchdog = [sys.executable, os.path.abspath(__file__), str(os.getpid()), "--", *cmd]
    proc = subprocess.Popen(watchdog, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    return proc, None


def _windows_job(pid: int):
    """Put process `pid` in a job that ends every process in it when the job's last handle closes, which
    Windows does when this process ends, even if it is killed. Returns the job handle, or None."""
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):  # JOBOBJECT_BASIC_LIMIT_INFORMATION
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class ExtendedLimits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", ctypes.c_uint64 * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)

    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    job = k32.CreateJobObjectW(None, None)
    child = k32.OpenProcess(0x0101, False, pid)  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
    ok = bool(job and child
              and k32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))  # 9: extended limits
              and k32.AssignProcessToJobObject(job, child))
    error = ctypes.get_last_error()
    if child:
        k32.CloseHandle(child)
    if ok:
        return job
    if job:
        k32.CloseHandle(job)
    log.warning("could not tie process %d to this one (Windows error %d); if this process is killed, "
                "it keeps running", pid, error)
    return None


# ---------------------------------------------------------------- the watchdog (Linux, macOS)

def _end_group(child: subprocess.Popen) -> None:
    """Ask the program's process group to stop, wait up to 5 s, then kill whatever is left."""
    for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 0)):
        try:
            os.killpg(child.pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        if wait:
            try:
                child.wait(timeout=wait)
            except subprocess.TimeoutExpired:
                pass


def _watch(parent: int, cmd: list[str]) -> int:
    child = subprocess.Popen(cmd, start_new_session=True)  # its own process group, so it can end as a whole

    def end(*_):
        _end_group(child)
        sys.exit(0)

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, end)
    while child.poll() is None:
        if os.getppid() != parent:  # the parent has gone, however it ended: this process was re-parented
            end()
        time.sleep(0.5)
    _end_group(child)  # the program ended by itself: don't leave a model runner behind
    return child.returncode or 0


if __name__ == "__main__":
    if len(sys.argv) < 4 or sys.argv[2] != "--":
        sys.exit("usage: lifetime.py PARENT_PID -- program [args ...]")
    sys.exit(_watch(int(sys.argv[1]), sys.argv[3:]))
