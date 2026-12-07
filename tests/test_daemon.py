"""The desktop app's background server: reused while it runs, replaced when idle and out of date, ended when idle."""
from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error

import pytest

from freehand import daemon


def stop(state, request):
    try:
        if os.name == "nt" and state:
            request(state, "/api/shutdown", {})
        else:
            os.kill(state["pid"], 15)
    except (ProcessLookupError, TypeError, KeyError, http.client.HTTPException):
        pass


@pytest.mark.parametrize("truncated_shutdown", [False, True])
def test_a_background_server_is_started_reused_and_replaced_by_a_newer_build(
    tmp_path, monkeypatch, truncated_shutdown
):
    original_call = daemon._call

    def call(state, path, *args, **kwargs):
        result = original_call(state, path, *args, **kwargs)
        if path == "/api/shutdown" and truncated_shutdown:
            raise http.client.IncompleteRead(b"", 12)
        return result

    monkeypatch.setattr(daemon, "_call", call)
    monkeypatch.setenv("FREEHAND_WEB_BUILD", "build-a")
    first = daemon.ensure(tmp_path)
    state = daemon.read_state()
    try:
        assert first["reused"] is False and state["build"] == "build-a"
        if os.name != "nt":
            assert oct(daemon.state_path().stat().st_mode)[-3:] == "600"       # it holds the token
        if daemon.ensure(tmp_path) != {**first, "reused": True}:
            pytest.fail("Reopening Freehand should reuse the same server.")
        assert daemon.ping(state)["busy"] is False
        monkeypatch.setenv("FREEHAND_WEB_BUILD", "build-b")                     # an update, while it is idle
        second = daemon.ensure(tmp_path)
        if second["reused"] or second["url"] == first["url"]:
            pytest.fail("An idle server should be replaced by the newer build.")
        assert daemon.ping(state) is None and daemon.read_state()["build"] == "build-b"
    finally:
        stop(daemon.read_state() or {}, original_call)


def test_an_out_of_date_server_that_is_working_is_kept(monkeypatch):
    state = {"url": "http://127.0.0.1:1/?token=t", "token": "t"}
    monkeypatch.setattr(daemon, "read_state", lambda: state)
    monkeypatch.setattr(daemon, "ping", lambda s: {"build": "old", "busy": True, "version": "0.1"})
    monkeypatch.setattr(daemon, "_call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked to stop")))
    assert daemon.ensure(__import__("pathlib").Path(".")) == {"url": state["url"], "version": "0.1", "reused": True,
                                                              "stale": True}


def test_an_idle_background_server_ends_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEHAND_WEB_IDLE_S", "1")
    monkeypatch.setenv("FREEHAND_WEB_BUILD", "idle-test")
    daemon.ensure(tmp_path)
    state = daemon.read_state()
    end = time.time() + 10
    while time.time() < end and daemon.read_state() is not None:
        time.sleep(0.2)
    assert daemon.read_state() is None and daemon.ping(state) is None
    assert json.loads(json.dumps(state))["pid"]


def test_ping_treats_an_incomplete_response_as_unavailable(monkeypatch):
    def incomplete(*args, **kwargs):
        raise http.client.IncompleteRead(b"", 12)

    monkeypatch.setattr(daemon, "_call", incomplete)
    assert daemon.ping({}) is None


@pytest.mark.parametrize("status", [409, 403, 500])
def test_a_refused_shutdown_never_starts_a_second_server(tmp_path, monkeypatch, status):
    state = {"url": "http://127.0.0.1:1/?token=t", "token": "t"}
    monkeypatch.setattr(daemon, "read_state", lambda: state)
    monkeypatch.setattr(daemon, "ping", lambda s: {"build": "old", "busy": False, "version": "0.1"})

    def refuse(state, path, body):
        assert path == "/api/shutdown"
        raise urllib.error.HTTPError(state["url"], status, "Refused", {}, None)

    def no_start(*args, **kwargs):
        pytest.fail("must not start a second server when the old one refused to stop")

    monkeypatch.setattr(daemon, "_call", refuse)
    monkeypatch.setattr(daemon.subprocess, "Popen", no_start)
    if status == 409:
        assert daemon.ensure(tmp_path) == {"url": state["url"], "version": "0.1", "reused": True, "stale": True}
    else:
        with pytest.raises(urllib.error.HTTPError) as error:
            daemon.ensure(tmp_path)
        assert error.value.code == status


@pytest.mark.skipif(os.name != "nt", reason="Windows console flags")
def test_the_windows_background_server_gets_a_hidden_console(tmp_path, monkeypatch):
    # Without a console of its own, every console program the server runs (git on each Git panel refresh) would
    # open a window of its own that flashes and takes the focus.
    import subprocess
    calls, states = [], iter([None])
    monkeypatch.setattr(daemon, "read_state", lambda: next(states, {"build": daemon.build_id(), "url": "u"}))
    monkeypatch.setattr(daemon, "ping", lambda s: {})
    monkeypatch.setattr(daemon.subprocess, "Popen", lambda *a, **k: calls.append(k))
    assert daemon.ensure(tmp_path)["reused"] is False
    flags = calls[0]["creationflags"]
    assert flags & subprocess.CREATE_NO_WINDOW and flags & subprocess.CREATE_NEW_PROCESS_GROUP
    assert not flags & subprocess.DETACHED_PROCESS
