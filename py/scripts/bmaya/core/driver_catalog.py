"""The drivers a rig control may be given, as the Add Driver picker lists them: one entry per candidate with its rig, module, type,
side, colour and kind, and the search, grouping, mirroring and suggestion rules that work on them (RigModules
design/control-constraints-mayadev-proposal.md, second pass).

Plain Python, no Maya and no Qt. The session builds the inputs from rigmodules.query and the view draws the groups, so
everything that decides what the picker shows is tested without either.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable

SIDES = ("Right", "Center", "Left")   # the order the animator sees a character: its right is on the viewer's left
KIND_CONTROL = "control"
KIND_SOCKET = "socket"
NOISE_PREFIXES = ("index_", "bind_")   # every module carries these entries and they are rarely a driver
SUGGESTED_USAGES = ("root", "world", "cog", "chest", "head")
MODULE_SUFFIX = "_MOD"
MIN_SUBSTRING = 3


def leaf_name(name: str) -> str:
    """A node name without its path and namespace."""
    return name.rsplit("|", 1)[-1].rsplit(":", 1)[-1]


def strip_type_suffix(name: str) -> str:
    """A control's name without its type suffix: "spine_00_M_CTRL" is "spine_00_M". A name with no upper-case suffix is unchanged."""
    head, _, tail = name.rpartition("_")
    return head if head and tail.isupper() else name


def module_label(module: str) -> str:
    """A module node's name for a row: no namespace, no "_MOD" suffix."""
    name = leaf_name(module)
    return name[:-len(MODULE_SUFFIX)] if name.endswith(MODULE_SUFFIX) else name


def split_id(driver_id: str) -> tuple[str, str]:
    """A driver id "module.name" (or "ns:module.name") as (module with its namespace, name)."""
    module, _, name = driver_id.rpartition(".")
    return module, name


@dataclasses.dataclass(frozen=True)
class DriverEntry:
    """One candidate driver. id is what add_driver takes. A control entry has the control's node, a socket entry has none."""

    id: str
    rig: str                 # the label of the rig it is in
    module: str              # the module's name without namespace
    module_type: str         # the template moduleType, "" when it could not be read
    side: str                # "Right", "Center" or "Left"
    name: str                # the part of the id after the dot
    usage: str = ""          # a control's markup usage
    kind: str = KIND_CONTROL
    node: str = ""           # a control entry's control node
    color: tuple[float, float, float] | None = None   # the control's colour, 0 to 1. None for a socket and for a control with none
    driven: bool = False     # already a driver of the target

    @property
    def search_text(self) -> str:
        return " ".join((self.rig, self.module, self.module_type, self.side, self.usage, self.name, self.kind)).lower()

    @property
    def is_noise(self) -> bool:
        return self.name.startswith(NOISE_PREFIXES)


@dataclasses.dataclass(frozen=True)
class Query:
    """What the picker's search row says. An empty tuple of types means every type."""

    text: str = ""
    sides: frozenset[str] = frozenset(SIDES)
    module_types: frozenset[str] = frozenset()
    show_sockets: bool = True
    hide_noise: bool = True

    @property
    def tokens(self) -> tuple[str, ...]:
        return tuple(self.text.lower().split())

    @property
    def is_searching(self) -> bool:
        return bool(self.tokens) or bool(self.module_types)


def matches(entry: DriverEntry, query: Query) -> bool:
    """Whether the entry shows. Every word of the text must be in the entry's rig, module, type, side, usage or name, so
    "arm L wrist" and "ribbon spine" both work, and a module's name alone shows all of its entries."""
    if entry.side not in query.sides:
        return False
    if query.module_types and entry.module_type not in query.module_types:
        return False
    if entry.kind == KIND_SOCKET and not query.show_sockets:
        return False
    if query.hide_noise and entry.is_noise:
        return False
    text = entry.search_text
    words = text.replace("_", " ").replace(":", " ").replace(".", " ").split()
    return all(_token_matches(token, text, words) for token in query.tokens)


def _token_matches(token: str, text: str, words: list[str]) -> bool:
    """A word of three letters or more is found anywhere in the text. A shorter one ("L", "R", "00") must start a word, or "L"
    would match every entry that has an "l" in it."""
    if len(token) >= MIN_SUBSTRING:
        return token in text
    return any(word.startswith(token) for word in words)


@dataclasses.dataclass(frozen=True)
class ModuleGroup:
    module: str
    module_type: str
    entries: tuple[DriverEntry, ...]   # controls first, then sockets, each in the order given


@dataclasses.dataclass(frozen=True)
class RigGroup:
    rig: str
    sides: dict[str, tuple[ModuleGroup, ...]]   # every side of SIDES is a key, an empty tuple for none
    total: int                                  # every entry of the rig, whatever the query
    shown: int                                  # the entries that matched


