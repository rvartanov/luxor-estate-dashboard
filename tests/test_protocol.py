"""The internal protocol: framing, limits, versions, peer users and the operation journal.

Only socketpairs and Unix sockets in tmp_path are used; there is no network.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import stat
import threading
import time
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


def test_an_op_id_reused_for_another_action_is_refused(journal_path: Path) -> None:
    first, second = Counter(), Counter()
    worker = _worker(journal_path, {"demo.echo": first, "demo.other": second})
    op_id = new_op_id()
    _call(worker, "demo.echo", {"n": 1}, op_id)
    answer = _call(worker, "demo.other", {"n": 1}, op_id)
    assert answer["status"] == "refused"
    assert answer["error"]["code"] == "op_id_reused"
    assert "replayed" not in answer
    assert (first.runs, second.runs) == (1, 0)


def test_an_op_id_reused_while_its_outcome_is_unknown_is_refused(journal_path: Path) -> None:
    """A different request never gets the old answer, not even needs_reconciliation."""
    calls = []

    def broken(body: dict[str, Any]) -> dict[str, Any]:
        calls.append(body)
        raise RuntimeError("half done")

    worker = _worker(journal_path, {"demo.broken": broken})
    op_id = new_op_id()
    assert _call(worker, "demo.broken", {"n": 1}, op_id)["status"] == "needs_reconciliation"
    answer = _call(worker, "demo.broken", {"n": 2}, op_id)
    assert answer["status"] == "refused"
    assert answer["error"]["code"] == "op_id_reused"
    assert len(calls) == 1


def test_a_crash_between_journal_and_answer_replays_after_restart(
    journal_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The outcome is journalled, then the process dies before the answer leaves."""
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter})
    op_id = new_op_id()
    real_send = protocol.send_message

    def dying_send(sock: socket.socket, message: dict[str, Any], *args: Any, **kw: Any) -> None:
        if message.get("type") == "answer":
            raise Crash("the worker died before answering")
        real_send(sock, message, *args, **kw)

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


# -- M1: workers as different users reach each other through a shared group ----

SHARED_GID = next((g for g in os.getgroups() if g != os.getgid()), os.getgid())


def test_a_shared_socket_is_group_reachable_and_nothing_more(tmp_path: Path) -> None:
    directory = tmp_path / "run"
    sock = protocol.bind_unix_socket(directory, "demo-worker", group=SHARED_GID)
    with sock:
        dir_st = directory.stat()
        sock_st = (directory / "demo-worker.sock").lstat()
    assert stat.S_IMODE(dir_st.st_mode) == 0o710
    assert dir_st.st_gid == SHARED_GID
    assert stat.S_IMODE(sock_st.st_mode) == 0o660
    assert sock_st.st_gid == SHARED_GID
    assert not dir_st.st_mode & 0o007, "others get nothing"
    assert not sock_st.st_mode & 0o007


def test_a_shared_directory_with_another_group_is_refused(tmp_path: Path) -> None:
    directory = tmp_path / "run"
    directory.mkdir()
    directory.chmod(0o710)
    with pytest.raises(InsecurePathError):
        protocol.bind_unix_socket(directory, "demo-worker", group=os.getgid() + 4242)


def test_a_shared_directory_open_to_others_is_refused(tmp_path: Path) -> None:
    directory = tmp_path / "run"
    directory.mkdir()
    os.chown(directory, -1, SHARED_GID)
    directory.chmod(0o711)
    with pytest.raises(InsecurePathError):
        protocol.bind_unix_socket(directory, "demo-worker", group=SHARED_GID)


