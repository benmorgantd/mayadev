"""Questions about the usage data (bmaya.core.usage): what is used most, what people do first, how long actions take,
what fails, and which ids in the data have no code any more. Plain Python.

Every query resolves aliases (usage_aliases.json) while reading, so a renamed action keeps one history.

    python -m bmaya.core.usage_report            # a summary of the last 30 days
    python -m bmaya.core.usage_report 7 asset_editor
"""

from __future__ import annotations

import ast
import datetime
import pathlib
import re
import sqlite3
import statistics
import sys
import time
from dataclasses import dataclass

from bmaya.core import usage

ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")


@dataclass
class ActionStats:
    action: str
    count: int
    errors: int
    median_ms: float
    p90_ms: float


def _since(days: float | None) -> float:
    return time.time() - days * 86400.0 if days else 0.0


def _rows(connection: sqlite3.Connection, days: float | None, editor: str | None,
          aliases: dict[str, str] | None) -> list[tuple]:
    """(ts, session, seq, action, kind, duration_ms, ok) of every real event in range, with ids resolved. The
    editor is the resolved id's prefix, so a renamed action counts under its new editor."""
    aliases = usage.load_aliases() if aliases is None else aliases
    rows = connection.execute(
        "SELECT ts, session, seq, action, kind, duration_ms, ok FROM events WHERE kind NOT IN (?, ?) AND ts >= ? "
        "ORDER BY ts, id", (usage.KIND_SESSION, usage.KIND_LOG, _since(days))).fetchall()
    resolved = [(ts, session, seq, usage.resolve(action, aliases), kind, ms, ok)
                for ts, session, seq, action, kind, ms, ok in rows]
    if editor:
        resolved = [row for row in resolved if row[3].split(".", 1)[0] == editor]
    return resolved


def top_actions(connection: sqlite3.Connection, limit: int = 20, days: float | None = None,
                editor: str | None = None, aliases: dict[str, str] | None = None) -> list[ActionStats]:
    """The most used actions with their error count and duration median and 90th percentile."""
    grouped: dict[str, list[tuple]] = {}
    for row in _rows(connection, days, editor, aliases):
        grouped.setdefault(row[3], []).append(row)
    stats = []
    for action, rows in grouped.items():
        times = sorted(row[5] for row in rows)
        stats.append(ActionStats(action, len(rows), sum(1 for row in rows if not row[6]),
                                 statistics.median(times), times[min(len(times) - 1, int(len(times) * 0.9))]))
    stats.sort(key=lambda item: (-item.count, item.action))
    return stats[:limit]