def group_entries(entries: Iterable[DriverEntry], query: Query | None = None) -> list[RigGroup]:
    """The entries that match query, grouped by rig, then side, then module. Rigs and modules keep the order they first appear
    in. A rig with no match is still listed, with shown 0, so the view can say so."""
    query = query or Query()
    totals: dict[str, int] = {}
    kept: dict[str, dict[str, dict[str, list[DriverEntry]]]] = {}
    for entry in entries:
        totals[entry.rig] = totals.get(entry.rig, 0) + 1
        sides = kept.setdefault(entry.rig, {side: {} for side in SIDES})
        if matches(entry, query):
            sides.setdefault(entry.side, {}).setdefault(entry.module, []).append(entry)
    groups = []
    for rig, sides in kept.items():
        by_side = {}
        shown = 0
        for side in SIDES:
            modules = []
            for module, members in sides.get(side, {}).items():
                ordered = sorted(members, key=lambda member: member.kind != KIND_CONTROL)   # a stable sort: controls first
                modules.append(ModuleGroup(module, ordered[0].module_type, tuple(ordered)))
                shown += len(ordered)
            by_side[side] = tuple(modules)
        groups.append(RigGroup(rig, by_side, totals[rig], shown))
    return groups


def _control_key(module: str, control_node: str) -> tuple[str, str]:
    return leaf_name(module), strip_type_suffix(leaf_name(control_node))


def build_entries(
    rig: str,
    candidate_ids: Iterable[str],
    controls: Iterable,
    colors: dict[str, tuple[float, float, float]] | None = None,
    driven_ids: Iterable[str] = (),
) -> list[DriverEntry]:
    """An entry per candidate id. controls are the rig's RigControls (rigmodules.query), read for node, module, module_type, side
    and usage: an id whose module and name match a control is a control entry, any other is a socket. A socket has the
    side and type of its module's controls, or Center and "" when the module has none. colors maps a control node to its
    colour. Candidate ids are never parsed for a side or a type."""
    colors = colors or {}
    by_key = {}
    module_info: dict[str, tuple[str, str]] = {}
    for control in controls:
        by_key[_control_key(control.module, control.node)] = control
        module_info.setdefault(leaf_name(control.module), (control.module_type, control.side))
    driven = set(driven_ids)
    entries = []
    for driver_id in candidate_ids:
        module, name = split_id(driver_id)
        module_leaf = leaf_name(module)
        control = by_key.get((module_leaf, name))
        if control is not None:
            entries.append(DriverEntry(driver_id, rig, module_leaf, control.module_type, control.side, name, control.usage,
                                       KIND_CONTROL, control.node, colors.get(control.node), driver_id in driven))
        else:
            module_type, side = module_info.get(module_leaf, ("", "Center"))
            entries.append(DriverEntry(driver_id, rig, module_leaf, module_type, side, name, "", KIND_SOCKET, "", None,
                                       driver_id in driven))
    return entries


def mirror_driver_id(driver_id: str, controls: Iterable) -> str | None:
    """The id of the driver on the other side, or None when it has none (a Center control is its own mirror). A control
    driver mirrors to its control's mirror. A socket mirrors to the same socket of the module the module's controls
    mirror into. Read from the controls' own mirror links, never from names."""
    controls = list(controls)
    by_node = {leaf_name(control.node): control for control in controls}
    by_key = {_control_key(control.module, control.node): control for control in controls}
    module, name = split_id(driver_id)
    prefix = module[:len(module) - len(leaf_name(module))]
    module_leaf = leaf_name(module)
    control = by_key.get((module_leaf, name))
    if control is not None:
        other = by_node.get(leaf_name(control.mirror)) if control.mirror else None
        if other is None or other.node == control.node:
            return None
        return f"{prefix}{leaf_name(other.module)}.{strip_type_suffix(leaf_name(other.node))}"
    for control in controls:
        if leaf_name(control.module) == module_leaf and control.mirror:
            other = by_node.get(leaf_name(control.mirror))
            if other is not None and leaf_name(other.module) != module_leaf:
                return f"{prefix}{leaf_name(other.module)}.{name}"
    return None


def suggest(entries: Iterable[DriverEntry], mirrored_ids: Iterable[str] = (), recents: Iterable[str] = (), limit: int = 8) -> list[DriverEntry]:
    """The entries to offer first: the drivers the mirror control already has (mirrored), then the ones recently used, then the
    root, COG, chest and head controls by usage. An already-driven entry is left out, so is a repeat."""
    by_id = {entry.id: entry for entry in entries if not entry.driven}
    ordered = [*mirrored_ids, *recents]
    ordered += [entry.id for usage in SUGGESTED_USAGES for entry in by_id.values()
                if entry.kind == KIND_CONTROL and entry.usage.lower() == usage]
    picked: list[DriverEntry] = []
    for driver_id in ordered:
        entry = by_id.get(driver_id)
        if entry is not None and entry not in picked:
            picked.append(entry)
    return picked[:limit]


def ids_for_nodes(entries: Iterable[DriverEntry], nodes: Iterable[str]) -> list[str]:
    """The ids of the control entries whose control is one of nodes (the viewport selection), in the order of nodes. A node that
    is not a candidate is left out."""
    by_node = {leaf_name(entry.node): entry for entry in entries if entry.node and not entry.driven}
    picked = []
    for node in nodes:
        entry = by_node.get(leaf_name(node))
        if entry is not None and entry.id not in picked:
            picked.append(entry.id)
    return picked
