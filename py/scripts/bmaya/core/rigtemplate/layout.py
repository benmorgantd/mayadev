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
FORMAT_VERSION = 2   # 2 added `comments`; the migration table below takes an older file forward one version at a time
COLUMN_GAP = 70.0   # between the widest node of a column and the next column
ROW_GAP = 28.0
COMMENT_PREFIX = "#"   # a comment's id starts with it, which no template entry name does, so a group's member list can hold both
COMMENT_COLORS = ("yellow", "blue", "green", "red", "grey")
DEFAULT_COMMENT_SIZE = (220.0, 90.0)


@dataclasses.dataclass
class Group:
    """`members` are node ids and comment ids."""
    name: str
    members: list[str]
    collapsed: bool = False


@dataclasses.dataclass
class Comment:
    """A free note on the graph. A framed one is a coloured rectangle behind the nodes it sits over (it does not hold them: only a group
    does); an unframed one is a sticky note. It is the editor's own, so it lives in the sidecar and RigModules never sees it."""
    id: str
    text: str = ""
    pos: tuple[float, float] = (0.0, 0.0)
    size: tuple[float, float] = DEFAULT_COMMENT_SIZE
    color: str = "yellow"
    framed: bool = False


def is_comment_id(member: str) -> bool:
    return member.startswith(COMMENT_PREFIX)


def new_comment_id(taken) -> str:
    number = 1
    while f"{COMMENT_PREFIX}{number}" in taken:
        number += 1
    return f"{COMMENT_PREFIX}{number}"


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
    comments: list[Comment] = dataclasses.field(default_factory=list)

    def copy(self) -> "LayoutState":
        return LayoutState(dict(self.positions), dict(self.modes), self.default_mode,
                           [Group(group.name, list(group.members), group.collapsed) for group in self.groups], dict(self.sizes), dict(self.port_groups),
                           [dataclasses.replace(comment) for comment in self.comments])

    def comment(self, comment_id: str) -> Comment | None:
        return next((comment for comment in self.comments if comment.id == comment_id), None)

    def remove_comments(self, ids: set[str]) -> None:
        """A comment delete: the notes go and so does their group membership; a group left with fewer than two members goes."""
        self.comments = [comment for comment in self.comments if comment.id not in ids]
        for group in self.groups:
            group.members = [member for member in group.members if member not in ids]
        self.groups = [group for group in self.groups if len(group.members) > 1]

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

    def forget(self, names: set[str]) -> None:
        """Drops what the state keeps about nodes that no longer exist (a delete): their position, mode, size, folded ports and group
        membership. Every other node keeps what it had; a group left with fewer than two members goes."""
        for table in (self.positions, self.modes, self.sizes):
            for name in names & set(table):
                del table[name]
        for key in list(self.port_groups):
            if key.partition("/")[0] in names:
                del self.port_groups[key]
        for group in self.groups:
            group.members = [member for member in group.members if member not in names]
        self.groups = [group for group in self.groups if len(group.members) > 1]

    def mode_of(self, node_id: str) -> str:
        return self.modes.get(node_id, self.default_mode)

    def group_of(self, node_id: str) -> Group | None:
        return next((group for group in self.groups if node_id in group.members), None)

    def to_json(self) -> dict:
        """Every list is in a fixed order (keys, groups by name, comments by id), so two saves of one layout are the same text."""
        return {"formatVersion": FORMAT_VERSION, "defaultMode": self.default_mode,
                "positions": {key: [round(x, 1), round(y, 1)] for key, (x, y) in sorted(self.positions.items())},
                "modes": dict(sorted(self.modes.items())),
                "sizes": {key: [round(w, 1), round(h, 1)] for key, (w, h) in sorted(self.sizes.items())},
                "groups": [{"name": g.name, "members": g.members, "collapsed": g.collapsed} for g in sorted(self.groups, key=lambda g: g.name)],
                "portGroups": dict(sorted(self.port_groups.items())),
                "comments": [{"id": c.id, "text": c.text, "pos": [round(c.pos[0], 1), round(c.pos[1], 1)],
                              "size": [round(c.size[0], 1), round(c.size[1], 1)], "color": c.color, "framed": c.framed}
                             for c in sorted(self.comments, key=lambda c: c.id)]}

    @classmethod
    def from_json(cls, data: dict) -> "LayoutState":
        """Reads a current-format dict. `migrate` first takes an older file there."""
        mode = data.get("defaultMode", PARTIAL)
        comments = []
        for entry in data.get("comments") or []:
            if isinstance(entry, dict) and isinstance(entry.get("id"), str) and is_comment_id(entry["id"]):
                pos, size = entry.get("pos") or (0.0, 0.0), entry.get("size") or DEFAULT_COMMENT_SIZE
                color = entry.get("color")
                comments.append(Comment(entry["id"], str(entry.get("text", "")), (float(pos[0]), float(pos[1])), (float(size[0]), float(size[1])),
                                        color if color in COMMENT_COLORS else "yellow", bool(entry.get("framed", False))))
        return cls(positions={str(k): (float(v[0]), float(v[1])) for k, v in (data.get("positions") or {}).items()},
                   modes={str(k): v for k, v in (data.get("modes") or {}).items() if v in MODES},
                   default_mode=mode if mode in MODES else PARTIAL,
                   groups=[Group(str(g["name"]), [str(m) for m in g.get("members", [])], bool(g.get("collapsed", False)))
                           for g in data.get("groups") or [] if isinstance(g, dict) and "name" in g],
                   sizes={str(k): (float(v[0]), float(v[1])) for k, v in (data.get("sizes") or {}).items()},
                   port_groups={str(k): bool(v) for k, v in (data.get("portGroups") or {}).items()},
                   comments=comments)


