"""The internal protocol: framing, limits, versions, peer users and the operation journal.

Only socketpairs and Unix sockets in tmp_path are used; there is no network.
"""

from __future__ import annotations

import json
import os
import socket
import stat
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from led.common import protocol
from led.common.paths import InsecurePathError
from led.common.protocol import (
    MAX_MESSAGE_BYTES,
    HandlerError,
    OperationJournal,
    Worker,
    new_op_id,
)
from led.common.storage import Store

ME = os.geteuid()
SOMEONE_ELSE = ME + 4242


class Crash(BaseException):
    """Stands for the process dying at a given point."""


class Counter:
    def __init__(self) -> None:
        self.runs = 0

    def __call__(self, body: dict[str, Any]) -> dict[str, Any]:
        self.runs += 1
        return {"echo": body, "run": self.runs}


@pytest.fixture
def journal_path(tmp_path: Path) -> Path:
    return tmp_path / "worker" / "journal.db"


def _worker(path: Path, handlers: dict[str, Any], allowed: tuple[int, ...] = (ME,)) -> Worker:
    store = Store(path, [protocol.JOURNAL_SCHEMA])
    return Worker(OperationJournal(store), handlers, allowed)


def _serve_once(worker: Worker) -> tuple[socket.socket, threading.Thread]:
    client, server = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    thread = threading.Thread(target=worker.serve_connection, args=(server, 5.0))
    thread.start()
    client.settimeout(5.0)
    return client, thread


def _call(worker: Worker, action: str, body: dict[str, Any], op_id: str) -> dict[str, Any]:
    client, thread = _serve_once(worker)
    try:
        return protocol.call(client, action, body, op_id, allowed_uids=(ME,), timeout=5.0)
    finally:
        thread.join(5.0)


def _raw_exchange(worker: Worker, payload: bytes) -> bytes:
    client, thread = _serve_once(worker)
    chunks = []
    with client:
        try:
            client.sendall(payload)
            client.shutdown(socket.SHUT_WR)
            while chunk := client.recv(65536):
                chunks.append(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the worker hung up without an answer
    thread.join(5.0)
    return b"".join(chunks)


def _answer_of(raw: bytes) -> dict[str, Any]:
    (length,) = protocol.HEADER.unpack(raw[: protocol.HEADER.size])
    answer = json.loads(raw[protocol.HEADER.size : protocol.HEADER.size + length])
    assert isinstance(answer, dict)
    return answer


def _frame(message: object) -> bytes:
    body = json.dumps(message).encode()
    return protocol.HEADER.pack(len(body)) + body


# -- framing -----------------------------------------------------------------


def test_a_message_round_trips_over_a_socketpair() -> None:
    a, b = socket.socketpair()
    with a, b:
        message = protocol.make_request("demo.echo", {"text": "héllo"}, new_op_id())
        protocol.send_message(a, message)
        assert protocol.recv_message(b) == message


def test_a_message_over_the_limit_is_refused_before_its_body_is_read() -> None:
    a, b = socket.socketpair()
    with a, b:
        a.sendall(protocol.HEADER.pack(MAX_MESSAGE_BYTES + 1))  # no body follows
        with pytest.raises(protocol.MessageTooLargeError):
            protocol.recv_message(b)


def test_a_message_over_the_limit_is_not_sent() -> None:
    big = {"v": 1, "type": "request", "blob": "x" * MAX_MESSAGE_BYTES}
    with pytest.raises(protocol.MessageTooLargeError):
        protocol.encode(big)


@pytest.mark.parametrize(
    "body",
    [
        b"\xff\xfe",
        b"[1, 2]",
        b"not json",
        b'{"v": 1, "v": 1, "type": "request"}',
        b'{"v": 1, "type": "request", "x": NaN}',
    ],
)
def test_malformed_bodies_are_refused(body: bytes) -> None:
    a, b = socket.socketpair()
    with a, b:
        a.sendall(protocol.HEADER.pack(len(body)) + body)
        with pytest.raises(protocol.InvalidMessageError):
            protocol.recv_message(b)


@pytest.mark.parametrize("version", [0, 2, "1", 1.0, True, None])
def test_an_unknown_version_is_refused(version: object) -> None:
    message: dict[str, Any] = {"type": "request", "op": new_op_id(), "action": "a", "body": {}}
    if version is not None:
        message["v"] = version
    a, b = socket.socketpair()
    with a, b:
        a.sendall(_frame(message))
        with pytest.raises(protocol.UnsupportedVersionError):
            protocol.recv_message(b)


def test_an_unknown_type_is_refused() -> None:
    a, b = socket.socketpair()
    with a, b:
        a.sendall(_frame({"v": 1, "type": "stream", "op": new_op_id()}))
        with pytest.raises(protocol.UnsupportedTypeError):
            protocol.recv_message(b)


def test_a_truncated_message_is_detected() -> None:
    a, b = socket.socketpair()
    with b:
        a.sendall(protocol.HEADER.pack(100) + b"{")
        a.close()
        with pytest.raises(protocol.ConnectionClosedError):
            protocol.recv_message(b)


# -- the worker refuses what it should ------------------------------------------


def test_the_worker_refuses_an_oversized_request(journal_path: Path) -> None:
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter})
    answer = _answer_of(_raw_exchange(worker, protocol.HEADER.pack(MAX_MESSAGE_BYTES + 1)))
    assert answer["status"] == "refused"
    assert answer["error"]["code"] == "message_too_large"
    assert counter.runs == 0


