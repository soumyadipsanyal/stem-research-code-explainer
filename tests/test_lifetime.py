"""A program started with lifetime.start_tied (Ollama, in the app) must end when the process that started it
ends, even when that process is killed."""
import support  # noqa: F401  (first: it sets up the test settings)

import os
import signal
import subprocess
import sys
import time
import unittest

from rlib import lifetime

# The program writes its process id to a file, then waits.
PROGRAM = [sys.executable, "-c",
           "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(120)"]
# A parent that starts the program tied to itself, then waits to be killed.
PARENT = ("import sys, time; sys.path.insert(0, sys.argv[1]); from rlib import lifetime; "
          "p, handle = lifetime.start_tied(sys.argv[2:]); time.sleep(120)")


def alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        handle = k32.OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            return k32.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 0x102  # WAIT_TIMEOUT: still running
        finally:
            k32.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_until(test, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.2)
    return test()


class Tied(unittest.TestCase):
    def setUp(self):
        self.pidfile = support.TMP / f"program-{self.id().rsplit('.', 1)[-1]}.pid"
        self.pid = None

    def tearDown(self):
        if self.pid and alive(self.pid):  # don't leave it running if a test failed
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/PID", str(self.pid)], capture_output=True)
            else:
                os.kill(self.pid, signal.SIGKILL)

    def program_pid(self) -> int:
        self.assertTrue(wait_until(lambda: self.pidfile.exists() and self.pidfile.read_text().strip(), 30),
                        "the program did not start")
        self.pid = int(self.pidfile.read_text())
        return self.pid

    def test_program_ends_when_its_starter_is_killed(self):
        parent = subprocess.Popen([sys.executable, "-c", PARENT, str(support.ROOT), *PROGRAM, str(self.pidfile)])
        try:
            pid = self.program_pid()
            self.assertTrue(alive(pid))
            parent.kill()
            parent.wait(timeout=10)
            self.assertTrue(wait_until(lambda: not alive(pid), 20), "the program outlived the process that started it")
        finally:
            if parent.poll() is None:
                parent.kill()

    def test_stopping_it_normally(self):
        proc, handle = lifetime.start_tied([*PROGRAM, str(self.pidfile)])
        pid = self.program_pid()
        proc.terminate()  # what the app does when it stops Ollama
        proc.wait(timeout=15)
        self.assertTrue(wait_until(lambda: not alive(pid), 15), "the program kept running")
        if handle and sys.platform == "win32":
            import ctypes

            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(handle))


if __name__ == "__main__":
    unittest.main()
