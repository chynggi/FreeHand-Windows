"""Native Windows coverage. The process and CLI tests use real Git Bash and an offline model."""
import os
from pathlib import Path
import shlex
import sys
import threading
import time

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


@pytest.fixture
def bash():
    return shellenv.resolve_windows_bash(os.environ)


def test_windows_bash_command_round_trip(tmp_path, bash):
    from freehand.runtime import winprocess

    work = tmp_path / "한글 폴더"
    work.mkdir()
    python = shlex.quote(Path(sys.executable).as_posix())
    command = ("test ! -t 0 && ! read -r line || exit 8\n"
               "printf '%s\\n' '한글 \"quote\" \\path'\n"
               "git --version\n"
               f"{python} -c 'import sys; print(\"native stderr\", file=sys.stderr)'\n"
               "printf done > '파일 이름.txt'\n")
    log = tmp_path / "output"
    for code in (0, 7):
        with log.open("wb") as output:
            proc = winprocess.start_bash([bash, "-lc", command + f"exit {code}"], cwd=str(work),
                                         env=os.environ, output=output)
            try:
                assert proc.wait(10) == code
            finally:
                proc.close()
        result = log.read_text(encoding="utf-8")
        assert '한글 "quote" \\path' in result and "git version" in result and "native stderr" in result
        assert (work / "파일 이름.txt").read_text() == "done"


def test_windows_job_start_failure(tmp_path, bash, monkeypatch):
    from freehand.runtime import winprocess

    def fail(*args):
        return False

    monkeypatch.setattr(winprocess, "_create_process", fail)
    with (tmp_path / "log").open("wb") as output, pytest.raises(OSError, match="Git Bash"):
        winprocess.start_bash([bash, "-lc", "touch started"], cwd=str(tmp_path), env=os.environ, output=output)
    assert not (tmp_path / "started").exists()


def test_windows_job_in_parent_job(tmp_path, bash):
    from freehand.runtime import winprocess

    script = ("import os, sys\n"
              "from freehand.runtime.winprocess import start_bash\n"
              "with open('inner.log', 'wb') as output:\n"
              "    p = start_bash([sys.argv[1], '-lc', 'printf nested'], cwd=os.getcwd(), env=os.environ, output=output)\n"
              "    try: sys.exit(p.wait(10))\n"
              "    finally: p.close()\n")
    with (tmp_path / "outer.log").open("wb") as output:
        outer = winprocess.start_bash([sys.executable, "-c", script, bash], cwd=str(tmp_path),
                                      env=os.environ, output=output)
        try:
            assert outer.wait(15) == 0
        finally:
            outer.close()
    assert (tmp_path / "inner.log").read_text() == "nested"


def await_file(path, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return
        time.sleep(0.025)
    pytest.fail(f"{path.name} was not produced")


def test_windows_bash_leaves_detached_work_running(tmp_path, bash):
    from freehand.runtime import winprocess

    cmd = "nohup bash -c 'while [ ! -f release ]; do sleep 0.05; done; printf done > result' > task.log 2>&1 &"
    with (tmp_path / "log").open("wb") as output:
        proc = winprocess.start_bash([bash, "-lc", cmd], cwd=str(tmp_path), env=os.environ, output=output)
        try:
            assert proc.wait(5) == 0
            assert not (tmp_path / "result").exists()
        finally:
            proc.close()
            (tmp_path / "release").touch()
    await_file(tmp_path / "result")


def bash_agent(tmp_path, bash, monkeypatch):
    from freehand.runtime.agent import Agent

    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FREEHAND_BASH", bash)
    agent = Agent(tmp_path / "session")
    agent.cfg["workdir"] = str(tmp_path)
    return agent


def test_bash_uses_parent_path_with_filtered_child_env(tmp_path, bash, monkeypatch):
    agent = bash_agent(tmp_path, bash, monkeypatch)
    monkeypatch.setenv("WINDOWS_TEST_TOKEN", "synthetic")
    for policy in ({"exclude": ["FREEHAND_BASH", "WINDOWS_TEST_TOKEN"]}, {"inherit": "none"}):
        agent.cfg["shell_environment_policy"] = policy
        result = agent.tool_bash({"command": 'test -z "$FREEHAND_BASH$WINDOWS_TEST_TOKEN" && printf clean'}, 1)
        assert result.startswith("clean\n[exit 0,")


@pytest.mark.parametrize("mode", ["timeout", "cancel", "cancel_during_start"])
def test_windows_bash_timeout_or_cancel(tmp_path, bash, monkeypatch, mode):
    import _winapi
    from freehand.runtime import winprocess
    from freehand.runtime.agent import Cancelled

    cancel = mode != "timeout"
    release = threading.Event()
    if mode == "cancel_during_start":
        start = winprocess.start_bash

        def start_then_wait_for_cancel(*args, **kwargs):
            proc = start(*args, **kwargs)
            release.wait(10)
            return proc

        monkeypatch.setattr(winprocess, "start_bash", start_then_wait_for_cancel)

    agent = bash_agent(tmp_path, bash, monkeypatch)
    script = ("import os, subprocess, sys, time\n"
              "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
              "with open('pids.tmp', 'w') as f: f.write(f'{os.getpid()} {p.pid}')\n"
              "os.replace('pids.tmp', 'ready')\n"
              "time.sleep(60)\n")
    (tmp_path / "child.py").write_text(script, encoding="utf-8")
    command = f"{shlex.quote(Path(sys.executable).as_posix())} child.py; exit $?"
    results = []

    def run():
        try:
            results.append(agent.tool_bash({"command": command, "timeout_s": 30 if cancel else 4}, 1))
        except Cancelled as error:
            results.append(error)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    handles = []
    try:
        await_file(tmp_path / "ready")
        for pid in (tmp_path / "ready").read_text().split():
            handles.append(_winapi.OpenProcess(0x00100000, False, int(pid)))
        deadline = time.monotonic() + (5 if cancel else 9)
        if cancel:
            agent.cancel()
            agent.cancel()
        release.set()
        worker.join(5)
        assert not worker.is_alive()
        for handle in handles:
            assert _winapi.WaitForSingleObject(handle, max(0, int((deadline - time.monotonic()) * 1000))) == 0
        if cancel:
            assert isinstance(results[0], Cancelled)
        else:
            assert "[killed after 4s timeout]" in results[0]
            assert agent.tool_bash({"command": "printf next"}, 2).startswith("next\n[exit 0,")
    finally:
        release.set()
        if worker.is_alive():
            agent.cancel()
            worker.join(5)
        for handle in handles:
            _winapi.CloseHandle(handle)
