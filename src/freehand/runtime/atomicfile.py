"""Atomic file replacement that tolerates short-lived Windows readers."""
import os
from pathlib import Path
import time
import uuid


def replace(staged: Path, destination: Path) -> None:
    if os.name != "nt":
        os.replace(staged, destination)
        return
    deadline = time.monotonic() + 1
    while True:
        try:
            os.replace(staged, destination)
            return
        except PermissionError as exc:
            # Windows also reports access denied when an open reader prevents replacement.
            if exc.winerror not in (5, 32, 33) or time.monotonic() >= deadline:
                raise
            time.sleep(0.025)


def write_bytes(path: Path, raw: bytes) -> None:
    staged = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        staged.write_bytes(raw)
        replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)