def test_a_peer_that_can_connect_but_is_not_listed_is_refused(
    tmp_path: Path, journal_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    directory = tmp_path / "run"
    listener = protocol.bind_unix_socket(directory, "demo-worker", group=SHARED_GID)
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter}, allowed=(SOMEONE_ELSE,))

    def accept_once() -> None:
        conn, _ = listener.accept()
        worker.serve_connection(conn, 5.0)

    thread = threading.Thread(target=accept_once)
    thread.start()
    secret = "do-not-log-this-payload"
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(5.0)
    with listener, client, caplog.at_level(logging.WARNING, logger=protocol.__name__):
        client.connect(str(directory / "demo-worker.sock"))  # the modes let it in
        try:
            protocol.send_message(
                client, protocol.make_request("demo.echo", {"s": secret}, new_op_id())
            )
            received = client.recv(65536)
        except (BrokenPipeError, ConnectionResetError):
            received = b""
        thread.join(5.0)
    assert received == b"", "a refused peer gets no answer"
    assert counter.runs == 0
    assert f"uid={ME}" in caplog.text
    assert secret not in caplog.text


# -- M2: a duplicate while the first run is still going --------------------------


def test_a_duplicate_during_the_first_run_is_in_progress_and_runs_once(
    journal_path: Path,
) -> None:
    started = threading.Event()
    release = threading.Event()
    effects: list[dict[str, Any]] = []

    def slow(body: dict[str, Any]) -> dict[str, Any]:
        effects.append(body)
        started.set()
        assert release.wait(5.0)
        return {"done": True}

    worker = _worker(journal_path, {"demo.slow": slow})
    op_id = new_op_id()
    request = protocol.make_request("demo.slow", {"unit": "demo"}, op_id)
    answers: dict[str, dict[str, Any]] = {}
    first = threading.Thread(target=lambda: answers.update(first=worker.handle(request)))
    first.start()
    assert started.wait(5.0)
    second = threading.Thread(target=lambda: answers.update(second=worker.handle(request)))
    second.start()
    second.join(5.0)
    release.set()
    first.join(5.0)
    assert answers["first"]["status"] == "ok"
    assert answers["second"]["status"] == "in_progress"
    assert len(effects) == 1
    third = worker.handle(request)
    assert third["status"] == "ok"
    assert third["replayed"] is True
    assert len(effects) == 1
    entry = worker.journal.get(op_id)
    assert entry is not None
    assert entry.owner_boot == worker.journal.boot_id
    assert entry.owner_pid == os.getpid()


def test_two_threads_racing_with_one_op_id_run_the_effect_once(journal_path: Path) -> None:
    effects: list[int] = []
    lock = threading.Lock()

    def act(body: dict[str, Any]) -> dict[str, Any]:
        with lock:
            effects.append(1)
        time.sleep(0.05)
        return {"done": True}

    worker = _worker(journal_path, {"demo.act": act})
    request = protocol.make_request("demo.act", {}, new_op_id())
    barrier = threading.Barrier(2)
    answers: list[dict[str, Any]] = []

    def go() -> None:
        barrier.wait(5.0)
        answers.append(worker.handle(request))

    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5.0)
    assert len(effects) == 1
    statuses = sorted(a["status"] for a in answers)
    assert statuses in (["in_progress", "ok"], ["ok", "ok"])


def test_an_operation_from_an_earlier_start_needs_reconciliation_not_in_progress(
    journal_path: Path,
) -> None:
    worker = _worker(journal_path, {"demo.act": Counter()})
    op_id = new_op_id()
    worker.journal.begin(op_id, "demo.act", protocol.request_digest("demo.act", {}))
    assert worker.handle(protocol.make_request("demo.act", {}, op_id))["status"] == "in_progress"
    restarted = _worker(journal_path, {"demo.act": Counter()})
    answer = restarted.handle(protocol.make_request("demo.act", {}, op_id))
    assert answer["status"] == "needs_reconciliation"
    assert restarted.journal.unresolved() == [op_id]


# -- L1: an answer too large to send ----------------------------------------------


