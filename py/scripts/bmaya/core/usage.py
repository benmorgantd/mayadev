"""Local usage tracking: which top-level actions people run in the editors and menus, how long each took, and what
failed. Plain Python (sqlite3 from the standard library), no Maya and no Qt.

Only the actions a person starts are tracked: a button, a menu item, a hotkey. Never a helper inside one. Each
action has an explicit id, "<editor>.<action>" (asset_editor.save, library.apply_pose), never a function name, so
renaming a function does not split its history. Menu and hotkey runs go through tool_registry.run_tool and are
recorded there as "tool.<tool id>" with the kind "menu".

Nothing is recorded until enable() is called, which only the UI layer's startup.register() does. Tests, mayapy and
batch jobs therefore never write to the real file. BMAYA_USAGE_TRACKING=0 turns it off in a GUI session too (unset
or anything else leaves it on).

The file is %LOCALAPPDATA%\\bmaya\\usage\\usage.sqlite, or BMAYA_USAGE_DIR\\usage.sqlite. Rows hold the action id,
the kind, a timestamp, the session and the order in it, the time the handler took, and on a failure the exception
type and its first line with paths removed. They never hold asset names, paths or arguments, and never leave the
machine. A handler that asks a question includes the time the person took to answer it.

Events are kept in memory and written in batches (every FLUSH_COUNT events, after a failure, and at exit), so a
click costs a clock read and a list append. A write that fails is dropped: tracking never breaks a tool.

Renamed or merged actions: usage_aliases.json maps an old id to its new one. Queries resolve it when they read, and
the rows are never rewritten (usage_report).

Log warnings and errors: while enabled, every WARNING and ERROR the bmaya logger (bmaya.core.log) writes is also kept,
as an event of the kind "log" with the id "log.<file that logged it>", the level in error_type and the first line of
the message with paths removed. It takes no place in a session's order (seq 0) and the queries about actions skip it.
A message repeated more than MAX_LOG_REPEATS times in a session is not kept again.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from typing import TypeVar

USAGE_DIR_ENV = "BMAYA_USAGE_DIR"
USAGE_TRACKING_ENV = "BMAYA_USAGE_TRACKING"
TRACKING_OFF_VALUES = ("0", "false", "no", "off")
DB_NAME = "usage.sqlite"
SCHEMA_VERSION = 1
FLUSH_COUNT = 20
MAX_BUFFER = 1000   # a file that can't be written must not grow the buffer without end
MAX_ERROR_LENGTH = 160
ALIASES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "usage_aliases.json")

KIND_CLICK = "click"
KIND_MENU = "menu"
KIND_HOTKEY = "hotkey"
KIND_SESSION = "session"
KIND_LOG = "log"
SESSION_ACTION = "usage.session"
TOOL_PREFIX = "tool."
LOG_PREFIX = "log."
MAX_LOG_REPEATS = 5   # one message, in one session, is kept this many times
LOGGER_NAME = "bmaya"

_PATH_PATTERN = re.compile(r"[A-Za-z]:[\\/][^\s'\"]*|(?:/[^\s'\"/]+){2,}")

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    session TEXT NOT NULL,
    seq INTEGER NOT NULL,
    editor TEXT NOT NULL,
    action TEXT NOT NULL,
    kind TEXT NOT NULL,
    duration_ms REAL NOT NULL,
    ok INTEGER NOT NULL,
    error_type TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS events_action ON events (action);
CREATE INDEX IF NOT EXISTS events_session ON events (session, seq);
PRAGMA user_version = {SCHEMA_VERSION};
"""

_Row = tuple  # ts, session, seq, editor, action, kind, duration_ms, ok, error_type, error_message
F = TypeVar("F", bound=Callable)


def usage_root() -> str:
    configured = os.environ.get(USAGE_DIR_ENV)
    if configured:
        return os.path.normpath(configured)
    local = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(local, "bmaya", "usage")


def db_path() -> str:
    return os.path.join(usage_root(), DB_NAME)


def connect(path: str | None = None) -> sqlite3.Connection:
    """The usage database, made with its tables when it doesn't exist. The caller closes it."""
    path = path or db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    connection = sqlite3.connect(path, timeout=1.0)
    connection.executescript(_SCHEMA)
    return connection


def scrub_error(error: BaseException) -> tuple[str, str]:
    """(exception type, first line of its message with paths removed and the length cut)."""
    lines = str(error).strip().splitlines()
    message = _PATH_PATTERN.sub("<path>", lines[0]) if lines else ""
    return type(error).__name__, message[:MAX_ERROR_LENGTH]


class _Recorder(object):
    def __init__(self) -> None:
        self.enabled = False
        self.lock = threading.Lock()
        self.buffer: list[_Row] = []
        self.session = ""
        self.seq = 0
        self.log_counts: dict[tuple[str, str, str], int] = {}

    def reset(self) -> None:
        with self.lock:
            self.buffer = []
            self.session = ""
            self.seq = 0
            self.log_counts = {}


_STATE = _Recorder()


def enable() -> None:
    """Starts recording, unless BMAYA_USAGE_TRACKING is 0. Called by the UI layer's startup.register()."""
    _STATE.enabled = os.environ.get(USAGE_TRACKING_ENV, "").strip().lower() not in TRACKING_OFF_VALUES
    if _STATE.enabled:
        _attach_log_recorder()


def disable() -> None:
    flush()
    _STATE.enabled = False
    _detach_log_recorder()


def is_enabled() -> bool:
    return _STATE.enabled


