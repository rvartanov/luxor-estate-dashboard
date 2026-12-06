"""The internal protocol between LED processes.

Length-prefixed JSON over Unix stream sockets: a 4-byte big-endian length,
then that many bytes of UTF-8 JSON holding one object. Messages larger than
:data:`MAX_MESSAGE_BYTES` are refused before their body is read. Every
message carries the protocol version ``v`` and a ``type``; an unknown version
or type is refused. Today there are two types, ``request`` and ``answer``:
one request, one answer, then the connection closes. A stream type can be
added later under its own ``type``.

Each side checks the peer's Unix user with ``SO_PEERCRED`` against an
allow-list before anything else is read or sent.

Every request carries an operation id. The worker writes it to a durable
journal (:class:`OperationJournal`) before running the operation and records
the outcome after. A request repeated with a known id returns the recorded
outcome and never runs twice; an id that started but has no outcome answers
``needs_reconciliation`` and waits for a person.

Only JSON is ever decoded: no pickle, no eval, no code from the wire.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import socket
import stat
import struct
import uuid
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from led.common.paths import ensure_private_dir
from led.common.storage import Migration, Schema, Store, utc_now

log = logging.getLogger(__name__)

PROTOCOL_VERSION = 1
MAX_MESSAGE_BYTES = 1024 * 1024
HEADER = struct.Struct(">I")
DEFAULT_TIMEOUT = 30.0

TYPE_REQUEST = "request"
TYPE_ANSWER = "answer"
KNOWN_TYPES = frozenset({TYPE_REQUEST, TYPE_ANSWER})

STATUS_OK = "ok"
STATUS_ERROR = "error"  # the operation ran and failed cleanly, with no effect
STATUS_REFUSED = "refused"  # the request was not accepted; nothing ran
STATUS_NEEDS_RECONCILIATION = "needs_reconciliation"
STATUSES = frozenset({STATUS_OK, STATUS_ERROR, STATUS_REFUSED, STATUS_NEEDS_RECONCILIATION})

_OP_ID = re.compile(r"[A-Za-z0-9_-]{16,128}")
_ACTION = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*")

Json = dict[str, Any]


class ProtocolError(Exception):
    """A message broke the protocol. ``code`` is a stable reason."""

    code = "protocol_error"


class MessageTooLargeError(ProtocolError):
    code = "message_too_large"


class UnsupportedVersionError(ProtocolError):
    code = "unsupported_version"


class UnsupportedTypeError(ProtocolError):
    code = "unsupported_type"


class InvalidMessageError(ProtocolError):
    code = "invalid_message"


class ConnectionClosedError(ProtocolError):
    code = "connection_closed"


class PeerRefusedError(ProtocolError):
    code = "peer_refused"


class HandlerError(Exception):
    """Raised by a handler for a clean failure: nothing was changed."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code, detail)
        self.code = code
        self.detail = detail


# -- framing ----------------------------------------------------------------


def _reject_constant(name: str) -> Any:
    raise InvalidMessageError(f"{name} is not valid JSON")


def _no_duplicates(pairs: list[tuple[str, Any]]) -> Json:
    result: Json = {}
    for key, value in pairs:
        if key in result:
            raise InvalidMessageError(f"duplicate key {key!r}")
        result[key] = value
    return result


def encode(message: Json, max_bytes: int = MAX_MESSAGE_BYTES) -> bytes:
    body = json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )
    if len(body) > max_bytes:
        raise MessageTooLargeError(f"message of {len(body)} bytes exceeds {max_bytes}")
    return HEADER.pack(len(body)) + body


def decode_body(body: bytes) -> Json:
    try:
        message = json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_no_duplicates,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise InvalidMessageError("message is not valid UTF-8 JSON") from exc
    if not isinstance(message, dict):
        raise InvalidMessageError("message must be a JSON object")
    return message


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        chunk = sock.recv(min(size - len(chunks), 65536))
        if not chunk:
            raise ConnectionClosedError("peer closed the connection mid-message")
        chunks += chunk
    return bytes(chunks)


def send_message(sock: socket.socket, message: Json, max_bytes: int = MAX_MESSAGE_BYTES) -> None:
    sock.sendall(encode(message, max_bytes))


def recv_message(sock: socket.socket, max_bytes: int = MAX_MESSAGE_BYTES) -> Json:
    """Read one message. A length above ``max_bytes`` is refused unread."""
    (length,) = HEADER.unpack(_recv_exact(sock, HEADER.size))
    if length > max_bytes:
        raise MessageTooLargeError(f"announced length {length} exceeds {max_bytes}")
    if length == 0:
        raise InvalidMessageError("empty message")
    message = decode_body(_recv_exact(sock, length))
    check_envelope(message)
    return message


def check_envelope(message: Json) -> None:
    """Refuse an unknown version or type. Runs before anything else is read."""
    version = message.get("v")
    if type(version) is not int or version != PROTOCOL_VERSION:
        raise UnsupportedVersionError(f"protocol version {version!r} is not supported")
    if message.get("type") not in KNOWN_TYPES:
        raise UnsupportedTypeError(f"message type {message.get('type')!r} is not supported")


