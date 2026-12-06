"""The Web terminal's Windows pseudoconsole, without a desktop console window."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
import msvcrt
import os
from pathlib import Path
import queue
import sys
import threading

from freehand.runtime import shellenv, winprocess


class _Size(ct.Structure):
    _fields_ = [("cols", ct.c_short), ("rows", ct.c_short)]


_kernel = ct.WinDLL("kernel32")
_create = _kernel.CreatePseudoConsole
_create.argtypes = (_Size, wt.HANDLE, wt.HANDLE, wt.DWORD, ct.POINTER(wt.HANDLE))
_create.restype = ct.c_long
_resize = _kernel.ResizePseudoConsole
_resize.argtypes = (wt.HANDLE, _Size)
_resize.restype = ct.c_long
_close = _kernel.ClosePseudoConsole
_close.argtypes = (wt.HANDLE,)
_close.restype = None


def _check(result: int, action: str) -> None:
    if result < 0:
        raise OSError(f"Could not {action} Windows pseudoconsole (0x{result & 0xFFFFFFFF:08X}).")


class _Input:
    def __init__(self, data: bytes):
        self.data = data
        self.done = threading.Event()
        self.cancel = threading.Event()
        self.failed = False


class WindowsTerminal:
    def __init__(self, cwd: Path, env: dict[str, str]):
        shell = shellenv.resolve_windows_bash(os.environ)
        console = wt.HANDLE()
        fd = []
        try:
            fd.extend(os.pipe())
            fd.extend(os.pipe())
            stdin, self._writer, self._reader, stdout = fd
            _check(_create(_Size(100, 30), msvcrt.get_osfhandle(stdin), msvcrt.get_osfhandle(stdout),
                           0, ct.byref(console)), "create")
            command = ([sys.executable, "__terminal__", shell] if getattr(sys, "frozen", False)
                       else [sys.executable, "-m", "freehand.terminal_child", shell])
            self.process = winprocess.start_terminal(command, cwd=str(cwd.resolve()),
                                                      env=shellenv.windows_bash_environment(shell, env),
                                                      console=console.value)
        except BaseException:
            # Close the output pipe before asking a failed console to drain and close.
            for pipe in fd:
                os.close(pipe)
            if console.value:
                _close(console)
            raise
        os.close(stdin)
        os.close(stdout)
        self._console = console
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._finished = threading.Event()
        self._input: queue.Queue[_Input] = queue.Queue(maxsize=1)
        threading.Thread(target=self._feed, name="freehand-conpty-input", daemon=True).start()
        threading.Thread(target=self._finish, name="freehand-conpty-exit", daemon=True).start()

    def read(self, count: int) -> bytes:
        return os.read(self._reader, count)

    def close_reader(self) -> None:
        os.close(self._reader)

    def write(self, data: bytes) -> None:
        item = _Input(data)
        with self._lock:
            if self._closed.is_set():
                raise ValueError("This terminal has closed.")
            try:
                self._input.put_nowait(item)
            except queue.Full:
                raise ValueError("Terminal input is blocked.") from None
        if not item.done.wait(2):
            item.cancel.set()
            raise ValueError("Terminal input is blocked; only part of the paste may have been accepted.")
        if item.failed:
            raise ValueError("This terminal has closed.")

    def _feed(self) -> None:
        try:
            while not self._closed.is_set():
                try:
                    item = self._input.get(timeout=0.1)
                except queue.Empty:
                    continue
                data = item.data
                try:
                    while data and not item.cancel.is_set():
                        data = data[os.write(self._writer, data):]
                except OSError:
                    item.failed = True
                    return
                finally:
                    item.done.set()
        finally:
            os.close(self._writer)
            while True:
                try:
                    item = self._input.get_nowait()
                except queue.Empty:
                    break
                item.failed = True
                item.done.set()

    def resize(self, rows: int, cols: int) -> None:
        with self._lock:
            if not self._closed.is_set():
                _check(_resize(self._console, _Size(cols, rows)), "resize")

    def _finish(self) -> None:
        try:
            self.process.wait()
        finally:
            with self._lock:
                self._closed.set()
            try:
                self.process.terminate_tree()
            finally:
                # The reader stays active while ClosePseudoConsole drains the final frame.
                _close(self._console)
                self.process.close()
                self._finished.set()

    def close(self) -> None:
        if not self._closed.is_set():
            self.process.terminate_tree()
        if not self._finished.wait(5):
            raise TimeoutError("The Windows terminal did not close in time.")