def reset() -> None:
    """Drops what is buffered and starts a new session on the next event. For tests."""
    _STATE.reset()


def _editor_of(action: str) -> str:
    return action.split(".", 1)[0]


def _start_session_locked() -> None:
    _STATE.session = uuid.uuid4().hex[:12]
    _STATE.seq = 0
    _STATE.buffer.append((time.time(), _STATE.session, 0, _editor_of(SESSION_ACTION), SESSION_ACTION,
                          KIND_SESSION, 0.0, 1, "", ""))


def record(action: str, kind: str, duration_ms: float, error: BaseException | None = None) -> None:
    """Adds one event. Does nothing until enable(). Never raises."""
    if not _STATE.enabled:
        return
    error_type, error_message = scrub_error(error) if error is not None else ("", "")
    with _STATE.lock:
        if not _STATE.session:
            _start_session_locked()
        _STATE.seq += 1
        _STATE.buffer.append((time.time(), _STATE.session, _STATE.seq, _editor_of(action), action, kind,
                              round(duration_ms, 3), 0 if error is not None else 1, error_type, error_message))
        full = len(_STATE.buffer) >= FLUSH_COUNT or error is not None
    if full:
        flush()


def record_log(logger_file: str, level: str, message: str) -> None:
    """Adds one log warning or error as "log.<file>". Does nothing until enable(), and nothing for a message already
    kept MAX_LOG_REPEATS times in this session. Never raises."""
    if not _STATE.enabled:
        return
    lines = message.strip().splitlines()
    text = (_PATH_PATTERN.sub("<path>", lines[0]) if lines else "")[:MAX_ERROR_LENGTH]
    action = LOG_PREFIX + (os.path.splitext(os.path.basename(logger_file))[0] or "unknown").lower()
    with _STATE.lock:
        if not _STATE.session:
            _start_session_locked()
        key = (action, level, text)
        _STATE.log_counts[key] = _STATE.log_counts.get(key, 0) + 1
        if _STATE.log_counts[key] > MAX_LOG_REPEATS:
            return
        _STATE.buffer.append((time.time(), _STATE.session, 0, _editor_of(action), action, KIND_LOG, 0.0, 1, level,
                              text))
        full = len(_STATE.buffer) >= FLUSH_COUNT
    if full:
        flush()


class LogRecorder(logging.Handler):
    """Hands the bmaya logger's warnings and errors to record_log. bmaya.core.log keeps it when it sets the logger
    up again (persistent)."""

    persistent = True

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            record_log(record.pathname, record.levelname, record.getMessage())
        except Exception:
            pass   # tracking never breaks the logger


_LOG_RECORDER = LogRecorder()


def _attach_log_recorder() -> None:
    logger = logging.getLogger(LOGGER_NAME)
    if _LOG_RECORDER not in logger.handlers:
        logger.addHandler(_LOG_RECORDER)


def _detach_log_recorder() -> None:
    logging.getLogger(LOGGER_NAME).removeHandler(_LOG_RECORDER)


def flush() -> None:
    """Writes the buffered events. A failure drops them, unless the buffer is small enough to try again."""
    with _STATE.lock:
        rows, _STATE.buffer = _STATE.buffer, []
    if not rows:
        return
    try:
        connection = connect()
        try:
            with connection:
                connection.executemany(
                    "INSERT INTO events (ts, session, seq, editor, action, kind, duration_ms, ok, error_type, "
                    "error_message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        finally:
            connection.close()
    except (sqlite3.Error, OSError):
        with _STATE.lock:
            if len(rows) + len(_STATE.buffer) <= MAX_BUFFER:
                _STATE.buffer = rows + _STATE.buffer


def call(action: str, command: Callable[[], object], kind: str = KIND_CLICK) -> object:
    """command(), recorded as action. An exception is recorded and raised again unchanged. An empty action is a run
    that is not a person's (a refresh on show, a drag tick) and is not recorded."""
    if not action or not _STATE.enabled:
        return command()
    start = time.perf_counter()
    try:
        result = command()
    except Exception as error:
        record(action, kind, (time.perf_counter() - start) * 1000.0, error)
        raise
    record(action, kind, (time.perf_counter() - start) * 1000.0)
    return result


def track(action: str, kind: str = KIND_CLICK) -> Callable[[F], F]:
    """Decorator: every call of the function is recorded as action. For a handler with no run() wrapper."""

    def decorate(function: F) -> F:
        def wrapper(*args, **kwargs):
            return call(action, lambda: function(*args, **kwargs), kind)

        wrapper.__name__ = getattr(function, "__name__", "tracked")
        wrapper.__doc__ = function.__doc__
        wrapper.__wrapped__ = function   # type: ignore[attr-defined]
        return wrapper   # type: ignore[return-value]

    return decorate


# ----------------------------------------------------------------------------------------------------------------
# Aliases


def load_aliases(path: str | None = None) -> dict[str, str]:
    """{old id: new id} from usage_aliases.json. A missing or unreadable file means no aliases."""
    try:
        with open(path or ALIASES_FILE, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    aliases = data.get("aliases") if isinstance(data, dict) else None
    if not isinstance(aliases, dict):
        return {}
    return {str(old): str(new) for old, new in aliases.items() if isinstance(old, str) and isinstance(new, str)}


def resolve(action: str, aliases: dict[str, str]) -> str:
    """The current id of an action, following a chain of renames. A loop stops where it closes."""
    seen = {action}
    while action in aliases and aliases[action] not in seen:
        action = aliases[action]
        seen.add(action)
    return action


atexit.register(flush)