def first_actions(connection: sqlite3.Connection, position: int = 1, days: float | None = None,
                  aliases: dict[str, str] | None = None) -> list[tuple[str, int]]:
    """(action, sessions) for the action people run at this position of a session (1 is the first), most common
    first."""
    counts: dict[str, int] = {}
    for row in _rows(connection, days, None, aliases):
        if row[2] == position:
            counts[row[3]] = counts.get(row[3], 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def error_rates(connection: sqlite3.Connection, days: float | None = None,
                aliases: dict[str, str] | None = None) -> list[tuple[str, int, int, str]]:
    """(action, runs, errors, most recent error) for each action with an error, the worst rate first."""
    aliases = usage.load_aliases() if aliases is None else aliases
    runs = {item.action: item for item in top_actions(connection, 100000, days, None, aliases)}
    latest: dict[str, str] = {}
    for action, error_type, message in connection.execute(
            "SELECT action, error_type, error_message FROM events WHERE ok = 0 AND ts >= ? ORDER BY ts",
            (_since(days),)):
        latest[usage.resolve(action, aliases)] = f"{error_type}: {message}"
    result = [(action, runs[action].count, runs[action].errors, latest.get(action, ""))
              for action in runs if runs[action].errors]
    result.sort(key=lambda item: (-item[2] / item[1], -item[2], item[0]))
    return result


def session_delays(connection: sqlite3.Connection, days: float | None = None) -> list[float]:
    """Seconds from the start of each session to its first action."""
    delays = []
    for start, first in connection.execute(
            "SELECT s.ts, MIN(e.ts) FROM events s JOIN events e ON e.session = s.session AND e.kind NOT IN (?, ?) "
            "WHERE s.kind = ? AND s.ts >= ? GROUP BY s.session", (usage.KIND_SESSION, usage.KIND_LOG,
                                                                  usage.KIND_SESSION, _since(days))):
        if first is not None:
            delays.append(first - start)
    return delays


def stored_actions(connection: sqlite3.Connection, aliases: dict[str, str] | None = None) -> set[str]:
    """Every action id in the data, resolved."""
    aliases = usage.load_aliases() if aliases is None else aliases
    return {usage.resolve(row[0], aliases) for row in connection.execute(
        "SELECT DISTINCT action FROM events WHERE kind NOT IN (?, ?)", (usage.KIND_SESSION, usage.KIND_LOG))}


# ----------------------------------------------------------------------------------------------------------------
# What the usage viewer shows (bmaya.maya_ui.usageviewer)

SLOW_MS = 3000.0              # an action whose median is at least this is slow
REPEAT_PER_SESSION = 5        # an action run this often in a session (median over the sessions it is in) is repeated
RETRY_MIN = 3                 # failures run again at once, at least this many, make a retried action
SEQUENCE_LENGTHS = (2, 3, 4)
SEQUENCE_MIN_COUNT = 6
SEQUENCE_MIN_SESSIONS = 3
SUBSUMED_SHARE = 0.8          # a sequence inside a longer one that happened this often is left out
GAP_CAP_S = 120.0             # a pause longer than this inside a sequence is not time spent on it


@dataclass
class Overview:
    sessions: int
    actions: int
    errors: int
    median_session_s: float


@dataclass
class DayCount:
    day: str   # YYYY-MM-DD, local time
    count: int
    errors: int


@dataclass
class ActionDetail:
    stats: ActionStats
    total_ms: float
    first_share: float                       # of the sessions, the share that began with this action
    before: list[tuple[str, float]]          # (action, share of this action's runs it came right before)
    after: list[tuple[str, float]]
    errors: list[tuple[str, str, int]]       # (exception type, message, count)
    kind: str = ""                           # how people mostly run it: click, menu or hotkey
    merged_from: int = 0                     # old ids the aliases fold into this one


@dataclass
class LaneEvent:
    offset_s: float
    action: str
    ok: bool
    duration_ms: float


@dataclass
class SessionLane:
    session: str
    start: float
    length_s: float
    events: list[LaneEvent]


@dataclass
class LogIssue:
    action: str    # log.<file>
    level: str
    message: str
    count: int     # at most usage.MAX_LOG_REPEATS a session, so a floor
    last_ts: float


@dataclass
class PainPoint:
    actions: tuple[str, ...]     # one action, or the actions of a sequence in order
    tags: tuple[str, ...]        # slow, repeated, retried, sequence
    count: int
    sessions: int
    minutes_per_week: float
    median_ms: float = 0.0
    per_session: float = 0.0
    retries: int = 0
    last_error: str = ""


def _sequences(rows: list[tuple]) -> dict[str, list[tuple]]:
    """The rows of each session, in the order they ran."""
    grouped: dict[str, list[tuple]] = {}
    for row in rows:
        grouped.setdefault(row[1], []).append(row)
    for session_rows in grouped.values():
        session_rows.sort(key=lambda row: (row[2], row[0]))
    return grouped


def overview(connection: sqlite3.Connection, days: float | None = None, editor: str | None = None,
             aliases: dict[str, str] | None = None) -> Overview:
    rows = _rows(connection, days, editor, aliases)
    spans: dict[str, list[float]] = {}
    for row in rows:
        spans.setdefault(row[1], []).append(row[0])
    starts = dict(connection.execute("SELECT session, ts FROM events WHERE kind = ?", (usage.KIND_SESSION,)))
    lengths = [max(times) - starts.get(session, min(times)) for session, times in spans.items()]
    return Overview(len(spans), len(rows), sum(1 for row in rows if not row[6]),
                    statistics.median(lengths) if lengths else 0.0)


def editor_shares(connection: sqlite3.Connection, days: float | None = None,
                  aliases: dict[str, str] | None = None) -> list[tuple[str, int]]:
    """(editor, actions), the busiest first. An editor is the first part of an action id."""
    counts: dict[str, int] = {}
    for row in _rows(connection, days, None, aliases):
        editor = row[3].split(".", 1)[0]
        counts[editor] = counts.get(editor, 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def daily_counts(connection: sqlite3.Connection, action: str | None = None, days: float | None = 30,
                 editor: str | None = None, aliases: dict[str, str] | None = None) -> list[DayCount]:
    """Runs and errors for every day of the range, a day with none included (so a graph has no gaps). Without a
    range, from the first run to today. One action, or everything of an editor, or everything."""
    rows = [row for row in _rows(connection, days, editor, aliases) if action is None or row[3] == action]
    counts: dict[str, list[int]] = {}
    for row in rows:
        entry = counts.setdefault(datetime.date.fromtimestamp(row[0]).isoformat(), [0, 0])
        entry[0] += 1
        entry[1] += 0 if row[6] else 1
    now = time.time()
    earliest = now - days * 86400.0 if days else (min(row[0] for row in rows) if rows else now)
    day = datetime.date.fromtimestamp(earliest)
    last = datetime.date.fromtimestamp(now)
    result = []
    while day <= last:
        entry = counts.get(day.isoformat(), [0, 0])
        result.append(DayCount(day.isoformat(), entry[0], entry[1]))
        day += datetime.timedelta(days=1)
    return result


def action_detail(connection: sqlite3.Connection, action: str, days: float | None = None,
                  aliases: dict[str, str] | None = None) -> ActionDetail | None:
    """Everything the viewer shows about one action, or None when it has no runs in range."""
    aliases = usage.load_aliases() if aliases is None else aliases
    rows = _rows(connection, days, None, aliases)
    mine = [row for row in rows if row[3] == action]
    if not mine:
        return None
    times = sorted(row[5] for row in mine)
    stats = ActionStats(action, len(mine), sum(1 for row in mine if not row[6]), statistics.median(times),
                        times[min(len(times) - 1, int(len(times) * 0.9))])
    sequences = _sequences(rows)
    before: dict[str, int] = {}
    after: dict[str, int] = {}
    for session_rows in sequences.values():
        for index, row in enumerate(session_rows):
            if row[3] != action:
                continue
            if index > 0:
                before[session_rows[index - 1][3]] = before.get(session_rows[index - 1][3], 0) + 1
            if index + 1 < len(session_rows):
                after[session_rows[index + 1][3]] = after.get(session_rows[index + 1][3], 0) + 1

    def shares(counts: dict[str, int]) -> list[tuple[str, float]]:
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return [(name, count / len(mine)) for name, count in ordered[:5]]

    first = sum(1 for session_rows in sequences.values() if session_rows[0][3] == action)
    failures: dict[tuple[str, str], int] = {}
    for stored, error_type, message in connection.execute(
            "SELECT action, error_type, error_message FROM events WHERE ok = 0 AND ts >= ?", (_since(days),)):
        if usage.resolve(stored, aliases) == action:
            failures[(error_type, message)] = failures.get((error_type, message), 0) + 1
    errors = [(kind, message, count) for (kind, message), count in
              sorted(failures.items(), key=lambda item: (-item[1], item[0]))]
    kinds = [row[4] for row in mine]
    merged = sum(1 for old in aliases if usage.resolve(old, aliases) == action and old != action)
    return ActionDetail(stats, sum(times), first / len(sequences), shares(before), shares(after), errors,
                        max(sorted(set(kinds)), key=kinds.count), merged)


def sessions(connection: sqlite3.Connection, days: float | None = None, limit: int = 12,
             aliases: dict[str, str] | None = None) -> list[SessionLane]:
    """The latest sessions, newest first, each with its actions at their time since the session began."""
    rows = _rows(connection, days, None, aliases)
    starts = dict(connection.execute("SELECT session, ts FROM events WHERE kind = ?", (usage.KIND_SESSION,)))
    lanes = []
    for session, session_rows in _sequences(rows).items():
        start = min(starts.get(session, session_rows[0][0]), session_rows[0][0])
        events = [LaneEvent(row[0] - start, row[3], bool(row[6]), row[5]) for row in session_rows]
        lanes.append(SessionLane(session, start, max(event.offset_s for event in events), events))
    lanes.sort(key=lambda lane: -lane.start)
    return lanes[:limit]


def log_issues(connection: sqlite3.Connection, days: float | None = None) -> list[LogIssue]:
    """Log warnings and errors people hit, the most frequent first."""
    grouped: dict[tuple[str, str, str], list[float]] = {}
    for ts, action, level, message in connection.execute(
            "SELECT ts, action, error_type, error_message FROM events WHERE kind = ? AND ts >= ? ORDER BY ts",
            (usage.KIND_LOG, _since(days))):
        grouped.setdefault((action, level, message), []).append(ts)
    issues = [LogIssue(action, level, message, len(times), times[-1]) for (action, level, message), times in
              grouped.items()]
    issues.sort(key=lambda item: (-item.count, item.action, item.message))
    return issues


def pain_points(connection: sqlite3.Connection, days: float | None = None,
                aliases: dict[str, str] | None = None) -> list[PainPoint]:
    """Where time goes: actions that are slow, repeated within a session or run again after a failure, and short
    sequences of actions that recur. Each has the minutes a week it takes, the worst first. The time of a single
    action is the time its handler ran (a prompt inside it counts); the time of a sequence also counts the pauses
    between its steps, each cut at GAP_CAP_S."""
    rows = _rows(connection, days, None, aliases)
    if not rows:
        return []
    span_days = (rows[-1][0] - rows[0][0]) / 86400.0
    weeks = max(1.0, min(days, span_days) if days else span_days) / 7.0
    sequences = _sequences(rows)
    result: list[PainPoint] = []

    per_action: dict[str, list[tuple]] = {}
    for row in rows:
        per_action.setdefault(row[3], []).append(row)
    retries: dict[str, list[float]] = {}
    retry_errors: dict[str, str] = {}
    for session_rows in sequences.values():
        for current, following in zip(session_rows, session_rows[1:]):
            if not current[6] and current[3] == following[3]:
                retries.setdefault(current[3], []).append(current[5])
    resolved_by = usage.load_aliases() if aliases is None else aliases
    for stored, error_type, message in connection.execute(
            "SELECT action, error_type, error_message FROM events WHERE ok = 0 AND ts >= ? ORDER BY ts",
            (_since(days),)):
        retry_errors[usage.resolve(stored, resolved_by)] = f"{error_type}: {message}"
    for action, action_rows in per_action.items():
        times = [row[5] for row in action_rows]
        median = statistics.median(times)
        in_session: dict[str, int] = {}
        for row in action_rows:
            in_session[row[1]] = in_session.get(row[1], 0) + 1
        per_session = statistics.median(in_session.values())
        tags = []
        if median >= SLOW_MS:
            tags.append("slow")
        if len(in_session) >= 2 and per_session >= REPEAT_PER_SESSION:
            tags.append("repeated")
        retried = retries.get(action, [])
        if len(retried) >= RETRY_MIN:
            tags.append("retried")
        if not tags:
            continue
        spent = sum(times) if ("slow" in tags or "repeated" in tags) else sum(retried)
        result.append(PainPoint((action,), tuple(tags), len(action_rows), len(in_session), spent / 60000.0 / weeks,
                                median, per_session, len(retried), retry_errors.get(action, "") if retried else ""))

    found: dict[tuple[str, ...], list] = {}   # sequence -> [count, sessions, seconds]
    for session_rows in sequences.values():
        names = [row[3] for row in session_rows]
        for length in SEQUENCE_LENGTHS:
            for start in range(len(names) - length + 1):
                window = tuple(names[start:start + length])
                if len(set(window)) < 2:
                    continue
                steps = session_rows[start:start + length]
                seconds = steps[0][5] / 1000.0 + sum(min(later[0] - earlier[0], GAP_CAP_S)
                                                      for earlier, later in zip(steps, steps[1:]))
                entry = found.setdefault(window, [0, set(), 0.0])
                entry[0] += 1
                entry[1].add(session_rows[0][1])
                entry[2] += seconds
    def inside(part: tuple[str, ...], whole: tuple[str, ...]) -> bool:
        return any(whole[index:index + len(part)] == part for index in range(len(whole) - len(part) + 1))

    # The most frequent first, the shorter first among equals. A loop (A B C A B C) also makes B C A and C A B: a
    # window made of actions a kept one already has is one of those. A window that holds a kept one replaces it when it
    # happens nearly as often (it is the whole habit) and is left out when it does not (a habit plus one more step).
    kept: list[tuple[str, ...]] = []
    for window in sorted(found, key=lambda item: (-found[item][0], len(item), item)):
        count, session_set, _ = found[window]
        if count < SEQUENCE_MIN_COUNT or len(session_set) < SEQUENCE_MIN_SESSIONS:
            continue
        if any(set(window) <= set(other) for other in kept):
            continue
        inner = [other for other in kept if inside(other, window)]
        if inner:
            if count < SUBSUMED_SHARE * max(found[other][0] for other in inner):
                continue
            kept = [other for other in kept if other not in inner]
        kept.append(window)
    for window in kept:
        count, session_set, seconds = found[window]
        result.append(PainPoint(window, ("sequence",), count, len(session_set), seconds / 60.0 / weeks))
    result.sort(key=lambda item: (-item.minutes_per_week, -item.count, item.actions))
    return result


# ----------------------------------------------------------------------------------------------------------------
# Ids in the code


def source_actions(root: str | pathlib.Path) -> set[str]:
    """The action ids written in the code below root: every string in a file that uses bmaya.core.usage (or a
    usage_id) shaped like an id, and the leading text of an f-string id up to its last dot, as a prefix
    (f"asset_editor.save.{key}" gives "asset_editor.save."). Broad on purpose: it only has to avoid calling a live
    id an orphan."""
    found: set[str] = set()
    for path in sorted(pathlib.Path(root).rglob("*.py")):
        try:
            text = path.read_text(encoding="utf-8")
            if "usage" not in text:
                continue
            tree = ast.parse(text, str(path))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and ID_PATTERN.match(node.value):
                found.add(node.value)
            elif isinstance(node, ast.JoinedStr) and node.values and isinstance(node.values[0], ast.Constant) \
                    and isinstance(node.values[0].value, str) and node.values[0].value.endswith("."):
                prefix = node.values[0].value
                if ID_PATTERN.match(prefix + "x"):
                    found.add(prefix)
    return found


def orphans(connection: sqlite3.Connection, known: set[str], aliases: dict[str, str] | None = None) -> list[str]:
    """Ids in the data with no code and no alias: a rename that needs a line in usage_aliases.json. Menu ids
    (tool.*) belong to the tool registry, not the code, and are left out. A known id ending in a dot is the prefix
    of an f-string id (asset_editor.save.{key}) and covers every id that starts with it."""
    prefixes = tuple(item for item in known if item.endswith("."))
    return sorted(action for action in stored_actions(connection, aliases)
                  if action not in known and not action.startswith(prefixes + (usage.TOOL_PREFIX,)))


def summary(days: float = 30, editor: str | None = None, path: str | None = None) -> str:
    connection = usage.connect(path)
    try:
        lines = [f"Usage, last {days:g} days" + (f", {editor}" if editor else "")]
        lines.append("\nMost used (count, errors, median ms, p90 ms)")
        for item in top_actions(connection, 25, days, editor):
            lines.append(f"  {item.count:6d} {item.errors:4d} {item.median_ms:9.1f} {item.p90_ms:9.1f}  {item.action}")
        lines.append("\nFirst action of a session")
        for action, count in first_actions(connection, 1, days)[:10]:
            lines.append(f"  {count:6d}  {action}")
        delays = session_delays(connection, days)
        if delays:
            lines.append(f"\nTime to the first action: median {statistics.median(delays):.0f} s over {len(delays)} sessions")
        failing = error_rates(connection, days)[:10]
        if failing:
            lines.append("\nErrors (runs, errors, latest)")
            for action, runs, errors, latest in failing:
                lines.append(f"  {runs:6d} {errors:4d}  {action}  {latest}")
        pains = pain_points(connection, days)[:8]
        if pains:
            lines.append("\nWhere time goes (minutes a week, runs, why)")
            for item in pains:
                lines.append(f"  {item.minutes_per_week:7.1f} {item.count:5d}  {' > '.join(item.actions)}  "
                             f"[{', '.join(item.tags)}]")
        issues = log_issues(connection, days)[:8]
        if issues:
            lines.append("\nLog warnings and errors (count, level, where)")
            for issue in issues:
                lines.append(f"  {issue.count:5d} {issue.level:8s} {issue.action}  {issue.message}")
        lost = orphans(connection, source_actions(pathlib.Path(__file__).resolve().parents[1]))
        if lost:
            lines.append("\nIn the data with no code (rename? add it to usage_aliases.json)")
            lines.extend(f"  {action}" for action in lost)
        return "\n".join(lines)
    finally:
        connection.close()


if __name__ == "__main__":
    arguments = sys.argv[1:]
    print(summary(float(arguments[0]) if arguments else 30, arguments[1] if len(arguments) > 1 else None))
