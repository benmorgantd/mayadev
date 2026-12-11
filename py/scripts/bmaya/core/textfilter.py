"""The text filter behind the searchable combo box (bmaya.maya_ui.filtercombo). Plain Python, no Maya and no Qt.

A filter is words separated by spaces. An item matches when every word is found in it, in any order, ignoring case,
so "arm fk start" finds "armFk_00_L_MOD.start" and "L start" finds the same item and a few more."""

from __future__ import annotations

from collections.abc import Iterable, Sequence


def tokens(text: str) -> list[str]:
    """The words of a filter, lower case. Empty for a blank filter."""
    return text.lower().split()


def matches(item: str, text: str) -> bool:
    """Whether item has every word of text. A blank filter matches everything."""
    haystack = item.lower()
    return all(word in haystack for word in tokens(text))


def rank(item: str, text: str) -> int:
    """How well an item that matches fits, smaller is better: 0 for an item that starts with the filter, 1 for one that has
    it as a whole, 2 for the rest (every word found apart)."""
    haystack, whole = item.lower(), " ".join(tokens(text))
    if not whole or haystack.startswith(whole):
        return 0
    return 1 if whole in haystack else 2


def filter_items(items: Iterable[str], text: str) -> list[str]:
    """The items that match, best fit first and otherwise in their own order."""
    found = [item for item in items if matches(item, text)]
    return sorted(found, key=lambda item: rank(item, text))


def first_exact(items: Sequence[str], text: str) -> int:
    """The index of the item equal to text, ignoring case, or -1."""
    wanted = text.strip().lower()
    return next((index for index, item in enumerate(items) if item.lower() == wanted), -1)
