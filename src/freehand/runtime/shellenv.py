"""The environment bash commands get (`shell_environment_policy`). Standard library only.

Freehand does not sandbox commands, so this is not a security boundary; it keeps API keys and tokens out of commands
for people who ask for that, so the model does not see them in a command's output by accident.
"""
from __future__ import annotations

import fnmatch
import os
from pathlib import Path
from typing import Any, Mapping

CORE_ENV = {"HOME", "LANG", "LC_ALL", "LC_CTYPE", "LOGNAME", "PATH", "SHELL", "TERM", "TMPDIR", "USER", "TZ",
            "FREEHAND_HOME", "FREEHAND_SESSION"}
DEFAULT_ENV_EXCLUDES = ("*KEY*", "*SECRET*", "*TOKEN*")


def _windows_git_roots(env: Mapping[str, str]) -> list[Path]:
    roots = []
    for entry in env.get("PATH", "").split(os.pathsep):
        folder = Path(entry.strip().strip('"'))
        if not folder.is_absolute() or not (folder / "git.exe").is_file():
            continue
        if folder.name.lower() in {"cmd", "bin"}:
            root = folder.parent
            if folder.name.lower() == "bin" and root.name.lower() in {"mingw64", "mingw32"}:
                root = root.parent
            roots.append(root)
    for key in ("PROGRAMW6432", "PROGRAMFILES", "PROGRAMFILES(X86)"):
        if env.get(key):
            roots.append(Path(env[key]) / "Git")
    if env.get("LOCALAPPDATA"):
        roots.append(Path(env["LOCALAPPDATA"]) / "Programs/Git")
    return [root for root in dict.fromkeys(roots) if root.is_absolute()]


def find_windows_git(env: Mapping[str, str]) -> str | None:
    """Find installed Git for workspace inspection without an implicit current-directory search."""
    for root in _windows_git_roots({key.upper(): value for key, value in env.items()}):
        git = root / "cmd/git.exe"
        if git.is_file():
            return str(git)
    return None


def git_command(*args: str) -> list[str]:
    """Build argv for Git operations that Freehand runs itself."""
    executable = find_windows_git(os.environ) if os.name == "nt" else "git"
    if executable is None:
        raise FileNotFoundError("Git for Windows is not installed")
    return [executable, *args]


def _is_msys2_bash(path: Path) -> bool:
    root = path.parent.parent.parent
    return (path == root / "usr/bin/bash.exe" and (root / "msys2_shell.cmd").is_file()
            and (path.parent / "msys-2.0.dll").is_file())


def _msys2_bash_candidates(env: Mapping[str, str]) -> list[Path]:
    candidates = []
    for entry in env.get("PATH", "").split(os.pathsep):
        folder = Path(entry.strip().strip('"'))
        if folder.is_absolute():
            candidates.append(folder / "bash.exe")
    if env.get("SYSTEMDRIVE"):
        candidates.append(Path(env["SYSTEMDRIVE"] + r"\msys64\usr\bin\bash.exe"))
    return list(dict.fromkeys(candidates))


def windows_bash_environment(shell: str, env: Mapping[str, str]) -> Mapping[str, str]:
    """Initialize a standalone MSYS2 login without changing directory or discarding the user's PATH."""
    if not _is_msys2_bash(Path(shell).resolve()):
        return env
    settings = {"MSYSTEM": "MSYS", "CHERE_INVOKING": "1", "MSYS2_PATH_TYPE": "inherit"}
    return {**{key: value for key, value in env.items() if key.upper() not in settings}, **settings}


def resolve_windows_bash(env: Mapping[str, str]) -> str:
    """Resolve a Windows Bash installation independently of the child's environment."""
    env = {key.upper(): value for key, value in env.items()}
    override = env.get("FREEHAND_BASH", "").strip()
    if override:
        path = Path(override)
        system = Path(env.get("SYSTEMROOT") or r"C:\Windows")
        aliases = {system / folder / "bash.exe" for folder in ("System32", "SysWOW64", "Sysnative")}
        if env.get("LOCALAPPDATA"):
            aliases.add(Path(env["LOCALAPPDATA"]) / "Microsoft/WindowsApps/bash.exe")
        if path.is_absolute() and path.name.lower() == "bash.exe" and path.is_file() and path.resolve() not in aliases:
            return str(path)
        raise RuntimeError("Set FREEHAND_BASH to the absolute path of a Windows Bash executable (for example, "
                           r"C:\Program Files\Git\bin\bash.exe).")

    for root in _windows_git_roots(env):
        bash = root / "bin/bash.exe"
        if bash.is_file() and (root / "usr/bin/bash.exe").is_file():
            return str(bash)
    for bash in _msys2_bash_candidates(env):
        if bash.is_file() and _is_msys2_bash(bash.resolve()):
            return str(bash)
    raise RuntimeError("Git Bash not found. Install Git for Windows or MSYS2, or set FREEHAND_BASH to the absolute "
                       "path of bash.exe.")


def filter_env(env: dict[str, str], env_policy: dict[str, Any] | None = None) -> dict[str, str]:
    """Subprocess environment filtering according to `shell_environment_policy`.

    Defaults to inherit="all" with ignore_default_excludes=True so user workflows keep working out of the box;
    setting ignore_default_excludes=False drops variables matching *KEY*, *SECRET*, *TOKEN* (case-insensitive).
    """
    if not isinstance(env_policy, dict) or not env_policy:
        return dict(env)
    inherit = str(env_policy.get("inherit") or "all").lower()
    if inherit == "none":
        out: dict[str, str] = {}
    elif inherit == "core":
        out = {k: v for k, v in env.items() if k in CORE_ENV}
    else:
        out = dict(env)
    ignore_defaults = env_policy.get("ignore_default_excludes", True)
    excludes = list(DEFAULT_ENV_EXCLUDES) if ignore_defaults is False else []
    excludes += [str(p) for p in (env_policy.get("exclude") or []) if isinstance(p, str)]
    if excludes:
        pats = [p.upper() for p in excludes]
        out = {k: v for k, v in out.items() if not any(fnmatch.fnmatchcase(k.upper(), p) for p in pats)}
    only = [str(p).upper() for p in (env_policy.get("include_only") or []) if isinstance(p, str)]
    if only:
        out = {k: v for k, v in out.items() if any(fnmatch.fnmatchcase(k.upper(), p) for p in only)}
    for k, v in (env_policy.get("set") or {}).items():
        if isinstance(k, str) and v is not None:
            out[k] = str(v)
    return out