def test_the_worker_refuses_an_unknown_version(journal_path: Path) -> None:
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter})
    request = protocol.make_request("demo.echo", {}, new_op_id())
    request["v"] = 99
    answer = _answer_of(_raw_exchange(worker, _frame(request)))
    assert answer["status"] == "refused"
    assert answer["error"]["code"] == "unsupported_version"
    assert counter.runs == 0
    assert worker.journal.unresolved() == []


def test_the_worker_refuses_a_peer_user_not_on_the_list(journal_path: Path) -> None:
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter}, allowed=(SOMEONE_ELSE,))
    request = protocol.make_request("demo.echo", {}, new_op_id())
    raw = _raw_exchange(worker, _frame(request))
    assert raw == b"", "a refused peer gets no answer at all"
    assert counter.runs == 0


def test_the_caller_refuses_a_worker_user_not_on_the_list(journal_path: Path) -> None:
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter})
    client, thread = _serve_once(worker)
    with pytest.raises(protocol.PeerRefusedError):
        protocol.call(client, "demo.echo", {}, new_op_id(), allowed_uids=(SOMEONE_ELSE,))
    thread.join(5.0)
    assert counter.runs == 0


def test_peer_credentials_name_this_process() -> None:
    a, b = socket.socketpair()
    with a, b:
        creds = protocol.peer_credentials(a)
    assert creds.uid == ME
    assert creds.pid == os.getpid()


@pytest.mark.parametrize(
    "request_",
    [
        {"v": 1, "type": "request", "op": "short", "action": "demo.echo", "body": {}},
        {"v": 1, "type": "request", "op": "x" * 32, "action": "Demo Echo!", "body": {}},
        {"v": 1, "type": "request", "op": "x" * 32, "action": "demo.echo", "body": []},
        {"v": 1, "type": "request", "op": "x" * 32, "action": "demo.echo"},
        {"v": 1, "type": "request", "op": "x" * 32, "action": "demo.echo", "body": {}, "x": 1},
        {"v": 1, "type": "answer", "op": "x" * 32, "status": "ok"},
    ],
)
def test_invalid_requests_are_refused(journal_path: Path, request_: dict[str, Any]) -> None:
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter})
    answer = worker.handle(request_)
    assert answer["status"] == "refused"
    assert counter.runs == 0


def test_an_unknown_action_is_refused(journal_path: Path) -> None:
    worker = _worker(journal_path, {})
    answer = _call(worker, "demo.nothing", {}, new_op_id())
    assert answer["status"] == "refused"
    assert answer["error"]["code"] == "unknown_action"


# -- operation ids and the journal ---------------------------------------------


def test_a_request_runs_and_its_outcome_is_journalled(journal_path: Path) -> None:
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter})
    op_id = new_op_id()
    answer = _call(worker, "demo.echo", {"n": 1}, op_id)
    assert answer["status"] == "ok"
    assert answer["body"] == {"echo": {"n": 1}, "run": 1}
    entry = worker.journal.get(op_id)
    assert entry is not None
    assert entry.status == "ok"
    assert entry.outcome == answer


def test_a_replayed_request_returns_the_recorded_outcome_and_does_not_run_again(
    journal_path: Path,
) -> None:
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter})
    op_id = new_op_id()
    first = _call(worker, "demo.echo", {"n": 1}, op_id)
    second = _call(worker, "demo.echo", {"n": 1}, op_id)
    assert counter.runs == 1
    assert second["replayed"] is True
    assert {k: v for k, v in second.items() if k != "replayed"} == first


def test_a_clean_failure_is_recorded_and_replayed(journal_path: Path) -> None:
    runs = []

    def refuse(body: dict[str, Any]) -> dict[str, Any]:
        runs.append(body)
        raise HandlerError("not_listed", "the unit is not on the list")

    worker = _worker(journal_path, {"demo.refuse": refuse})
    op_id = new_op_id()
    first = _call(worker, "demo.refuse", {}, op_id)
    second = _call(worker, "demo.refuse", {}, op_id)
    assert first["status"] == "error"
    assert first["error"]["code"] == "not_listed"
    assert second["replayed"] is True
    assert len(runs) == 1


