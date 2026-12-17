"""Edits of a rig template dict. Each function changes the dict it is given and says what it did; none touches a file or Qt. The editor
copies the template before an edit (that copy is the undo step) and rebuilds the graph after it.

A name is referenced all over a template (parent structures, drivers, targets, solver entries, a foot's `ikFkDriver`), so `rename_module`
rewrites every reference with the module, and a rename can never leave one dangling. A removal is the opposite: it removes the one thing
and leaves what named it as it was, for the graph to report, so a module can be swapped out.
"""

from __future__ import annotations

import re

from bmaya.core.rigtemplate import graph as rig_graph, schema

PARENT_KEYS = ("parentStructure", "matrixParentStructure")
ENTRY_LISTS = ("rigModules", "constraints", "poseSolvers", "remaps")   # every list whose entries have a name
SIDE_NAME_LETTER = re.compile(r"_[LRM]_")


class EditError(ValueError):
    """An edit that cannot be made; the message says why, in words for the status line."""


def migrate_legacy_keys(template: dict) -> int:
    """Renames the old `socket` key of a constraint's driver to `driver` (RigModules D90 amendment, 2026-12-02), in place and keeping the
    key order. Returns the number of drivers renamed. A row that has both keeps `driver`, and `socket` is dropped."""
    renamed = 0
    for entry in template.get("constraints", []) or []:
        rows = entry.get("drivers") if isinstance(entry, dict) else None
        for index, row in enumerate(rows or []):
            if isinstance(row, dict) and "socket" in row:
                fixed = {("driver" if key == "socket" else key): value for key, value in row.items() if not (key == "socket" and "driver" in row)}
                rows[index] = fixed
                renamed += 1
    return renamed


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


def new_name(template: dict, base: str, side_letter: str = "M", kind: str = "MOD") -> str:
    """`<base>_00_<side>_<kind>` with the first index no entry of the template uses."""
    used = {entry.get("name") for key in ENTRY_LISTS for entry in template.get(key, []) or [] if isinstance(entry, dict)}
    index = 0
    while f"{base}_{index:02d}_{side_letter}_{kind}" in used:
        index += 1
    return f"{base}_{index:02d}_{side_letter}_{kind}"


def add_module(template: dict, module_type: str) -> str:
    """Appends an empty module of `module_type` (a Center one; the sidebar sets side and arguments) and returns its name. A module type
    the editor does not know is an error: moduleType is fixed after adding, so it has to be right."""
    if module_type not in schema.module_types():
        raise EditError(f"{module_type!r} is not a module type RigModules builds.")
    base = module_type[0].lower() + module_type[1:]
    name = new_name(template, base)
    entry: dict = {"moduleType": module_type}
    version = schema.module_version(module_type)
    if version is not None and version > 1:   # a module still at version 1 leaves the key out
        entry["moduleVersion"] = version
    entry.update({"name": name, "side": "Center", "moduleArgs": {}})
    template.setdefault("rigModules", []).append(entry)
    return name


def entry_names(template: dict) -> set[str]:
    """The name of every module, constraint, solver and remap of the template."""
    return {entry["name"] for key in ENTRY_LISTS for entry in template.get(key, []) or [] if isinstance(entry, dict) and entry.get("name")}


def find_entry(template: dict, key: str, name: str) -> dict:
    """An entry of one of the template's lists (`constraints`, `poseSolvers`, `remaps`) by name."""
    for entry in template.get(key, []) or []:
        if isinstance(entry, dict) and entry.get("name") == name:
            return entry
    raise EditError(f"There is no entry {name!r} in {key}.")


def set_entry_field(template: dict, key: str, name: str, field: str, value: object) -> None:
    """A field of a constraint, solver or remap entry. None removes it."""
    entry = find_entry(template, key, name)
    if value is None:
        entry.pop(field, None)
    else:
        entry[field] = value