# Version n -> the dict as version n + 1 reads it. A file with no `formatVersion` is version 1. Add an entry with each new FORMAT_VERSION.
MIGRATIONS: dict[int, Callable[[dict], dict]] = {
    1: lambda data: {**data, "comments": data.get("comments", [])},   # 2: comments
}


def file_version(data: dict) -> int:
    version = data.get("formatVersion", 1)
    return version if isinstance(version, int) and version >= 1 else 1


def migrate(data: dict) -> dict:
    """`data` of any older version brought to FORMAT_VERSION, one step at a time."""
    for version in range(file_version(data), FORMAT_VERSION):
        data = MIGRATIONS[version](data)
    return {**data, "formatVersion": FORMAT_VERSION}


def sidecar_path(template_path: str) -> str:
    """`rigs/default/template.json` -> `rigs/default/template.layout.json`."""
    return os.path.splitext(template_path)[0] + ".layout.json"


def read_state(template_path: str) -> tuple[LayoutState | None, str]:
    """(the saved state, a warning). No sidecar is (None, ""): the editor then lays the graph out itself. A sidecar that cannot be read
    is (None, why), and one written by a newer version is read as far as this version understands it, with a warning that a save will
    not overwrite it."""
    path = sidecar_path(template_path)
    if not os.path.exists(path):
        return None, ""
    try:
        with open(path, encoding="utf-8-sig") as stream:
            data = json.load(stream)
        if not isinstance(data, dict):
            raise TypeError("not a JSON object")
        newer = file_version(data) > FORMAT_VERSION
        state = LayoutState.from_json(data if newer else migrate(data))
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        return None, f"Could not read {os.path.basename(path)} ({error}): the layout is made again and a save replaces that file."
    if newer:
        return state, (f"{os.path.basename(path)} is version {file_version(data)}, newer than this editor reads ({FORMAT_VERSION}): "
                       "it is shown as far as it is understood and a save leaves the file alone.")
    return state, ""


def load_state(template_path: str) -> LayoutState | None:
    return read_state(template_path)[0]


def is_newer_on_disk(template_path: str) -> bool:
    """True when the sidecar was written by a newer version than this one: saving would drop what this version does not know."""
    try:
        with open(sidecar_path(template_path), encoding="utf-8-sig") as stream:
            data = json.load(stream)
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and file_version(data) > FORMAT_VERSION


def dumps(value, indent: int = 0) -> str:
    """JSON with two-space indents where a list of plain values (a position, a member list) stays on one line, so a moved node is a
    one-line diff."""
    pad = " " * indent
    if isinstance(value, dict):
        if not value:
            return "{}"
        body = ",\n".join(f"{pad}  {json.dumps(key)}: {dumps(item, indent + 2)}" for key, item in value.items())
        return "{\n" + body + "\n" + pad + "}"
    if isinstance(value, list) and any(isinstance(item, (dict, list)) for item in value):
        return "[\n" + ",\n".join(f"{pad}  {dumps(item, indent + 2)}" for item in value) + "\n" + pad + "]"
    return json.dumps(value)


def save_state(template_path: str, state: LayoutState) -> str:
    """Writes the sidecar and returns its path, or "" when a newer version wrote the file there and it is left alone."""
    if is_newer_on_disk(template_path):
        return ""
    path = sidecar_path(template_path)
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(dumps(state.to_json()) + "\n")
    return path


