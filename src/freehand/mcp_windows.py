"""Windows loopback transport for a persistent MCP stdio server."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hmac
import json
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
from typing import Any, BinaryIO

from freehand.mcp import Client, McpError, TIMEOUT_S
from freehand.runtime import filelock, privatefile

Endpoint = tuple[int, bytes]


def _proof(key: bytes, role: bytes, offer: bytes, challenge: bytes) -> bytes:
    return hmac.digest(key, role + offer + challenge, "sha256")


def _packet(conn: socket.socket, data: dict[str, Any]) -> None:
    conn.sendall((json.dumps(data, ensure_ascii=False) + "\n").encode("utf-8"))


def request(endpoint: Endpoint, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    port, key = endpoint
    with socket.create_connection(("127.0.0.1", port), timeout=min(2, timeout)) as conn:
        with conn.makefile("rb") as incoming:
            offer = secrets.token_bytes(32)
            conn.sendall(offer)
            challenge, proof = incoming.read(32), incoming.read(32)
            if len(challenge) != 32 or not hmac.compare_digest(proof, _proof(key, b"server", offer, challenge)):
                raise McpError("the persistent MCP proxy could not prove its identity")
            conn.sendall(_proof(key, b"client", offer, challenge))
            conn.settimeout(timeout)
            _packet(conn, payload)
            packet = incoming.readline()
    if not packet:
        raise McpError("the persistent MCP proxy closed without answering")
    data = json.loads(packet)
    if not isinstance(data, dict):
        raise McpError("the persistent MCP proxy returned an invalid answer")
    if data.get("error"):
        raise McpError(str(data["error"]))
    return data


def _authenticate(conn: socket.socket, incoming: BinaryIO, key: bytes) -> bool:
    conn.settimeout(2)
    offer = incoming.read(32)
    if len(offer) != 32:
        return False
    challenge = secrets.token_bytes(32)
    conn.sendall(challenge + _proof(key, b"server", offer, challenge))
    return hmac.compare_digest(incoming.read(32), _proof(key, b"client", offer, challenge))


def _read_state(path: Path) -> Endpoint | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        port, key = data["port"], bytes.fromhex(data["key"])
        if type(port) is int and 0 < port < 65536 and len(key) == 32:
            return port, key
    except (FileNotFoundError, ValueError, TypeError, KeyError):
        pass
    return None


def serve(path: Path, name: str, spec: dict[str, Any], idle_s: float) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    with filelock.hold(path.with_suffix(".live"), blocking=False), socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(16)
        listener.settimeout(min(1, idle_s))
        port = listener.getsockname()[1]
        lock = path.with_suffix(".lock")
        with Client(name, spec) as client:
            with filelock.hold(lock):
                privatefile.write_private(path, json.dumps({"port": port, "key": key.hex()}))
            try:
                _serve_requests(listener, key, client, idle_s)
            finally:
                with filelock.hold(lock):
                    if _read_state(path) == (port, key):
                        path.unlink(missing_ok=True)
    return 0


def _serve_tool(conn: socket.socket, client: Client, req: dict[str, Any]) -> None:
    with conn:
        try:
            if req["op"] == "tools":
                reply = {"tools": client.tools()}
            else:
                reply = {"result": client.call(str(req.get("tool") or ""), dict(req.get("arguments") or {}))}
        except (McpError, OSError, TypeError, ValueError) as exc:
            reply = {"error": str(exc) or exc.__class__.__name__}
        try:
            _packet(conn, reply)
        except OSError:
            pass


def _serve_requests(listener: socket.socket, key: bytes, client: Client, idle_s: float) -> None:
    deadline = time.monotonic() + idle_s
    pending = set()
    with ThreadPoolExecutor(max_workers=1) as worker:
        while pending or time.monotonic() < deadline:
            if pending:
                deadline = time.monotonic() + idle_s
                pending = {future for future in pending if not future.done()}
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            try:
                with conn.makefile("rb") as incoming:
                    if not _authenticate(conn, incoming, key):
                        continue
                    conn.settimeout(2)
                    packet = incoming.readline()
                    if not packet:
                        continue
                req = json.loads(packet)
                if not isinstance(req, dict):
                    continue
                op = req.get("op")
                if op in ("tools", "call"):
                    pending.add(worker.submit(_serve_tool, conn, client, req))
                    conn = None  # The worker owns the connection from here.
                elif op == "stop" and any(not future.done() for future in pending):
                    _packet(conn, {"error": "the persistent MCP server is busy"})
                elif op in ("ping", "stop"):
                    _packet(conn, {"ok": True})
                    if op == "stop":
                        return
                else:
                    _packet(conn, {"error": "unknown persistent MCP operation"})
                deadline = time.monotonic() + idle_s
            except (OSError, ValueError):
                pass
            finally:
                if conn is not None:
                    conn.close()


class PersistentClient:
    def __init__(self, path: Path, name: str, timeout: float = TIMEOUT_S) -> None:
        self.path, self.name, self.timeout = path, name, timeout

    def __enter__(self) -> PersistentClient:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with filelock.hold(self.path.with_suffix(".start")):
            try:
                self.endpoint = self._ensure()
            except OSError as exc:
                raise McpError(f"could not start the persistent MCP server: {exc}") from None
        return self

    def _ensure(self) -> Endpoint:
        proc = None
        deadline = time.monotonic() + min(15, self.timeout)
        try:
            while time.monotonic() < deadline:
                endpoint = self._ready()
                if endpoint is not None:
                    proc = None
                    return endpoint
                if proc is None and not self._running():
                    with filelock.hold(self.path.with_suffix(".lock")):
                        self.path.unlink(missing_ok=True)
                    prefix = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "freehand"]
                    proc = subprocess.Popen([*prefix, "mcp", "_daemon", self.name],
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL,
                                            # hidden console: the servers it runs open no windows
                                            creationflags=subprocess.CREATE_NO_WINDOW |
                                            subprocess.CREATE_NEW_PROCESS_GROUP)
                if proc is not None and proc.poll() is not None:
                    raise McpError(f"the persistent server stopped during startup (exit status {proc.returncode})")
                time.sleep(0.05)
            raise McpError("the persistent server did not start in time")
        finally:
            if proc is not None and proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)

    def _running(self) -> bool:
        # The OS releases this lock on a crash, even when the stale endpoint file is still present.
        try:
            with filelock.hold(self.path.with_suffix(".live"), blocking=False):
                return False
        except BlockingIOError:
            return True

    def _ready(self) -> Endpoint | None:
        if not self._running():
            return None
        with filelock.hold(self.path.with_suffix(".lock"), shared=True):
            endpoint = _read_state(self.path)
        if endpoint is not None:
            try:
                if request(endpoint, {"op": "ping"}, min(2, self.timeout)).get("ok"):
                    return endpoint
            except TimeoutError:
                if self._running():
                    raise McpError("the existing persistent MCP proxy did not answer") from None
            except (OSError, McpError, ValueError):
                pass
        return None

    def __exit__(self, *exc: Any) -> None:
        pass

    def _exchange(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return request(self.endpoint, payload, self.timeout)
        except (OSError, ValueError) as exc:
            raise McpError(f"could not reach the persistent MCP server: {exc}") from None

    def tools(self) -> list[dict[str, Any]]:
        return list(self._exchange({"op": "tools"}).get("tools") or [])

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return dict(self._exchange({"op": "call", "tool": tool, "arguments": arguments}).get("result") or {})
