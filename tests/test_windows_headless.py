"""Native Windows coverage. The process and CLI tests use real Git Bash and an offline model."""
import os
from pathlib import Path

import pytest

from freehand.runtime import shellenv

pytestmark = pytest.mark.skipif(os.name != "nt", reason="requires native Windows")


def git_install(root: Path) -> Path:
    for item in ("cmd/git.exe", "bin/bash.exe", "usr/bin/bash.exe"):
        path = root / item
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    return root / "bin/bash.exe"


def test_windows_bash_override(tmp_path):
    override = tmp_path / "custom Bash" / "bash.exe"
    override.parent.mkdir()
    override.touch()
    fallback = git_install(tmp_path / "Program Files" / "Git")
    env = {"ProgramFiles": str(fallback.parents[2]), "FREEHAND_BASH": str(override)}
    assert shellenv.resolve_windows_bash(env) == str(override)
    assert shellenv.resolve_windows_bash({**env, "FREEHAND_BASH": ""}) == str(fallback)
    for value in ("bash.exe", str(tmp_path / "missing" / "bash.exe")):
        with pytest.raises(RuntimeError, match="FREEHAND_BASH"):
            shellenv.resolve_windows_bash({**env, "FREEHAND_BASH": value})


def test_windows_bash_discovery(tmp_path):
    windows = tmp_path / "Windows"
    system = windows / "System32"
    store = tmp_path / "WindowsApps"
    system.mkdir(parents=True)
    store.mkdir()
    (system / "bash.exe").touch()
    (store / "git.exe").touch()
    custom = git_install(tmp_path / "Custom Git")
    env = {"PATH": os.pathsep.join((str(system), str(store), "", str(custom.parents[1] / "cmd"))),
           "SystemRoot": str(windows)}
    assert shellenv.resolve_windows_bash(env) == str(custom)
    with pytest.raises(RuntimeError, match="FREEHAND_BASH"):
        shellenv.resolve_windows_bash({**env, "FREEHAND_BASH": str(system / "bash.exe")})
    with pytest.raises(RuntimeError, match="Git for Windows"):
        shellenv.resolve_windows_bash({"PATH": str(system)})