def test_an_op_id_reused_for_another_request_is_refused(journal_path: Path) -> None:
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter})
    op_id = new_op_id()
    _call(worker, "demo.echo", {"n": 1}, op_id)
    answer = _call(worker, "demo.echo", {"n": 2}, op_id)
    assert answer["status"] == "refused"
    assert answer["error"]["code"] == "op_id_reused"
    assert counter.runs == 1


def test_a_crash_between_journal_and_answer_replays_after_restart(
    journal_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The outcome is journalled, then the process dies before the answer leaves."""
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter})
    op_id = new_op_id()
    real_send = protocol.send_message

    def dying_send(sock: socket.socket, message: dict[str, Any], *args: Any) -> None:
        if message.get("type") == "answer":
            raise Crash("the worker died before answering")
        real_send(sock, message, *args)

    monkeypatch.setattr(protocol, "send_message", dying_send)
    client, server = socket.socketpair()
    with client:
        protocol.send_message(client, protocol.make_request("demo.echo", {"n": 1}, op_id))
        with pytest.raises(Crash):
            worker.serve_connection(server, 5.0)
    monkeypatch.setattr(protocol, "send_message", real_send)
    assert counter.runs == 1

    restarted = _worker(journal_path, {"demo.echo": counter})  # a fresh process, same journal
    answer = _call(restarted, "demo.echo", {"n": 1}, op_id)
    assert answer["status"] == "ok"
    assert answer["replayed"] is True
    assert answer["body"]["run"] == 1
    assert counter.runs == 1


def test_a_crash_after_the_effect_but_before_the_outcome_needs_reconciliation(
    journal_path: Path,
) -> None:
    """The start is journalled and the effect happens, then the process dies."""
    effects = []

    def effect_then_crash(body: dict[str, Any]) -> dict[str, Any]:
        effects.append(body)
        raise Crash("the worker died after the effect")

    worker = _worker(journal_path, {"demo.act": effect_then_crash})
    op_id = new_op_id()
    with pytest.raises(Crash):
        worker.handle(protocol.make_request("demo.act", {"unit": "demo"}, op_id))
    assert len(effects) == 1

    restarted = _worker(journal_path, {"demo.act": effect_then_crash})
    answer = _call(restarted, "demo.act", {"unit": "demo"}, op_id)
    assert answer["status"] == "needs_reconciliation"
    assert len(effects) == 1, "an operation without an outcome never runs again"
    assert restarted.journal.unresolved() == [op_id]


def test_an_unexpected_handler_error_needs_reconciliation(journal_path: Path) -> None:
    calls = []

    def broken(body: dict[str, Any]) -> dict[str, Any]:
        calls.append(body)
        raise RuntimeError("half done")

    worker = _worker(journal_path, {"demo.broken": broken})
    op_id = new_op_id()
    assert _call(worker, "demo.broken", {}, op_id)["status"] == "needs_reconciliation"
    assert _call(worker, "demo.broken", {}, op_id)["status"] == "needs_reconciliation"
    assert len(calls) == 1


# -- sockets on disk ----------------------------------------------------------


@pytest.fixture
def listener(tmp_path: Path) -> Iterator[tuple[socket.socket, Path]]:
    directory = tmp_path / "run"
    sock = protocol.bind_unix_socket(directory, "demo-worker")
    yield sock, directory
    sock.close()


def test_sockets_live_in_a_private_directory(listener: tuple[socket.socket, Path]) -> None:
    _, directory = listener
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    path = directory / "demo-worker.sock"
    assert stat.S_ISSOCK(path.lstat().st_mode)
    assert stat.S_IMODE(path.lstat().st_mode) == 0o600


def test_a_socket_directory_that_is_not_private_is_refused(tmp_path: Path) -> None:
    loose = tmp_path / "loose"
    loose.mkdir()
    loose.chmod(0o755)
    with pytest.raises(InsecurePathError):
        protocol.bind_unix_socket(loose, "demo-worker")


def test_a_call_over_a_unix_socket_path(
    listener: tuple[socket.socket, Path], journal_path: Path
) -> None:
    sock, directory = listener
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter})

    def accept_once() -> None:
        conn, _ = sock.accept()
        worker.serve_connection(conn, 5.0)

    thread = threading.Thread(target=accept_once)
    thread.start()
    answer = protocol.call(
        directory / "demo-worker.sock", "demo.echo", {"n": 3}, new_op_id(), allowed_uids=(ME,)
    )
    thread.join(5.0)
    assert answer["status"] == "ok"
    assert counter.runs == 1