def rename_entry(template: dict, key: str, old: str, new: str) -> None:
    """Renames a constraint, solver or remap. Nothing in a template refers to one by name, so only the entry changes."""
    new = new.strip()
    if not new:
        raise EditError("A name cannot be empty.")
    entry = find_entry(template, key, old)
    if new == old:
        return
    if new == rig_graph.LAYOUT_ID or any(isinstance(other, dict) and other.get("name") == new for lists in ENTRY_LISTS for other in template.get(lists, []) or []):
        raise EditError(f"The name {new!r} is already used.")
    entry["name"] = new


def _refuse_owned_plug(template: dict, target: str) -> None:
    """A plug whose control has its module's own space (a TwoBoneIk's pole or settings control) takes no plug constraint: its drivers go
    on `targetControl`, on top of that space. The editor never offers such a plug, so this catches a caller that names one."""
    module, _dot, plug = target.partition(".")
    entry = next((e for e in template.get("rigModules", []) or [] if isinstance(e, dict) and e.get("name") == module), None)
    reason = rig_graph.owned_plugs(entry).get(plug) if entry else None
    if reason:
        raise EditError(f"{target} has its module's own space, so it takes no plug constraint ({reason}). Use its control: your drivers then apply on top of that space.")


_DEFAULT_CONSTRAINT_NAME = re.compile(r"^space_\d{2,}_[LRM]_CON$")


def _target_side_letter(template: dict, target: object, control: object) -> str:
    """The side letter (L, R or M) of what a constraint sits on: the side of the `module.childPlug` target's module, or the side of a
    `[side, usage]` control. M when the module is unknown or the side is not Left or Right."""
    side = ""
    if isinstance(control, (list, tuple)) and len(control) == 2:
        side = str(control[0])
    elif isinstance(target, str) and target:
        module = target.partition(".")[0]
        entry = next((e for e in template.get("rigModules", []) or [] if isinstance(e, dict) and e.get("name") == module), None)
        side = str(entry.get("side") or "") if entry else ""
    return rig_graph.SIDE_LETTERS.get(side, "M")


def _follow_side(template: dict, entry: dict) -> None:
    """Gives a constraint whose name is still the untouched default (`space_##_<side>_CON`) the side of its target. A name the user
    typed, or one that already has the right side, stays."""
    name = str(entry.get("name") or "")
    if not _DEFAULT_CONSTRAINT_NAME.match(name):
        return
    letter = _target_side_letter(template, entry.get("target"), entry.get("targetControl"))
    if name.split("_")[2] != letter:
        entry["name"] = new_name(template, "space", letter, "CON")


def add_constraint(template: dict, constraint_type: str, target: str = "") -> str:
    """Appends a constraint with no drivers and returns its name. It has no target unless `target` (a `module.childPlug`) is given, which
    puts it on that module at once and names it for that module's side (`space_00_L_CON` on a Left module; `_M_` with no target). The graph reports what it lacks until the sidebar fills it in. `Parent`, the default type, is left
    out of the entry."""
    types = schema.constraint_types()
    if constraint_type not in types:
        raise EditError(f"{constraint_type!r} is not a constraint type.")
    letter = _target_side_letter(template, target, None) if target else "M"
    entry: dict = {"name": new_name(template, "space", letter, "CON")}
    if constraint_type != types[0]:
        entry["type"] = constraint_type
    if target:
        _refuse_owned_plug(template, target)
        entry["target"] = target
    entry["drivers"] = []
    template.setdefault("constraints", []).append(entry)
    return entry["name"]


def set_constraint_target(template: dict, name: str, target: object) -> None:
    """The constraint's target: a `module.childPlug` string (`target`), or `[side, usage]` (`targetControl`). Either replaces the other.
    An empty value leaves the constraint as it is, because a constraint with no target has no module to sit on."""
    entry = find_entry(template, "constraints", name)
    if isinstance(target, str) and target.strip():
        _module, dot, plug = target.strip().partition(".")
        if not dot or not plug:
            raise EditError(f"Write the target as module.childPlug, not {target!r}.")
        _refuse_owned_plug(template, target.strip())
        entry.pop("targetControl", None)
        entry["target"] = target.strip()
    elif isinstance(target, (list, tuple)) and len(target) == 2 and str(target[1]).strip():
        entry.pop("target", None)
        entry["targetControl"] = [str(target[0]), str(target[1]).strip()]
    else:
        return
    _follow_side(template, entry)