# -- peers and sockets ------------------------------------------------------


@dataclass(frozen=True)
class PeerCredentials:
    pid: int
    uid: int
    gid: int


def peer_credentials(sock: socket.socket) -> PeerCredentials:
    """The process, user and group on the other end of a Unix socket (Linux)."""
    fmt = "3i"
    raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize(fmt))
    pid, uid, gid = struct.unpack(fmt, raw)
    return PeerCredentials(pid, uid, gid)


def check_peer(sock: socket.socket, allowed_uids: Collection[int]) -> PeerCredentials:
    """Refuse the peer unless its Unix user is on the allow-list."""
    if sock.family != socket.AF_UNIX:
        raise PeerRefusedError("only Unix sockets are accepted")
    creds = peer_credentials(sock)
    if creds.uid not in allowed_uids:
        raise PeerRefusedError(f"peer user {creds.uid} is not allowed")
    return creds


def socket_path(directory: Path, name: str) -> Path:
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", name):
        raise ValueError(f"bad socket name {name!r}")
    return ensure_private_dir(Path(directory)) / f"{name}.sock"


def bind_unix_socket(directory: Path, name: str, backlog: int = 16) -> socket.socket:
    """Listen on ``<directory>/<name>.sock``; the directory is private (0700)."""
    path = socket_path(directory, name)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISSOCK(st.st_mode):
            raise ProtocolError(f"{path} exists and is not a socket")
        path.unlink()  # a stale socket from an earlier run
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        listener.bind(str(path))
        os.chmod(path, 0o600)
        listener.listen(backlog)
    except BaseException:
        listener.close()
        raise
    return listener


# -- messages ---------------------------------------------------------------


def new_op_id() -> str:
    """A fresh operation id. Keep it to retry the same operation."""
    return uuid.uuid4().hex


def make_request(action: str, body: Json, op_id: str) -> Json:
    return {
        "v": PROTOCOL_VERSION,
        "type": TYPE_REQUEST,
        "op": op_id,
        "action": action,
        "body": body,
    }


def make_answer(
    op_id: str | None,
    status: str,
    body: Json | None = None,
    error: Json | None = None,
    replayed: bool = False,
) -> Json:
    answer: Json = {"v": PROTOCOL_VERSION, "type": TYPE_ANSWER, "op": op_id, "status": status}
    if body is not None:
        answer["body"] = body
    if error is not None:
        answer["error"] = error
    if replayed:
        answer["replayed"] = True
    return answer


def _refusal(op_id: str | None, code: str, detail: str = "") -> Json:
    return make_answer(op_id, STATUS_REFUSED, error={"code": code, "detail": detail})


def parse_request(message: Json) -> tuple[str, str, Json]:
    if message.get("type") != TYPE_REQUEST:
        raise UnsupportedTypeError("a worker accepts requests only")
    if set(message) != {"v", "type", "op", "action", "body"}:
        raise InvalidMessageError("a request has exactly v, type, op, action and body")
    op_id, action, body = message["op"], message["action"], message["body"]
    if not isinstance(op_id, str) or not _OP_ID.fullmatch(op_id):
        raise InvalidMessageError("op must be 16 to 128 letters, digits, '-' or '_'")
    if not isinstance(action, str) or len(action) > 64 or not _ACTION.fullmatch(action):
        raise InvalidMessageError("action must be a dotted lower-case name")
    if not isinstance(body, dict):
        raise InvalidMessageError("body must be a JSON object")
    return op_id, action, body


