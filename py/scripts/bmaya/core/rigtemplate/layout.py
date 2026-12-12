"""Where the nodes of a template graph sit, and the editor's own view state (collapse modes, named groups). The template does
not hold any of this, so it lives in a sidecar file beside it (`template.layout.json`): RigModules checks the template's
keys and does not know about it. No Qt, no Maya."""

from __future__ import annotations

import dataclasses
import json
import os
from typing import Callable

from bmaya.core.rigtemplate import graph as rig_graph

MINIMAL, PARTIAL, FULL = "minimal", "partial", "full"
MODES = (MINIMAL, PARTIAL, FULL)
FORMAT_VERSION = 1
COLUMN_GAP = 70.0   # between the widest node of a column and the next column
ROW_GAP = 28.0


@dataclasses.dataclass
class Group:
    name: str
    members: list[str]
    collapsed: bool = False


@dataclasses.dataclass
class LayoutState:
    positions: dict[str, tuple[float, float]] = dataclasses.field(default_factory=dict)
    modes: dict[str, str] = dataclasses.field(default_factory=dict)
    default_mode: str = PARTIAL
    groups: list[Group] = dataclasses.field(default_factory=list)
    sizes: dict[str, tuple[float, float]] = dataclasses.field(default_factory=dict)   # a node the user made larger than its text
    # A node's numbered ports (index_0.., bind_0..) fold under one row. "<node>/<prefix>" -> True open, False folded; left out, the row is
    # open when the template connects one of them and folded otherwise.
    port_groups: dict[str, bool] = dataclasses.field(default_factory=dict)

    def copy(self) -> "LayoutState":
        return LayoutState(dict(self.positions), dict(self.modes), self.default_mode,
                           [Group(group.name, list(group.members), group.collapsed) for group in self.groups], dict(self.sizes), dict(self.port_groups))

    def rename(self, renames: dict[str, str]) -> None:
        """Follows a template rename: the position, mode, size and group membership of a node move to its new name."""
        for table in (self.positions, self.modes, self.sizes):
            for old, new in renames.items():
                if old in table:
                    table[new] = table.pop(old)
        for group in self.groups:
            group.members = [renames.get(member, member) for member in group.members]
        for key in list(self.port_groups):
            node, slash, prefix = key.partition("/")
            if node in renames:
                self.port_groups[f"{renames[node]}{slash}{prefix}"] = self.port_groups.pop(key)

    def mode_of(self, node_id: str) -> str:
        return self.modes.get(node_id, self.default_mode)

    def group_of(self, node_id: str) -> Group | None:
        return next((group for group in self.groups if node_id in group.members), None)

    def to_json(self) -> dict:
        return {"formatVersion": FORMAT_VERSION, "defaultMode": self.default_mode,
                "positions": {key: [round(x, 1), round(y, 1)] for key, (x, y) in sorted(self.positions.items())},
                "modes": dict(sorted(self.modes.items())),
                "sizes": {key: [round(w, 1), round(h, 1)] for key, (w, h) in sorted(self.sizes.items())},
                "groups": [{"name": g.name, "members": g.members, "collapsed": g.collapsed} for g in self.groups],
                "portGroups": dict(sorted(self.port_groups.items()))}

    @classmethod
    def from_json(cls, data: dict) -> "LayoutState":
        mode = data.get("defaultMode", PARTIAL)
        return cls(positions={str(k): (float(v[0]), float(v[1])) for k, v in (data.get("positions") or {}).items()},
                   modes={str(k): v for k, v in (data.get("modes") or {}).items() if v in MODES},
                   default_mode=mode if mode in MODES else PARTIAL,
                   groups=[Group(str(g["name"]), [str(m) for m in g.get("members", [])], bool(g.get("collapsed", False)))
                           for g in data.get("groups") or [] if isinstance(g, dict) and "name" in g],
                   sizes={str(k): (float(v[0]), float(v[1])) for k, v in (data.get("sizes") or {}).items()},
                   port_groups={str(k): bool(v) for k, v in (data.get("portGroups") or {}).items()})