def set_constraint_drivers(template: dict, name: str, drivers: list) -> None:
    """The constraint's drivers, from rows of `{"driver", "label", "weight"}` (a string is a driver with nothing else). A row with no
    driver is dropped, and so is an empty label or a weight of None, so the template keeps only what the user set."""
    entry = find_entry(template, "constraints", name)
    rows: list[dict] = []
    for item in drivers or []:
        row = {"driver": item} if isinstance(item, str) else dict(item or {})
        driver = str(row.get("driver") or "").strip()
        if not driver:
            continue
        cleaned: dict = {"driver": driver}
        if str(row.get("label") or "").strip():
            cleaned["label"] = str(row["label"]).strip()
        if row.get("weight") is not None:
            cleaned["weight"] = float(row["weight"])
        rows.append(cleaned)
    entry["drivers"] = rows


def add_solver(template: dict) -> str:
    """Appends a pose solver with no targets and no drivers and returns its name. Its poses live in a pose file, not in the template."""
    name = new_name(template, "pose", kind="CON")
    template.setdefault("poseSolvers", []).append({"name": name, "targets": [], "drivers": []})
    return name


def set_solver_targets(template: dict, name: str, targets: list) -> None:
    """The plugs that get one fixup each, as `module.childPlug`. A blank row is dropped and a plug listed twice is kept once."""
    entry = find_entry(template, "poseSolvers", name)
    kept: list[str] = []
    for target in targets or []:
        target = str(target or "").strip()
        if not target:
            continue
        if "." not in target or target.endswith("."):
            raise EditError(f"Write the target as module.childPlug, not {target!r}.")
        if target not in kept:
            kept.append(target)
    entry["targets"] = kept


def set_solver_drivers(template: dict, name: str, drivers: list) -> None:
    """The solver's drivers, from rows of `{"source", "weight", "space"}` (a string is a source alone). A row with no source is dropped,
    and an unset weight or empty space is left out."""
    entry = find_entry(template, "poseSolvers", name)
    rows: list[dict | str] = []
    for item in drivers or []:
        row = {"source": item} if isinstance(item, str) else dict(item or {})
        source = str(row.get("source") or "").strip()
        if not source:
            continue
        cleaned: dict = {"source": source}
        if row.get("weight") is not None:
            cleaned["weight"] = float(row["weight"])
        if str(row.get("space") or "").strip():
            cleaned["space"] = str(row["space"]).strip()
        rows.append(cleaned)
    entry["drivers"] = rows


def add_remap(template: dict) -> str:
    """Appends a remap with one channel and no source or destination, and returns its name."""
    name = new_name(template, "remap", kind="CON")
    template.setdefault("remaps", []).append({"name": name, "channels": [{"name": "channel0"}]})
    return name


def set_remap_channels(template: dict, name: str, channels: list) -> None:
    """Replaces a remap's channels. Each is a dict of the keys the user set (a key whose value is None is left out), and one the editor does
    not know is kept as it is. `outputs[i]` is the channel in position `i`, so an edit that reorders or removes channels moves what is
    connected to them: the channel names must be valid and unique, and there must be one channel at least."""
    entry = find_entry(template, "remaps", name)
    cleaned: list[dict] = []
    for channel in channels or []:
        if not isinstance(channel, dict):
            raise EditError("A channel is a set of keys.")
        item = {key: value for key, value in channel.items() if value is not None}
        pattern = schema.channel_name_pattern()
        if not str(item.get("name", "")).strip() or (pattern is not None and not pattern.match(str(item["name"]))):
            raise EditError(f"A channel name is letters, digits and _, starting with a letter, not {item.get('name', '')!r}.")
        if any(other["name"] == item["name"] for other in cleaned):
            raise EditError(f"Two channels are called {item['name']!r}.")
        cleaned.append(item)
    if not cleaned:
        raise EditError("A remap needs at least one channel.")
    entry["channels"] = cleaned


