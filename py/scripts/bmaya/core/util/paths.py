"""File paths as strings."""

from __future__ import annotations


def forward_slashes(path: str) -> str:
    """path with every backslash a forward slash, the form a Maya command and a path kept in a file take."""
    return path.replace("\\", "/")
