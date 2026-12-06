"""Resolve Windows command shells and prepare their native command lines."""
from __future__ import annotations

import base64
import contextlib
import os
from pathlib import Path
import tempfile
from typing import Iterator, Mapping

POWERSHELLS = {"pwsh": "PowerShell 7", "powershell": "Windows PowerShell 5.1"}
WINDOWS_COMMAND_SHELLS = (*POWERSHELLS, "cmd")


def resolve_powershell(kind: str, env: Mapping[str, str]) -> str:
    env = {key.upper(): value for key, value in env.items()}
    if kind == "pwsh":
        roots = [Path(env[key]) / "PowerShell/7" for key in ("PROGRAMW6432", "PROGRAMFILES") if env.get(key)]
        roots.extend(Path(folder.strip().strip('"')) for folder in env.get("PATH", "").split(os.pathsep))
        candidates = [root / "pwsh.exe" for root in roots if root.is_absolute()]
    elif kind == "powershell":
        system = Path(env.get("SYSTEMROOT") or r"C:\Windows")
        candidates = [system / directory / "WindowsPowerShell/v1.0/powershell.exe"
                      for directory in ("Sysnative", "System32")]
    else:
        raise RuntimeError(f"Unknown PowerShell selection: {kind}")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise RuntimeError(f"{POWERSHELLS[kind]} was not found. Install it or select another command shell.")


def resolve_cmd(env: Mapping[str, str]) -> str:
    system = Path(next((value for key, value in env.items() if key.upper() == "SYSTEMROOT"), r"C:\Windows"))
    for directory in ("Sysnative", "System32"):
        candidate = system / directory / "cmd.exe"
        if candidate.is_absolute() and candidate.is_file():
            return str(candidate)
    raise RuntimeError("CMD was not found in the Windows system directory.")


def quote_powershell(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


@contextlib.contextmanager
def powershell_command(executable: str, kind: str, command: str) -> Iterator[list[str]]:
    with tempfile.TemporaryDirectory(prefix="freehand-powershell-") as folder:
        source = Path(folder) / "command.ps1"
        source.write_text(command, encoding="utf-8")
        major, minor = (7, "") if kind == "pwsh" else (5, " -or $PSVersionTable.PSVersion.Minor -ne 1")
        bootstrap = (
            f"if ($PSVersionTable.PSVersion.Major -ne {major}{minor}) {{\n"
            f"    [Console]::Error.WriteLine('Expected {POWERSHELLS[kind]}.'); exit 2\n"
            "}\n"
            "[Console]::OutputEncoding = $OutputEncoding = [System.Text.UTF8Encoding]::new($false)\n"
            "$global:LASTEXITCODE = 0\n"
            f"Invoke-Expression ([IO.File]::ReadAllText({quote_powershell(str(source))}))\n"
            "if ($?) { exit 0 }\n"
            "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }\n"
            "exit 1\n"
        )
        encoded = base64.b64encode(bootstrap.encode("utf-16-le")).decode("ascii")
        yield [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-OutputFormat", "Text",
               "-EncodedCommand", encoded]


@contextlib.contextmanager
def cmd_command(executable: str, command: str) -> Iterator[tuple[list[str], str, str]]:
    if "\0" in command:
        raise ValueError("CMD source cannot contain NUL")
    with tempfile.TemporaryDirectory(prefix="freehand-cmd-") as folder:
        source = Path(folder) / "command.cmd"
        body = command.replace("\r\n", "\n").replace("\n", "\r\n")
        source.write_bytes(("@echo off\r\nchcp 65001 >nul\r\n" + body + "\r\nexit /b %ERRORLEVEL%\r\n").encode("utf-8"))
        # /S strips the outer quotes; the inner pair protects the expanded script path.
        yield [executable, "/d", "/v:off", "/s", "/c"], '""%FREEHAND_CMD_SCRIPT%""', str(source)
