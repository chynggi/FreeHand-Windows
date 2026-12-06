"""Cross-process leases used by the Windows CLI, Web, and runtime."""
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
