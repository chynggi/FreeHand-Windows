"""Acquire the PTY in a fresh interpreter, not a preexec_fn inside the threaded web server."""
from __future__ import annotations

import os
import sys


def main() -> None:
    shell = sys.argv[-1]
    if os.name == "nt":
        import ctypes as ct
        from ctypes import wintypes as wt
        import subprocess

        from freehand.runtime import shellenv

        # Open the attached console explicitly when the server itself started with redirected standard I/O.
        handler = ct.WINFUNCTYPE(wt.BOOL, wt.DWORD)
        keep_running = handler(lambda event: event in (0, 1))
        kernel = ct.WinDLL("kernel32", use_last_error=True)
        set_handler = kernel.SetConsoleCtrlHandler
        set_handler.argtypes = (handler, wt.BOOL)
        set_handler.restype = wt.BOOL
        if not set_handler(keep_running, True):
            raise ct.WinError()
        with open("CONIN$", "rb") as stdin, open("CONOUT$", "wb") as output:
            argv = shellenv.windows_bash_command(shell)
            raise SystemExit(subprocess.call(argv, stdin=stdin, stdout=output, stderr=output))

    import fcntl
    import termios
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    os.execv(shell, [shell, "-i"])


if __name__ == "__main__":
    main()