def request_digest(action: str, body: Json) -> str:
    canonical = json.dumps(
        {"action": action, "body": body}, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# -- the durable operation journal -----------------------------------------

JOURNAL_SCHEMA = Schema(
    "op_journal",
    (
        Migration(
            1,
            "create op_journal",
            (
                """CREATE TABLE op_journal (
                    op_id TEXT PRIMARY KEY,
                    action TEXT NOT NULL,
                    request_digest TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    status TEXT,
                    outcome TEXT
                ) STRICT""",
            ),
        ),
    ),
)


@dataclass(frozen=True)
class JournalEntry:
    op_id: str
    action: str
    request_digest: str
    started_at: str
    finished_at: str | None
    status: str | None
    outcome: Json | None


class OperationJournal:
    """The worker's record of every operation, written before and after it runs."""

    def __init__(self, store: Store) -> None:
        if JOURNAL_SCHEMA.name not in {s.name for s in store.schemas}:
            raise ValueError("the store was opened without the journal schema")
        self._store = store

    def get(self, op_id: str) -> JournalEntry | None:
        with self._store.reading() as conn:
            row = conn.execute(
                "SELECT op_id, action, request_digest, started_at, finished_at, status, outcome "
                "FROM op_journal WHERE op_id = ?",
                (op_id,),
            ).fetchone()
        if row is None:
            return None
        outcome = json.loads(row[6]) if row[6] is not None else None
        return JournalEntry(
            op_id=str(row[0]),
            action=str(row[1]),
            request_digest=str(row[2]),
            started_at=str(row[3]),
            finished_at=row[4],
            status=row[5],
            outcome=outcome,
        )

    def begin(self, op_id: str, action: str, digest: str) -> JournalEntry | None:
        """Record the start durably. Returns the earlier entry if the id is known."""
        with self._store.transaction() as conn:
            row = conn.execute("SELECT 1 FROM op_journal WHERE op_id = ?", (op_id,)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO op_journal (op_id, action, request_digest, started_at) "
                    "VALUES (?, ?, ?, ?)",
                    (op_id, action, digest, utc_now()),
                )
                return None
        return self.get(op_id)

    def finish(self, op_id: str, status: str, outcome: Json) -> None:
        text = json.dumps(outcome, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._store.transaction() as conn:
            changed = conn.execute(
                "UPDATE op_journal SET finished_at = ?, status = ?, outcome = ? "
                "WHERE op_id = ? AND status IS NULL",
                (utc_now(), status, text, op_id),
            ).rowcount
        if changed != 1:
            raise ProtocolError(f"operation {op_id} was not open in the journal")

    def unresolved(self) -> list[str]:
        """Operation ids that started and have no recorded outcome."""
        with self._store.reading() as conn:
            rows = conn.execute(
                "SELECT op_id FROM op_journal WHERE status IS NULL ORDER BY started_at"
            ).fetchall()
        return [str(r[0]) for r in rows]


# -- the worker side --------------------------------------------------------

Handler = Callable[[Json], Json]


class Worker:
    """Answers requests on behalf of one worker process, one per connection."""

    def __init__(
        self,
        journal: OperationJournal,
        handlers: Mapping[str, Handler],
        allowed_uids: Collection[int],
        max_bytes: int = MAX_MESSAGE_BYTES,
    ) -> None:
        self.journal = journal
        self.handlers = dict(handlers)
        self.allowed_uids = frozenset(allowed_uids)
        self.max_bytes = max_bytes

    def handle(self, message: Json) -> Json:
        """Turn one checked envelope into an answer, through the journal."""
        try:
            op_id, action, body = parse_request(message)
        except ProtocolError as exc:
            op = message.get("op")
            return _refusal(op if isinstance(op, str) else None, exc.code, str(exc))
        handler = self.handlers.get(action)
        if handler is None:
            return _refusal(op_id, "unknown_action", action)
        digest = request_digest(action, body)
        earlier = self.journal.begin(op_id, action, digest)
        if earlier is not None:
            if earlier.request_digest != digest or earlier.action != action:
                return _refusal(op_id, "op_id_reused", "this id was used for another request")
            if earlier.status is None or earlier.outcome is None:
                return make_answer(op_id, STATUS_NEEDS_RECONCILIATION)
            return {**earlier.outcome, "replayed": True}
        try:
            result = handler(body)
        except HandlerError as exc:
            answer = make_answer(
                op_id, STATUS_ERROR, error={"code": exc.code, "detail": exc.detail}
            )
        except Exception:
            # The effect may or may not have happened: no outcome is recorded,
            # so a person reconciles it and a retry never runs it again.
            log.exception("operation %s (%s) failed without a known outcome", op_id, action)
            return make_answer(op_id, STATUS_NEEDS_RECONCILIATION)
        else:
            answer = make_answer(op_id, STATUS_OK, body=result)
        self.journal.finish(op_id, str(answer["status"]), answer)
        return answer

    def serve_connection(self, conn: socket.socket, timeout: float = DEFAULT_TIMEOUT) -> None:
        """Check the peer, read one request, answer it and close."""
        with conn:
            conn.settimeout(timeout)
            try:
                check_peer(conn, self.allowed_uids)
            except PeerRefusedError as exc:
                log.warning("refused connection: %s", exc)
                return  # nothing is read from or sent to a refused peer
            try:
                message = recv_message(conn, self.max_bytes)
            except ConnectionClosedError:
                return
            except ProtocolError as exc:
                send_message(conn, _refusal(None, exc.code, str(exc)))
                return
            send_message(conn, self.handle(message), self.max_bytes)

    def serve_forever(self, listener: socket.socket) -> None:  # pragma: no cover - loop
        while True:
            conn, _ = listener.accept()
            try:
                self.serve_connection(conn)
            except (OSError, ProtocolError) as exc:
                log.warning("connection ended with an error: %s", exc)


# -- the calling side -------------------------------------------------------


def call(
    target: Path | socket.socket,
    action: str,
    body: Json,
    op_id: str,
    allowed_uids: Collection[int],
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = MAX_MESSAGE_BYTES,
) -> Json:
    """Send one request and return the answer. Retry with the same ``op_id``."""
    if isinstance(target, socket.socket):
        sock = target
    else:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect(str(target))
        except BaseException:
            sock.close()
            raise
    with sock:
        sock.settimeout(timeout)
        check_peer(sock, allowed_uids)
        send_message(sock, make_request(action, body, op_id), max_bytes)
        answer = recv_message(sock, max_bytes)
    if answer.get("type") != TYPE_ANSWER or answer.get("status") not in STATUSES:
        raise InvalidMessageError("expected an answer")
    return answer