def test_an_answer_too_large_is_recorded_as_an_error(journal_path: Path) -> None:
    runs: list[int] = []

    def huge(body: dict[str, Any]) -> dict[str, Any]:
        runs.append(1)
        return {"blob": "x" * MAX_MESSAGE_BYTES}

    worker = _worker(journal_path, {"demo.huge": huge})
    op_id = new_op_id()
    answer = _call(worker, "demo.huge", {}, op_id)
    assert answer["status"] == "error"
    assert answer["error"]["code"] == "answer_too_large"
    entry = worker.journal.get(op_id)
    assert entry is not None
    assert entry.status == "error"
    replay = _call(worker, "demo.huge", {}, op_id)
    assert replay["error"]["code"] == "answer_too_large"
    assert len(runs) == 1


# -- L2: one total deadline per message ------------------------------------------


def _drip(sock: socket.socket, data: bytes, pause: float, stop: threading.Event) -> None:
    for byte in data:
        if stop.wait(pause):
            return
        try:
            sock.send(bytes([byte]))
        except OSError:
            return


def test_a_slow_drip_peer_is_cut_off_by_the_total_deadline() -> None:
    a, b = socket.socketpair()
    stop = threading.Event()
    data = _frame(protocol.make_request("demo.echo", {"pad": "x" * 200}, new_op_id()))
    # One byte every 20 ms never trips a per-read timeout of 0.3 s, but the
    # whole message would take seconds.
    dripper = threading.Thread(target=_drip, args=(a, data, 0.02, stop))
    dripper.start()
    began = time.monotonic()
    with a, b:
        with pytest.raises(protocol.MessageTimeoutError):
            protocol.recv_message(b, timeout=0.3)
        stop.set()
        dripper.join(5.0)
    assert time.monotonic() - began < 2.0


def test_the_worker_drops_a_slow_drip_peer(journal_path: Path) -> None:
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter})
    client, server = socket.socketpair()
    stop = threading.Event()
    data = _frame(protocol.make_request("demo.echo", {"pad": "x" * 200}, new_op_id()))
    dripper = threading.Thread(target=_drip, args=(client, data, 0.02, stop))
    dripper.start()
    worker.serve_connection(server, timeout=0.3)
    stop.set()
    dripper.join(5.0)
    client.close()
    assert counter.runs == 0


# -- L4: the crash points of 01 ---------------------------------------------------


def test_a_crash_before_the_journal_lets_the_retry_run_once(
    journal_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing was written and nothing happened: the retry simply runs."""
    counter = Counter()
    worker = _worker(journal_path, {"demo.echo": counter})
    op_id = new_op_id()

    def die(*args: Any) -> None:
        raise Crash("the worker died before writing the journal")

    monkeypatch.setattr(worker.journal, "begin", die)
    with pytest.raises(Crash):
        worker.handle(protocol.make_request("demo.echo", {"n": 1}, op_id))
    assert counter.runs == 0

    restarted = _worker(journal_path, {"demo.echo": counter})
    assert restarted.journal.get(op_id) is None
    answer = _call(restarted, "demo.echo", {"n": 1}, op_id)
    assert answer["status"] == "ok"
    assert "replayed" not in answer
    assert counter.runs == 1


def test_a_crash_after_the_journal_before_the_effect_needs_reconciliation(
    journal_path: Path,
) -> None:
    """The start is on record but the outcome is not: the worker cannot know
    whether the effect happened, so it never runs it again and asks a person."""
    effects: list[dict[str, Any]] = []

    def crash_then_effect(body: dict[str, Any]) -> dict[str, Any]:
        raise Crash("the worker died before the effect")

    worker = _worker(journal_path, {"demo.act": crash_then_effect})
    op_id = new_op_id()
    with pytest.raises(Crash):
        worker.handle(protocol.make_request("demo.act", {}, op_id))

    def effect(body: dict[str, Any]) -> dict[str, Any]:
        effects.append(body)
        return {}

    restarted = _worker(journal_path, {"demo.act": effect})
    answer = _call(restarted, "demo.act", {}, op_id)
    assert answer["status"] == "needs_reconciliation"
    assert effects == []
    assert restarted.journal.unresolved() == [op_id]
