"""The editor's one way to write a template: two-space indent, one key per line, and a list that holds only values (a joint list, an
offset) on one line when it fits. Templates written by hand differ in indent and spacing, so the first save of a file reformats it
once; after that a save changes only what was edited.
"""

from __future__ import annotations

import json

INDENT = "  "
INLINE_WIDTH = 110


def dumps(value: object) -> str:
    return _dump(value, 0) + "\n"


def _flat(value: object) -> bool:
    """True when `value` holds no dict at any depth."""
    if isinstance(value, dict):
        return False
    return not isinstance(value, list) or all(_flat(item) for item in value)


def _dump(value: object, depth: int) -> str:
    pad = INDENT * depth
    if isinstance(value, dict):
        if not value:
            return "{}"
        inner = INDENT * (depth + 1)
        body = ",\n".join(f"{inner}{json.dumps(key, ensure_ascii=False)}: {_dump(item, depth + 1)}" for key, item in value.items())
        return "{\n" + body + "\n" + pad + "}"
    if isinstance(value, list):
        if not value:
            return "[]"
        if _flat(value):
            line = json.dumps(value, ensure_ascii=False)
            if len(line) + len(pad) <= INLINE_WIDTH:
                return line
        inner = INDENT * (depth + 1)
        return "[\n" + ",\n".join(inner + _dump(item, depth + 1) for item in value) + "\n" + pad + "]"
    return json.dumps(value, ensure_ascii=False)
