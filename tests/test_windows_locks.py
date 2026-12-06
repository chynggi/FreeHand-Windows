"""Cross-process leases used by the Windows CLI, Web, and runtime."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("shared", [False, True])
def test_file_lock_excludes_another_process(tmp_path, shared):
    from freehand.runtime.filelock import hold

    lock = tmp_path / "session.lock"
    script = (
        "import sys\nfrom pathlib import Path\nfrom freehand.runtime.filelock import hold\n"
        "with hold(Path(sys.argv[1]), shared=sys.argv[2] == 'True'):\n"
        "    print('locked', flush=True)\n    sys.stdin.readline()\n"
    )
    child = subprocess.Popen([sys.executable, "-c", script, str(lock), str(shared)], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "locked"
        with pytest.raises(BlockingIOError):
            with hold(lock, blocking=False):
                pytest.fail("another process already holds the lock")
        if shared:
            with hold(lock, shared=True, existing_only=True, blocking=False):
                assert lock.stat().st_size == 0
        else:
            with pytest.raises(BlockingIOError):
                with hold(lock, shared=True, existing_only=True, blocking=False):
                    pytest.fail("a reader cannot share an exclusive lock")
    finally:
        child.kill()
        child.communicate(timeout=5)
    with hold(lock, blocking=False):
        assert lock.exists()


def test_read_probe_never_creates_a_lock(tmp_path: Path):
    from freehand.runtime.filelock import hold

    lock = tmp_path / "missing.lock"
    with pytest.raises(FileNotFoundError):
        with hold(lock, shared=True, blocking=False, existing_only=True):
            pytest.fail("missing lock opened")
    assert not lock.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows keeps the lock outside the movable session directory")
def test_session_lock_blocks_other_agent_and_trash_then_allows_move(tmp_path, monkeypatch):
    from freehand import session
    from freehand.runtime.agent import Agent, SessionBusy
    from freehand.workbench import locked

    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "home"))
    root = session.create(None, interactive=True)
    active = Agent(root)
    other = Agent(root)
    with active._session_lock():
        assert locked(root)
        with pytest.raises(SessionBusy):
            with other._session_lock():
                pytest.fail("second agent obtained the lock")
        with pytest.raises(RuntimeError, match="the model is working"):
            session.trash(root)
    assert not locked(root)
    target = session.trash(root)
    assert target.is_dir() and not root.exists()
    with pytest.raises(FileNotFoundError):
        with other._session_lock():
            pytest.fail("a removed session was reopened")
    assert not root.exists()


def test_web_trash_checks_exclusive_lock_even_after_an_idle_probe(tmp_path, monkeypatch):
    from freehand import server, session
    from freehand.runtime.agent import Agent

    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "home"))
    root = session.create(None, interactive=True)
    hub = server.Hub(tmp_path)
    controller = hub.controller(root.name)
    monkeypatch.setattr(controller, "locked_elsewhere", lambda: False)
    with Agent(root)._session_lock(), pytest.raises(server.ApiError, match="another process"):
        hub.remove(root.name)
    assert root.is_dir() and not controller.closed
    hub.remove(root.name)
    assert not root.exists() and controller.closed


def test_observer_does_not_repair_an_active_turn_and_cannot_share_context(tmp_path, monkeypatch):
    from freehand import session
    from freehand.runtime.agent import Agent, SessionBusy

    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "home"))
    root = session.create(None, interactive=True)
    active = Agent(root)
    active.start()
    active.items = [{"type": "function_call", "call_id": "pending", "name": "bash", "arguments": "{}"}]
    active.save_transcript()
    active.save_meta()
    transcript = root / "transcript.json"
    original = transcript.read_bytes()
    observer = Agent(root)
    with active._session_lock():
        assert observer.start()
        assert transcript.read_bytes() == original
        with pytest.raises(SessionBusy):
            observer.add_user_context("another process is still running")
    observer.add_user_context("the session is idle again")
    assert "the session is idle again" in transcript.read_text(encoding="utf-8")


@pytest.mark.parametrize(("location", "statement"), [
    ("config.lock", "with session._settings_lock(): pass"),
    ("auth.lock", "with auth.Store()._locked(): pass"),
    ("snapshots.git/freehand.lock", "with Snapshots(root, root)._locked(): pass"),
])
def test_shared_state_honors_cross_process_lock(tmp_path, monkeypatch, location, statement):
    from concurrent.futures import ThreadPoolExecutor, TimeoutError

    from freehand.runtime.filelock import hold

    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path))
    if location.startswith("snapshots.git/"):
        repository = tmp_path / "snapshots.git"
        repository.mkdir()
        (repository / "HEAD").touch()
    script = ("import sys\nfrom pathlib import Path\nfrom freehand import session\n"
              "from freehand.runtime import auth\nfrom freehand.snapshots import Snapshots\n"
              "root = Path(sys.argv[1])\nprint('waiting', flush=True)\n" + statement + "\n")
    with ThreadPoolExecutor(max_workers=1) as pool:
        with hold(tmp_path / location):
            child = subprocess.Popen([sys.executable, "-c", script, str(tmp_path)], stdout=subprocess.PIPE, text=True)
            result = pool.submit(child.wait, timeout=8)
            assert child.stdout.readline().strip() == "waiting"
            with pytest.raises(TimeoutError):
                result.result(timeout=0.25)
        assert result.result(timeout=5) == 0


@pytest.mark.skipif(os.name != "nt", reason="Windows access control lists")
def test_auth_write_is_private_before_and_after_replacement(tmp_path, monkeypatch):
    from freehand.runtime import auth

    def permissions(path):
        script = (
            "$acl = [IO.File]::GetAccessControl($env:FREEHAND_TEST_FILE)\n"
            "$sid = [Security.Principal.SecurityIdentifier]\n"
            "$current = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value\n"
            "$rules = @($acl.GetAccessRules($true, $true, $sid) | ForEach-Object { $_.IdentityReference.Value })\n"
            "@{ private = $acl.AreAccessRulesProtected; access = $rules; current = $current; "
            "owner = $acl.GetOwner($sid).Value } | ConvertTo-Json -Compress\n"
        )
        env = {**os.environ, "FREEHAND_TEST_FILE": str(path)}
        encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
        out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded], env=env,
                             capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=10)
        assert out.returncode == 0, out.stderr
        acl = json.loads(out.stdout)
        assert acl["private"] and acl["owner"] == acl["current"] and acl["access"] == [acl["current"]]

    replace = os.replace
    seen = []

    def check_temp_acl(src, dst):
        permissions(src)
        seen.append(True)
        replace(src, dst)

    monkeypatch.setattr(os, "replace", check_temp_acl)
    store = auth.Store(tmp_path)
    store.save({"active": None, "accounts": {}})
    assert seen == [True]
    permissions(store.path)


@pytest.mark.skipif(os.name != "nt", reason="a Windows reader can deny file replacement")
def test_session_state_is_replaced_after_a_transient_open_reader(tmp_path):
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    from freehand.runtime.agent import write_json

    target = tmp_path / "meta.json"
    target.write_text('{"status":"running"}', encoding="utf-8")
    with ThreadPoolExecutor(max_workers=1) as pool:
        with target.open("rb") as reader:
            result = pool.submit(write_json, target, {"status": "idle"})
            with pytest.raises(TimeoutError):
                result.result(timeout=0.15)
            assert json.load(reader)["status"] == "running"
        result.result(timeout=4)
    assert json.loads(target.read_text(encoding="utf-8"))["status"] == "idle"