def connect(template: dict, target: str, plug: str, source: str, socket: str, matrix: bool = False) -> str:
    """Parents `target`'s child plug under `source`'s socket. A plug has one parent, so this replaces its entry. A plug with no control, or
    `matrix`, uses matrixParentStructure; the others parentStructure. Returns the structure written."""
    if target == source:
        raise EditError("A module cannot be its own parent.")
    entry = find_module(template, target)
    structure = "matrixParentStructure" if matrix or rig_graph.is_controlless(entry, plug) else "parentStructure"   # the schema says which plugs have no control
    for other in PARENT_KEYS:
        if other != structure:
            set_parent(template, target, other, plug, None)
    set_parent(template, target, structure, plug, f"{source}.{socket}")
    return structure


def disconnect(template: dict, target: str, plug: str) -> None:
    """Removes the plug's parent from both structures; the plug then attaches to layout_00_M_MOD.end."""
    for structure in PARENT_KEYS:
        set_parent(template, target, structure, plug, None)


def remove_entry(template: dict, name: str) -> None:
    """Removes a constraint, pose solver or remap. Nothing depends on one, so nothing else changes."""
    for key in ENTRY_LISTS[1:]:
        entries = template.get(key) or []
        for entry in entries:
            if isinstance(entry, dict) and entry.get("name") == name:
                entries.remove(entry)
                return
    raise EditError(f"There is nothing named {name!r} to remove.")


def remove_module(template: dict, name: str) -> None:
    """Removes the module's entry and nothing else. What named it (parent entries, constraint targets and drivers, pose solver targets,
    remaps, a foot's `ikFkDriver`) stays as written and now points at nothing: the graph marks each as a problem, so a swap-out
    can reconnect them. A mirrored module's other side is not an entry of its own, so it goes with the entry."""
    template["rigModules"].remove(find_module(template, name))


def references_to(template: dict, name: str) -> int:
    """How many strings of the template still name the module (`name`, or `name.socket`), outside its own entry: what a removal leaves
    dangling. The template is not changed."""
    entry = find_module(template, name)
    names = {name}
    if entry.get("mirror") and rig_graph.swap_side(name) != name:
        names.add(rig_graph.swap_side(name))
    return sum(_count_refs(value, names) for key, value in template.items() if key != "rigModules") \
        + sum(_count_refs(other, names) for other in template.get("rigModules", []) if other is not entry)


def _count_refs(node: object, names: set[str]) -> int:
    if isinstance(node, dict):
        return sum(_count_refs(value, names) for value in node.values())
    if isinstance(node, list):
        return sum(_count_refs(value, names) for value in node)
    return int(isinstance(node, str) and node.partition(".")[0] in names)


def rename_module(template: dict, old: str, new: str) -> int:
    """Gives a module a new name and rewrites every reference to it: `old`, `old.socket`, and the mirrored side's `old` swapped.
    Returns how many references changed besides the module's own name."""
    new = new.strip()
    if not new:
        raise EditError("A name cannot be empty.")
    if new == old:
        return 0
    if new == rig_graph.LAYOUT_ID or any(isinstance(entry, dict) and entry.get("name") == new for key in ("rigModules", "constraints", "poseSolvers", "remaps")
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
    if renamed != module and rig_graph.parse_name(module):
        rename_module(template, module, renamed)
        return renamed
    return module


def name_changes(before: dict, after: dict) -> dict[str, str]:
    """{old name: new name} for every entry whose name differs between two versions of a template that have the same entries in the
    same order. A list that gained or lost an entry is skipped: its entries no longer line up, and pairing them would hand a deleted
    node's place to its neighbour."""
    changes: dict[str, str] = {}
    for key in ("rigModules", "constraints", "poseSolvers", "remaps"):
        if len(before.get(key, []) or []) != len(after.get(key, []) or []):
            continue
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
