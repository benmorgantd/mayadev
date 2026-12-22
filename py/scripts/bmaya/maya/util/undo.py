"""One undo step over several Maya commands."""

from __future__ import annotations

import contextlib

import maya.cmds as cmds


@contextlib.contextmanager
def undo_chunk(name: str):
    """One undo step for everything inside, so a tool over several nodes is undone at once. The step is closed when the
    body raises, and holds what ran before. An edit that spans calls, such as a drag, opens and closes its own chunk."""
    cmds.undoInfo(openChunk=True, chunkName=name)
    try:
        yield
    finally:
        cmds.undoInfo(closeChunk=True)