def _components(nodes: list[str], below: dict[str, set[str]]) -> list[list[str]]:
    """The strongly connected groups of `nodes` (`below[a]` = the nodes a parents), each group a list; Tarjan's, without recursion."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    found: list[list[str]] = []
    for root in nodes:
        if root in index:
            continue
        work = [(root, iter(sorted(below.get(root, ()))))]
        index[root] = low[root] = len(index)
        stack.append(root)
        on_stack.add(root)
        while work:
            node, children = work[-1]
            for child in children:
                if child not in index:
                    index[child] = low[child] = len(index)
                    stack.append(child)
                    on_stack.add(child)
                    work.append((child, iter(sorted(below.get(child, ())))))
                    break
                if child in on_stack:
                    low[node] = min(low[node], index[child])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    group = []
                    while True:
                        member = stack.pop()
                        on_stack.discard(member)
                        group.append(member)
                        if member == node:
                            break
                    found.append(group)
    return found


def _cut_loops(nodes: list[str], parents: dict[str, set[str]], order: dict[str, int]) -> None:
    """Removes from `parents` (node -> its parents) the edges that close a loop, in place. In each loop the module that has a parent
    outside it comes first (a leg hangs from the root, its foot only from the leg), so the edges pointing back into that module are the
    ones cut; with none, the module that comes first in the template."""
    children: dict[str, set[str]] = {}
    for node, its in parents.items():
        for parent in its:
            children.setdefault(parent, set()).add(node)
    while True:
        cut = False
        for group in _components(nodes, children):
            if len(group) < 2 and group[0] not in parents.get(group[0], ()):
                continue
            members = set(group)
            entries = [node for node in group if parents.get(node, set()) - members]
            first = min(entries or group, key=lambda node: order[node])
            for parent in parents[first] & members:
                parents[first].discard(parent)
                children[parent].discard(first)
            cut = True
        if not cut:
            return


def depths(graph: rig_graph.Graph) -> dict[str, int]:
    """Each placed module's column: 0 with no explicit parent, else one past its deepest parent. A matrix parent counts as a parent when
    that does not make a loop (a head's matrix feeds the neck it hangs from, which is not a reason to put the neck after it). A DAG
    loop (a leg takes its foot's ankle as its IK target and the foot hangs from the leg) is cut so that the module with a parent from
    outside it, the limb, comes first."""
    modules = [node.id for node in graph.placed_nodes() if node.kind == rig_graph.MODULE]
    order = {node_id: graph.nodes[node_id].index for node_id in modules}
    known = set(modules)

    def parent_edges(kind: str) -> list[tuple[str, str]]:
        return [(edge.source, edge.target) for edge in graph.edges if edge.kind == kind and not edge.implicit and edge.source != rig_graph.LAYOUT_ID
                and edge.source != edge.target and edge.source in known and edge.target in known]

    parents: dict[str, set[str]] = {node_id: set() for node_id in modules}
    for source, target in parent_edges(rig_graph.DAG):
        parents[target].add(source)
    _cut_loops(modules, parents, order)

    def reaches(start: str, goal: str) -> bool:
        """True when `goal` is `start` or one of its ancestors."""
        seen, todo = set(), [start]
        while todo:
            node = todo.pop()
            if node == goal:
                return True
            if node not in seen:
                seen.add(node)
                todo.extend(parents[node])
        return False

    for source, target in sorted(parent_edges(rig_graph.MATRIX), key=lambda pair: (order[pair[1]], order[pair[0]])):
        if not reaches(source, target):   # the source is not below the target: the edge makes no loop
            parents[target].add(source)

    memo: dict[str, int] = {}

    def depth(node_id: str) -> int:
        if node_id not in memo:
            memo[node_id] = max((depth(parent) + 1 for parent in parents[node_id]), default=0)
        return memo[node_id]

    return {node_id: depth(node_id) for node_id in modules}


def auto_layout(graph: rig_graph.Graph, size_of: Callable[[str], tuple[float, float]], column_gap: float = COLUMN_GAP,
                gap: float = ROW_GAP) -> dict[str, tuple[float, float]]:
    """Top-left positions: columns by DAG depth left to right (each as far from the last as its widest node needs), each column
    ordered by where its parents sit, the layout node at the bottom of the first column. `size_of(node id)` is the node's width
    and its height with its pills."""
    column_of = depths(graph)
    last = max(column_of.values(), default=0)
    for node in graph.placed_nodes():
        if node.kind == rig_graph.REMAP:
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
