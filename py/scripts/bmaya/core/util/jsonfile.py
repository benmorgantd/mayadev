"""Reading and writing JSON files. Each file format picks its own layout; the write is atomic for all of them."""

from __future__ import annotations

import json
import os


def read(path: str) -> object:
    """The parsed JSON of a UTF-8 file, with or without a byte order mark (Notepad adds one). Raises OSError when it can't be read and ValueError when it isn't JSON."""
    with open(path, encoding="utf-8-sig") as handle:
        return json.load(handle)


def write(path: str, data: object, *, indent: int, sort_keys: bool = False, ensure_ascii: bool = True,
          final_newline: bool = True, newline: str | None = None, sync: bool = False) -> None:
    """Writes data as UTF-8 JSON through a temporary file beside path, so a failed write never leaves half a file, and a
    value that can't be written fails before anything is touched.

    newline is open's: None writes the platform's line ends, "\\n" the same bytes on every platform. sync flushes to
    disk before the file is replaced, so a crash can't leave it truncated."""
    text = json.dumps(data, indent=indent, sort_keys=sort_keys, ensure_ascii=ensure_ascii)
    if final_newline:
        text += "\n"
    temp = f"{path}.tmp"
    try:
        with open(temp, "w", encoding="utf-8", newline=newline) as handle:
            handle.write(text)
            if sync:
                handle.flush()
                os.fsync(handle.fileno())
        os.replace(temp, path)
    except BaseException:
        try:
            os.remove(temp)
        except OSError:
            pass
        raise
