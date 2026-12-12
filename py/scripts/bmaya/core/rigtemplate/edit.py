"""Edits of a rig template dict. Each function changes the dict it is given and says what it did; none touches a file or Qt. The editor
copies the template before an edit (that copy is the undo step) and rebuilds the graph after it.

A name is referenced all over a template (parent structures, drivers, targets, solver entries, a foot's `ikFkDriver`), so `rename_module`
rewrites every reference with the module, and a rename can never leave one dangling.
"""

from __future__ import annotations

import re

from bmaya.core.rigtemplate import graph as rig_graph

PARENT_KEYS = ("parentStructure", "matrixParentStructure")
SIDE_NAME_LETTER = re.compile(r"_[LRM]_")


class EditError(ValueError):
    """An edit that cannot be made; the message says why, in words for the status line."""


def find_module(template: dict, name: str) -> dict:
    for entry in template.get("rigModules", []):
        if isinstance(entry, dict) and entry.get("name") == name:
            return entry
    raise EditError(f"There is no module {name!r}.")


def set_rig_field(template: dict, key: str, value: str) -> None:
    """rigName, rigTemplateName or rigAuthor. An empty value removes the key."""
    if value:
        template[key] = value
    else:
        template.pop(key, None)


def set_field(template: dict, module: str, key: str, value: object) -> None:
    """A field of the module entry itself (`shapeType`, `mirror`, `moduleVersion`). None removes it."""
    entry = find_module(template, module)
    if value is None:
        entry.pop(key, None)
    else:
        entry[key] = value


def set_arg(template: dict, module: str, key: str, value: object) -> None:
    """One `moduleArgs` key. None removes it; moduleArgs itself stays, even when empty."""
    entry = find_module(template, module)
    args = entry.setdefault("moduleArgs", {})
    if value is None:
        args.pop(key, None)
    else:
        args[key] = value


def set_parent(template: dict, module: str, structure: str, plug: str, ref: str | None) -> None:
    """One entry of parentStructure or matrixParentStructure. None removes it (and the structure when it is left empty)."""
    if structure not in PARENT_KEYS:
        raise EditError(f"{structure!r} is not a parent structure.")
    entry = find_module(template, module)
    parents = entry.setdefault(structure, {})
    if ref:
        parents[plug] = ref
    else:
        parents.pop(plug, None)
    if not parents:
        entry.pop(structure)


def rename_module(template: dict, old: str, new: str) -> int:
    """Gives a module a new name and rewrites every reference to it: `old`, `old.socket`, and the mirrored side's `old` swapped.
    Returns how many references changed besides the module's own name."""
    new = new.strip()
    if not new:
        raise EditError("A name cannot be empty.")
    if new == old:
        return 0
    if new == rig_graph.LAYOUT_ID or any(isinstance(entry, dict) and entry.get("name") == new for key in ("rigModules", "constraints", "poseSolvers", "collisions", "remaps")
                                         for entry in template.get(key, []) or []):
        raise EditError(f"The name {new!r} is already used.")
    entry = find_module(template, old)
    renames = {old: new}
    if entry.get("mirror") and rig_graph.swap_side(old) != old and rig_graph.swap_side(new) != new:
        renames[rig_graph.swap_side(old)] = rig_graph.swap_side(new)
    count = _rewrite(template, renames)
    return count - 1


def set_side(template: dict, module: str, side: str) -> str:
    """Sets the side and the side letter of the name with it, so the two agree. Returns the module's name after the change."""
    if side not in rig_graph.SIDE_LETTERS:
        raise EditError(f"{side!r} is not a side.")
    entry = find_module(template, module)
    letter = rig_graph.SIDE_LETTERS[side]
    renamed = SIDE_NAME_LETTER.sub(f"_{letter}_", module, count=1)
    entry["side"] = side
    if renamed != module and rig_graph.NAME_PATTERN.match(module):
        rename_module(template, module, renamed)
        return renamed
    return module


def name_changes(before: dict, after: dict) -> dict[str, str]:
    """{old name: new name} for every entry whose name differs between two versions of a template that have the same entries in the
    same order (an edit that does not add or remove any)."""
    changes: dict[str, str] = {}
    for key in ("rigModules", "constraints", "poseSolvers", "collisions", "remaps"):
        for old, new in zip(before.get(key, []) or [], after.get(key, []) or []):
            if isinstance(old, dict) and isinstance(new, dict) and old.get("name") != new.get("name") and old.get("name") and new.get("name"):
                changes[old["name"]] = new["name"]
    return changes


def _rewrite(node: object, renames: dict[str, str]) -> int:
    """Replaces, in every string below `node`, a whole string or a `name.socket` start that is a key of `renames`. Returns the count."""
    count = 0
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str):
                changed = _renamed(value, renames)
                if changed != value:
                    node[key] = changed
                    count += 1
            else:
                count += _rewrite(value, renames)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            if isinstance(value, str):
                changed = _renamed(value, renames)
                if changed != value:
                    node[index] = changed
                    count += 1
            else:
                count += _rewrite(value, renames)
    return count


def _renamed(text: str, renames: dict[str, str]) -> str:
    name, dot, socket = text.partition(".")
    return renames[name] + dot + socket if name in renames else text
