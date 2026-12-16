"""Questions about the usage data (bmaya.core.usage): what is used most, what people do first, how long actions take,
what fails, and which ids in the data have no code any more. Plain Python.

Every query resolves aliases (usage_aliases.json) while reading, so a renamed action keeps one history.

    python -m bmaya.core.usage_report            # a summary of the last 30 days
    python -m bmaya.core.usage_report 7 asset_editor
"""

from __future__ import annotations

import ast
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
        "SELECT ts, session, seq, action, kind, duration_ms, ok FROM events WHERE kind != ? AND ts >= ? "
        "ORDER BY ts, id", (usage.KIND_SESSION, _since(days))).fetchall()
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
            "SELECT s.ts, MIN(e.ts) FROM events s JOIN events e ON e.session = s.session AND e.kind != ? "
            "WHERE s.kind = ? AND s.ts >= ? GROUP BY s.session", (usage.KIND_SESSION, usage.KIND_SESSION,
                                                                  _since(days))):
        if first is not None:
            delays.append(first - start)
    return delays


def stored_actions(connection: sqlite3.Connection, aliases: dict[str, str] | None = None) -> set[str]:
    """Every action id in the data, resolved."""
    aliases = usage.load_aliases() if aliases is None else aliases
    return {usage.resolve(row[0], aliases) for row in connection.execute(
        "SELECT DISTINCT action FROM events WHERE kind != ?", (usage.KIND_SESSION,))}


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