def sidecar_path(template_path: str) -> str:
    """`rigs/default/template.json` -> `rigs/default/template.layout.json`."""
    return os.path.splitext(template_path)[0] + ".layout.json"


def load_state(template_path: str) -> LayoutState | None:
    """The saved state, or None when there is no sidecar or it cannot be read (the editor then lays the graph out itself)."""
    try:
        with open(sidecar_path(template_path), encoding="utf-8") as stream:
            return LayoutState.from_json(json.load(stream))
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def save_state(template_path: str, state: LayoutState) -> str:
    path = sidecar_path(template_path)
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(state.to_json(), stream, indent=2)
        stream.write("\n")
    return path


def depths(graph: rig_graph.Graph) -> dict[str, int]:
    """Each placed node's column: 0 for a node with no explicit DAG parent module, else one past its deepest parent. Matrix
    parents do not count, because a neck's end follows the head that hangs from it. A loop is cut where it closes."""
    parents: dict[str, list[str]] = {}
    for edge in graph.edges:
        if edge.kind == rig_graph.DAG and not edge.implicit and edge.source != rig_graph.LAYOUT_ID:
            parents.setdefault(edge.target, []).append(edge.source)
    memo: dict[str, int] = {}

    def depth(node_id: str, stack: tuple[str, ...]) -> int:
        if node_id in memo:
            return memo[node_id]
        if node_id in stack:
            return 0
        result = 0
        for parent in parents.get(node_id, []):
            result = max(result, depth(parent, stack + (node_id,)) + 1)
        memo[node_id] = result
        return result

    return {node.id: depth(node.id, ()) for node in graph.placed_nodes() if node.kind == rig_graph.MODULE}


def auto_layout(graph: rig_graph.Graph, size_of: Callable[[str], tuple[float, float]], column_gap: float = COLUMN_GAP,
                gap: float = ROW_GAP) -> dict[str, tuple[float, float]]:
    """Top-left positions: columns by DAG depth left to right (each as far from the last as its widest node needs), each column
    ordered by where its parents sit, the layout node at the bottom of the first column. `size_of(node id)` is the node's width
    and its height with its pills."""
    column_of = depths(graph)
    last = max(column_of.values(), default=0)
    for node in graph.placed_nodes():
        if node.kind in (rig_graph.COLLISION, rig_graph.REMAP):
            column_of[node.id] = last + 1
    columns: dict[int, list[str]] = {}
    for node_id, column in column_of.items():
        columns.setdefault(column, []).append(node_id)
    sources: dict[str, list[str]] = {}
    for edge in graph.edges:
        if edge.kind in (rig_graph.DAG, rig_graph.MATRIX) and edge.source in column_of and edge.target in column_of \
                and column_of[edge.source] < column_of[edge.target]:
            sources.setdefault(edge.target, []).append(edge.source)
    positions: dict[str, tuple[float, float]] = {}
    center: dict[str, float] = {}
    bottoms: dict[int, float] = {}
    left = 0.0
    for column in sorted(columns):
        widest = max([size_of(node_id)[0] for node_id in columns[column]] + ([size_of(rig_graph.LAYOUT_ID)[0]] if column == 0 else []))
        wanted: dict[str, float | None] = {}
        for node_id in columns[column]:
            parents = [center[source] for source in sources.get(node_id, []) if source in center]
            wanted[node_id] = sum(parents) / len(parents) if parents else None
        ordered = sorted(columns[column], key=lambda node_id: (wanted[node_id] is None, wanted[node_id] or 0.0, graph.nodes[node_id].index))
        bottom = None
        for node_id in ordered:
            height = size_of(node_id)[1]
            top = 0.0 if bottom is None else bottom + gap
            if wanted[node_id] is not None:
                top = max(top, wanted[node_id] - height / 2)
            positions[node_id] = (left, top)
            center[node_id] = top + height / 2
            bottom = top + height
        bottoms[column] = bottom or 0.0
        left += widest + column_gap
    positions[rig_graph.LAYOUT_ID] = (0.0, bottoms.get(0, 0.0) + gap * 2)
    return positions
