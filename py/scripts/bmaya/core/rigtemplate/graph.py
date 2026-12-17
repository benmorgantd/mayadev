"""A rig template as a graph: modules are nodes, parentStructure and matrixParentStructure entries are edges, and a
constraint or solver is a node whose drivers are edges and whose targets are the plugs it sits on (the editor draws it as
a pill on the target module). Read only: nothing here writes a template.

Ports come from RigModules' schema (`schema.ports`): every child plug and socket a module has with its arguments, connected or not.
With no plugin loaded there is no schema, so a node shows only the ports the template names and nothing is checked against the rules.

`check` gives the problems that can be found from the template alone (names, references, loops). `schema.validate` runs RigModules'
own read-phase checks, and the build is the final word.
"""

from __future__ import annotations

import dataclasses
import math
import re

from bmaya.core.rigtemplate import ramp, schema

LAYOUT_ID = "layout_00_M_MOD"
MODULE, CONSTRAINT, SOLVER, REMAP, LAYOUT = "module", "constraint", "solver", "remap", "layout"
DAG, MATRIX, DRIVER = "dag", "matrix", "driver"
SIDE_LETTERS = {"Left": "L", "Right": "R", "Center": "M"}
_SIDE_TOKEN = re.compile(r"_([LR])_")
MAX_SUMMARY_LINES = 12


def swap_side(name: str) -> str:
    """`arm_00_L_MOD` <-> `arm_00_R_MOD`. A name with no side token comes back as it is."""
    return _SIDE_TOKEN.sub(lambda match: "_R_" if match.group(1) == "L" else "_L_", name, count=1)


def parse_name(name: str) -> tuple[str, str, str, str] | None:
    """`shoulderSpace_00_L_CON` -> (`shoulderSpace`, `00`, `L`, `CON`), or None when the name does not follow the convention (or there is
    no schema to say what the convention is)."""
    pattern = schema.name_pattern()
    if pattern is None or not pattern.match(name):
        return None
    base, index, side, kind = name.rsplit("_", 3)
    return base, index, side, kind


def base_name(name: str) -> str:
    """`shoulderSpace_00_L_CON` -> `shoulderSpace`; a name that does not follow the convention comes back whole."""
    parsed = parse_name(name)
    return parsed[0] if parsed else name


def port_uses(port: schema.Port) -> tuple[str, ...]:
    """What a port can be used for, in the words of the template (docs/templates.md): DAG (a `parentStructure` entry: the control is
    reparented), MATRIX (a `matrixParentStructure` entry: only says where the matrix comes from) and CONSTRAINT (a socket is a constraint's
    driver, a plug with a control is its target). A plug with no control has nothing to reparent or constrain, so it is MATRIX only; a socket
    with no control is a driver and a matrix parent, never a DAG parent. Everything else serves all three, which is the overlap."""
    if port.matrix_only:
        return (MATRIX,) if not port.outgoing else (MATRIX, CONSTRAINT)
    return (DAG, MATRIX, CONSTRAINT)


@dataclasses.dataclass(frozen=True)
class Driver:
    ref: str
    label: str = ""
    weight: float | None = None
    space: str = ""                              # a pose solver driver's frame (`module.name`); a constraint driver has none


@dataclasses.dataclass
class Node:
    id: str
    kind: str                                   # MODULE, CONSTRAINT, SOLVER, REMAP or LAYOUT
    type: str                                   # the moduleType, constraint type, or the kind's own name
    index: int = 0                              # place in the template, for stable ordering
    side: str = "Center"
    mirror: bool = False
    plugs: list[str] = dataclasses.field(default_factory=list)      # child plugs the template connects
    sockets: list[str] = dataclasses.field(default_factory=list)    # sockets other nodes read
    plug_choices: list[str] = dataclasses.field(default_factory=list)     # every plug and socket the module can be connected through,
    socket_choices: list[str] = dataclasses.field(default_factory=list)   # for the menu a drop on its body offers (bind_3 of a ribbon)
    port_info: dict[tuple[bool, str], schema.Port] = dataclasses.field(default_factory=dict)   # (outgoing, name) -> the schema's port
    locked: dict[tuple[bool, str], str] = dataclasses.field(default_factory=dict)   # (outgoing, name) of a port the module has only with a bool argument on -> that argument
    port_used: dict[tuple[bool, str], set[str]] = dataclasses.field(default_factory=dict)      # (outgoing, name) -> the DAG, MATRIX and CONSTRAINT uses the template makes of it
    summary: list[str] = dataclasses.field(default_factory=list)    # moduleArgs as short lines, for the full collapse mode
    targets: list[str] = dataclasses.field(default_factory=list)    # constraint and solver: module.plug ids
    drivers: list[Driver] = dataclasses.field(default_factory=list)
    errors: list[str] = dataclasses.field(default_factory=list)
    control: tuple[str, str, str] | None = None   # a constraint on a `targetControl`: (module, side, usage), which `targets` can only approximate

    @property
    def title(self) -> str:
        return self.id


@dataclasses.dataclass(frozen=True)
class Edge:
    kind: str
    source: str
    source_port: str
    target: str
    target_port: str
    implicit: bool = False       # a default to layout_00_M_MOD.end, not written in the template
    via_mirror: bool = False     # the template named the mirrored side (`arm_00_R_MOD.end`): drawn to the authored module


@dataclasses.dataclass(frozen=True)
class Problem:
    node_id: str
    message: str


@dataclasses.dataclass
class Graph:
    rig_name: str = ""
    template_name: str = ""
    author: str = ""
    nodes: dict[str, Node] = dataclasses.field(default_factory=dict)
    edges: list[Edge] = dataclasses.field(default_factory=list)
    problems: list[Problem] = dataclasses.field(default_factory=list)

    def of_kind(self, *kinds: str) -> list[Node]:
        return [node for node in self.nodes.values() if node.kind in kinds]

    def placed_nodes(self) -> list[Node]:
        """The nodes that are boxes in the graph: everything but the pills (constraints and solvers)."""
        return self.of_kind(LAYOUT, MODULE, REMAP)

    def pills_for(self, module_id: str) -> list[Node]:
        """The constraints and solvers that sit on a plug of this module, in template order. The layout node also carries the ones whose
        targets name no module (a new constraint before it has a target, or a mistyped one), so that none is ever out of sight."""
        if module_id == LAYOUT_ID:
            pills = [node for node in self.of_kind(CONSTRAINT, SOLVER)
                     if not any(self.nodes.get(split_ref(t)[0]) is not None and self.nodes[split_ref(t)[0]].kind == MODULE for t in node.targets)]
        else:
            pills = [node for node in self.of_kind(CONSTRAINT, SOLVER) if any(split_ref(t)[0] == module_id for t in node.targets)]
        return sorted(pills, key=lambda node: node.index)

    def problem_count(self) -> int:
        return len(self.problems)


def is_controlless(entry: dict, plug: str) -> bool:
    """True for a child plug that has no control, so it can only name where its matrix comes from (matrixParentStructure)."""
    return schema.is_matrix_only(str(entry.get("moduleType", "")), entry.get("moduleArgs") or {}, plug)


def split_ref(ref: str) -> tuple[str, str]:
    """`module.socket` -> (module, socket). A ref with no dot gives (ref, "")."""
    module, _dot, socket = ref.partition(".")
    return module, socket


def ref_choices(template: dict) -> tuple[list[str], list[str]]:
    """(`module.plug` of every child plug that has a control, `module.socket` of every socket) over the template's modules and the layout,
    for the choosers of a constraint's target and drivers."""
    plugs: list[str] = []
    sockets: list[str] = [f"{LAYOUT_ID}.end"]
    for entry in template.get("rigModules", []) or []:
        if not isinstance(entry, dict) or not entry.get("name"):
            continue
        module_plugs, module_sockets = schema.port_names(str(entry.get("moduleType", "")), entry.get("moduleArgs") or {})
        slot_only = slot_only_plugs(entry)   # a plug whose control takes slot drivers is a Target control, not a Target plug
        plugs += [f"{entry['name']}.{plug}" for plug in module_plugs if not is_controlless(entry, plug) and plug not in slot_only]
        sockets += [f"{entry['name']}.{socket}" for socket in module_sockets]
    return plugs, sockets


@dataclasses.dataclass(frozen=True)
class ControlChoice:
    """One control a constraint can sit on: a plug control is written as `target` (`module.plug`), a slot one as `targetControl`
    (`[side, usage]`)."""
    module: str
    side: str
    usage: str
    kind: str                       # plug or slot
    plug: str = ""

    @property
    def label(self) -> str:
        return f"{self.module} · {self.usage}  ({self.kind})"

    @property
    def target(self) -> str | list[str]:
        return f"{self.module}.{self.plug}" if self.kind == "plug" and self.plug else [self.side, self.usage]


def control_choices(template: dict) -> list[ControlChoice]:
    """Every control of the template's modules that a constraint can move, each with how it is reached, for the control chooser. A plug
    that has a control but that no listed control sits on (a plugin that lists no controls) is offered as a plug control by its name."""
    choices: list[ControlChoice] = []
    for entry in template.get("rigModules", []) or []:
        if not isinstance(entry, dict) or not entry.get("name"):
            continue
        module, module_type, args = str(entry["name"]), str(entry.get("moduleType", "")), entry.get("moduleArgs") or {}
        listed = [control for control in schema.controls(module_type, args) if control.kind != "derived"]
        choices += [ControlChoice(module, control.side, control.usage, control.kind, control.plug) for control in listed]
        covered = {control.plug for control in listed if control.plug}
        slot_only = slot_only_plugs(entry)
        module_plugs, _sockets = schema.port_names(module_type, args)
        choices += [ControlChoice(module, "", plug, "plug", plug) for plug in module_plugs
                    if plug not in covered and plug not in slot_only and not is_controlless(entry, plug)]
    return choices


def control_kind(template: dict, entry: dict) -> str:
    """How the constraint `entry`'s control is reached, from RigModules' schema: "plug" or "slot", or "" when the entry names no control
    the schema lists (an older plugin, or a control typed by hand). A `target` of `module.plug` is a plug control whatever the schema says of it."""
    target, selector = entry.get("target"), entry.get("targetControl")
    if target:
        module, plug = split_ref(str(target))
        found = [choice for choice in control_choices(template) if choice.module == module and choice.plug == plug]
        return found[0].kind if found else "plug"
    if isinstance(selector, (list, tuple)) and len(selector) == 2:
        side, usage = str(selector[0]), str(selector[1]).strip()
        kinds = {choice.kind for choice in control_choices(template) if choice.side == side and choice.usage == usage}
        return kinds.pop() if len(kinds) == 1 else ""   # the selector names no module: two modules of different kinds leave it open
    return ""


def weights_note(rows: list) -> str:
    """Where the drivers' weights live, for the constraint form. A plug or slot control with one driver keeps its weight as rig data: the
    animator cannot key it. With several drivers each is a keyable `space_<label>` channel on the control, which is the animator's space switch.
    The note is the same for every kind. `rows` is a constraint's `drivers` list. "" with no drivers."""
    drivers = _drivers_of({"drivers": rows})
    if not drivers:
        return ""
    channels = ", ".join(f"space_{driver.label or driver.ref}" for driver in drivers)
    if len(drivers) == 1:
        return "One driver: its weight is rig data (the weight field), not keyable. A second driver gives the control keyable space channels."
    return f"{len(drivers)} drivers: each weight is a keyable channel on the control: {channels}."


def driver_choices(template: dict) -> list[str]:
    """`module.name` of everything a constraint may follow: the layout's end, then each module's controls, bind joints and parent sockets
    (RigModules' driver catalog). A plugin that lists no catalog gives the sockets alone."""
    names: list[str] = [f"{LAYOUT_ID}.end"]
    for entry in template.get("rigModules", []) or []:
        if not isinstance(entry, dict) or not entry.get("name"):
            continue
        module_type, args = str(entry.get("moduleType", "")), entry.get("moduleArgs") or {}
        listed = schema.drivers(module_type, args)
        if listed is None:
            listed = tuple(schema.port_names(module_type, args)[1])
        names += [f"{entry['name']}.{name}" for name in listed]
    return names


def slot_only_plugs(entry: dict) -> set[str]:
    """The child plugs of one module entry whose control takes slot drivers and refuses a plug constraint (a TwoBoneIk's pole and settings
    control). They are chosen with `targetControl`, never as a `target` plug. Empty with no schema."""
    return {port.name for port in schema.ports(str(entry.get("moduleType", "")), entry.get("moduleArgs") or {}) if port.slot_only and not port.outgoing}


def default_target(template: dict, module_id: str) -> str:
    """The `module.plug` a new constraint on `module_id` targets: the module's first child plug that has a control and that no constraint
    targets yet, else its first one. "" when the module has no such plug (or no schema says what its plugs are)."""
    plugs = [plug for plug in ref_choices(template)[0] if split_ref(plug)[0] == module_id]
    taken = {str(entry.get("target")) for entry in template.get("constraints", []) or [] if isinstance(entry, dict)}
    return next((plug for plug in plugs if plug not in taken), plugs[0] if plugs else "")


def summarize_args(args: dict) -> list[str]:
    """moduleArgs as short lines: a joint list as `first .. last (n)`, a scalar as `key: value`, a point list as a count."""
    lines: list[str] = []
    for key, value in args.items():
        if isinstance(value, list) and value and all(isinstance(item, list) and len(item) == 2 and isinstance(item[0], str) for item in value):
            names = [item[1] for item in value]
            lines.append(f"{key}: {names[0]}" if len(names) == 1 else f"{key}: {names[0]} .. {names[-1]} ({len(names)})")
        elif isinstance(value, list) and value and all(isinstance(item, list) for item in value):
            lines.append(f"{key}: {len(value)} points")
        elif isinstance(value, list):
            lines.append(f"{key}: {', '.join(str(item) for item in value)}")
        elif isinstance(value, dict):
            lines.append(f"{key}: ...")
        else:
            lines.append(f"{key}: {value}")
    return lines


def build_graph(template: dict) -> Graph:
    """The graph of a parsed template. Never raises for a malformed template: what is wrong becomes a Problem."""
    graph = Graph(rig_name=str(template.get("rigName", "")), template_name=str(template.get("rigTemplateName", "")),
                  author=str(template.get("rigAuthor", "")))
    graph.nodes[LAYOUT_ID] = Node(LAYOUT_ID, LAYOUT, "Layout", index=-1, sockets=["end"], socket_choices=["end"])
    modules = [entry for entry in template.get("rigModules", []) if isinstance(entry, dict)]
    mirrored: dict[str, str] = {}
    for index, entry in enumerate(modules):
        name = str(entry.get("name", ""))
        if name in graph.nodes:
            _problem(graph, name, "Two modules have this name." if graph.nodes[name].kind == MODULE else "This name is reserved.")
            continue
        node = Node(name, MODULE, str(entry.get("moduleType", "")), index=index, side=str(entry.get("side", "Center")),
                    mirror=bool(entry.get("mirror", False)), summary=summarize_args(entry.get("moduleArgs", {}) or {}))
        listed = schema.ports(node.type, entry.get("moduleArgs") or {})
        node.port_info = {(port.outgoing, port.name): port for port in listed}
        node.plug_choices = [port.name for port in listed if not port.outgoing]
        node.socket_choices = [port.name for port in listed if port.outgoing]
        for locked in schema.locked_ports(node.type, entry.get("moduleArgs") or {}):   # after the real ones: drawn dim, and a drop on one turns its argument on
            node.locked[(locked.port.outgoing, locked.port.name)] = locked.arg
            node.port_info[(locked.port.outgoing, locked.port.name)] = locked.port
            (node.socket_choices if locked.port.outgoing else node.plug_choices).append(locked.port.name)
        graph.nodes[name] = node
        if node.mirror:
            if node.side not in ("Left", "Right"):
                _problem(graph, name, "Only a Left or Right module can mirror.")
            else:
                mirrored[swap_side(name)] = name
        _check_name(graph, node, "MOD")

    base = len(modules)
    for index, entry in enumerate(modules):
        node = graph.nodes.get(str(entry.get("name", "")))
        if node is None or node.index != index:
            continue
        for key, kind in (("parentStructure", DAG), ("matrixParentStructure", MATRIX)):
            for plug, ref in (entry.get(key) or {}).items():
                # A plug with no control has nothing to reparent: its parentStructure entry only says where its matrix comes from.
                _add_parent_edge(graph, mirrored, node, str(plug), ref, MATRIX if is_controlless(entry, plug) else kind)
        if not any(edge.target == node.id and not edge.implicit for edge in graph.edges):
            graph.edges.append(Edge(DAG, LAYOUT_ID, "end", node.id, "start", implicit=True))

    for index, entry in enumerate(template.get("constraints", []) or []):
        _add_pill(graph, mirrored, entry, CONSTRAINT, str(entry.get("type", "Parent")), base + index, modules)
    for index, entry in enumerate(template.get("poseSolvers", []) or []):
        _add_pill(graph, mirrored, entry, SOLVER, "PoseSolver", base + 1000 + index)
    for index, entry in enumerate(template.get("remaps", []) or []):
        _add_standalone(graph, entry, REMAP, "Remap", base + 3000 + index)
    _check_loops(graph)
    _mark_used(graph)
    return graph


def _mark_used(graph: Graph) -> None:
    """Records on each node which of its ports the template uses, and for what: a parent edge uses its two ends as DAG or MATRIX, a driver
    uses its socket, and a constraint or solver target uses its plug."""
    def mark(node_id: str, outgoing: bool, port: str, use: str) -> None:
        node = graph.nodes.get(node_id)
        if node is not None:
            node.port_used.setdefault((outgoing, port), set()).add(use)

    for edge in graph.edges:
        if edge.implicit:
            continue
        use = {DAG: DAG, MATRIX: MATRIX, DRIVER: CONSTRAINT}[edge.kind]
        mark(edge.source, True, edge.source_port, use)
        if edge.kind != DRIVER:
            mark(edge.target, False, edge.target_port, use)
    for node in graph.of_kind(CONSTRAINT, SOLVER):
        for target in node.targets:
            module, plug = split_ref(target)
            mark(module, False, plug, CONSTRAINT)


def check(graph: Graph) -> list[Problem]:
    return list(graph.problems)


def _problem(graph: Graph, node_id: str, message: str) -> None:
    graph.problems.append(Problem(node_id, message))
    node = graph.nodes.get(node_id)
    if node is not None:
        node.errors.append(message)


def _check_name(graph: Graph, node: Node, kind: str) -> None:
    if node.id == LAYOUT_ID:
        _problem(graph, node.id, "This name is reserved for the layout module.")
        return
    if schema.name_pattern() is None:
        return   # no schema, so no rule to check against
    parsed = parse_name(node.id)
    if parsed is None or parsed[3] != kind:
        _problem(graph, node.id, f"The name must follow <camelCaseName>_##_<L|R|M>_{kind}.")
    elif node.kind == MODULE and SIDE_LETTERS.get(node.side) != parsed[2]:
        _problem(graph, node.id, f"The side letter {parsed[2]} does not match side {node.side}.")


def _resolve(graph: Graph, mirrored: dict[str, str], ref: str) -> tuple[str | None, str, bool, bool]:
    """(node id or None, socket, via a mirrored name, outside the rig). A `parent:` ref names another rig."""
    if ref.startswith("parent:"):
        return None, "", False, True
    module, socket = split_ref(ref)
    if module in graph.nodes:
        return module, socket, False, False
    if module in mirrored:
        return mirrored[module], socket, True, False
    return None, socket, False, False


def _add_parent_edge(graph: Graph, mirrored: dict[str, str], node: Node, plug: str, ref: object, kind: str) -> None:
    if not isinstance(ref, str) or "." not in ref:
        _problem(graph, node.id, f"{plug}: write the socket as module.socket, not {ref!r}.")
        return
    if plug not in node.plugs:
        node.plugs.append(plug)
    source, socket, via_mirror, external = _resolve(graph, mirrored, ref)
    if external:
        return
    if source is None:
        _problem(graph, node.id, f"{plug}: there is no module {split_ref(ref)[0]!r}.")
        return
    if socket not in graph.nodes[source].sockets:
        graph.nodes[source].sockets.append(socket)
    graph.edges.append(Edge(kind, source, socket, node.id, plug, implicit=source == LAYOUT_ID and kind == DAG, via_mirror=via_mirror))


def _drivers_of(entry: dict) -> list[Driver]:
    drivers = []
    for item in entry.get("drivers", []) or []:
        if isinstance(item, str):
            drivers.append(Driver(item))
        elif isinstance(item, dict):
            drivers.append(Driver(str(item.get("driver") or item.get("source") or ""), str(item.get("label", "")), item.get("weight"),
                                  str(item.get("space") or "")))   # a constraint's driver is `driver`, a pose solver's is `source`
    return drivers


def control_module(modules: list[dict], selector: object) -> str:
    """The module a `targetControl` `[side, usage]` names. RigModules' schema lists each module's controls, so the module that lists the
    pair is the answer. A module whose controls the schema does not list (an older plugin, or an FkHierarchy's, which follow the skeleton)
    is found from the template alone: a module that lists the pair as a joint, or one on that side whose `controlName` the usage starts
    with (a TwoBoneIk's `armPole` is `arm` plus `Pole`). "" when none or several match: RigModules says which control it is when the
    template is validated, so nothing is reported here."""
    if not isinstance(selector, (list, tuple)) or len(selector) != 2:
        return ""
    side, usage = str(selector[0]), str(selector[1]).strip()
    found: list[str] = []
    for entry in modules:
        args = entry.get("moduleArgs") or {}
        module_type = str(entry.get("moduleType", ""))
        listed = any(control.side == side and control.usage == usage for control in schema.controls(module_type, args))
        if not listed and (not schema.controls_listed(module_type, args) or not schema.controls_complete(module_type, args)):
            joints = args.get("joints") if isinstance(args.get("joints"), list) else []
            listed = any(isinstance(joint, (list, tuple)) and len(joint) == 2 and str(joint[0]) == side and str(joint[1]) == usage for joint in joints)
        prefix = str(args.get("controlName") or "")
        named = not schema.controls_listed(module_type, args) and bool(prefix) and str(entry.get("side", "Center")) == side and usage.startswith(prefix)
        if (listed or named) and str(entry.get("name", "")) not in found:
            found.append(str(entry.get("name", "")))
    return found[0] if len(found) == 1 else ""


def _add_pill(graph: Graph, mirrored: dict[str, str], entry: object, kind: str, type_name: str, index: int, modules: list[dict] | None = None) -> None:
    if not isinstance(entry, dict):
        return
    name = str(entry.get("name", ""))
    if name in graph.nodes:
        _problem(graph, name, "Two nodes have this name.")
        return
    control_target = entry.get("targetControl") if kind == CONSTRAINT and not entry.get("target") else None
    if kind == SOLVER:
        raw_targets = entry.get("targets")
    elif control_target:
        module = control_module(modules or [], control_target)   # `[side, usage]` is not a `module.plug` string
        raw_targets = [f"{module}.{str(control_target[1]).strip()}"] if module else []   # the usage stands where a plug name would
    else:
        raw_targets = [entry.get("target")]
    targets = [str(target) for target in (raw_targets or []) if target]
    node = Node(name, kind, type_name, index=index, targets=targets, drivers=_drivers_of(entry), mirror=bool(entry.get("mirror", False)))
    if control_target and targets:
        node.control = (module, str(control_target[0]), str(control_target[1]).strip())
    graph.nodes[name] = node
    _check_name(graph, node, "CON")
    if not targets and not control_target:
        _problem(graph, name, "It has no target.")
    for target in targets:
        module, plug = split_ref(target)
        if module not in graph.nodes or graph.nodes[module].kind != MODULE:
            _problem(graph, name, f"The target {target!r} names no module.")
    def keys(constraint: Node) -> set[tuple]:
        """What a constraint sits on: its (module, side, usage) for a `targetControl`, whose usage is not a plug name, else its `module.plug`s."""
        return {("control",) + constraint.control} if constraint.control else {split_ref(t) for t in constraint.targets}
    seen = set().union(*(keys(other) for other in graph.of_kind(CONSTRAINT) if other.id != name))
    if kind == CONSTRAINT and keys(node) & seen:
        _problem(graph, name, f"Another constraint already targets {node.targets[0] if node.targets else 'this control'}.")
    if kind == CONSTRAINT:
        _check_constraint(graph, node, entry)
    if kind == SOLVER:
        _check_solver(graph, node, entry)
        if entry.get("mode") == "float":
            return   # a float driver is `control.channel`, not a socket: no module to draw it from
    for driver in node.drivers:
        source, socket, via_mirror, external = _resolve(graph, mirrored, driver.ref)
        if external:
            continue
        if source is None:
            _problem(graph, name, f"The driver {driver.ref!r} names no module.")
            continue
        if socket and socket not in graph.nodes[source].sockets:
            graph.nodes[source].sockets.append(socket)
        graph.edges.append(Edge(DRIVER, source, socket, name, driver.label or driver.ref, via_mirror=via_mirror))


def _check_constraint(graph: Graph, node: Node, entry: dict) -> None:
    """What RigModules' docs/templates.md says about a constraint and the template alone can show."""
    types = schema.constraint_types()
    if types and node.type not in types:
        _problem(graph, node.id, f"{node.type!r} is not a constraint type ({', '.join(types)}).")
    if not node.drivers:
        _problem(graph, node.id, "It has no drivers.")
    labels = [driver.label or driver.ref for driver in node.drivers]
    for label in sorted({label for label in labels if labels.count(label) > 1}):
        _problem(graph, node.id, f"Two drivers are called {label!r}: a label is unique within the constraint.")
    if entry.get("target"):   # a `target` plug takes drivers from other modules only; a `targetControl` may follow its own module's earlier control
        own, plug = split_ref(str(entry["target"]))
        owner = graph.nodes.get(own)
        port = owner.port_info.get((False, plug)) if owner is not None else None
        if port is not None and port.slot_only:
            _problem(graph, node.id, f"{plug} takes no plug constraint: its control takes drivers on the module itself. Pick its control as the "
                                     f"Control instead.")
        for driver in node.drivers:
            if split_ref(driver.ref)[0] == own:
                _problem(graph, node.id, f"A module cannot drive its own child plug: {driver.ref} is on {own}.")


def _check_solver(graph: Graph, node: Node, entry: dict) -> None:
    """What RigModules' docs/templates.md says about a pose solver and the template alone can show."""
    for key, allowed in (("mode", schema.solver_values("modes")), ("kernel", schema.solver_values("kernels")), ("metric", schema.solver_values("metrics"))):
        if allowed and key in entry and entry[key] not in allowed:
            _problem(graph, node.id, f"{key} must be one of {', '.join(allowed)}, not {entry[key]!r}.")
    if "radius" in entry and entry["radius"] != "auto" and not (isinstance(entry["radius"], (int, float)) and entry["radius"] > 0):
        _problem(graph, node.id, "radius must be a number above 0, or auto.")
    if "translationScale" in entry and not (isinstance(entry["translationScale"], (int, float)) and entry["translationScale"] > 0):
        _problem(graph, node.id, "translationScale must be a number above 0.")
    if not node.drivers:
        _problem(graph, node.id, "It has no drivers.")
    if any(driver.weight is not None and not driver.weight > 0 for driver in node.drivers):
        _problem(graph, node.id, "A driver's weight must be above 0.")
    float_mode = entry.get("mode") == "float"
    for driver in node.drivers:
        if float_mode and "." not in driver.ref:
            _problem(graph, node.id, f"A float driver is control.channel, not {driver.ref!r}.")
        if driver.space and float_mode:
            _problem(graph, node.id, f"{driver.ref}: a float driver has no space.")
    if not float_mode:
        owners = {split_ref(target)[0] for target in node.targets}
        for driver in node.drivers:
            if split_ref(driver.ref)[0] in owners:
                _problem(graph, node.id, f"A module cannot drive its own child plug: {driver.ref} is on {split_ref(driver.ref)[0]}.")
    for target in node.targets:
        for other in graph.of_kind(SOLVER):
            if other.id != node.id and other.index < node.index and target in other.targets:
                _problem(graph, node.id, f"{other.id} already targets {target}: a plug is the target of one solver at most.")


def _add_standalone(graph: Graph, entry: object, kind: str, type_name: str, index: int) -> None:
    if isinstance(entry, dict) and str(entry.get("name", "")) not in graph.nodes:
        name = str(entry.get("name", ""))
        node = Node(name, kind, type_name, index=index, summary=summarize_args({k: v for k, v in entry.items() if k not in ("name", "type")}))
        graph.nodes[name] = node
        if kind == REMAP:
            _check_name(graph, node, "CON")
            _check_remap(graph, node, entry)


def _check_remap(graph: Graph, node: Node, entry: dict) -> None:
    """What RigModules' docs/remap.md says about a remap and the template alone can show."""
    channels = entry.get("channels")
    if not isinstance(channels, list) or not channels:
        _problem(graph, node.id, "It has no channels.")
        return
    seen: set[str] = set()
    for position, channel in enumerate(channels):
        if not isinstance(channel, dict):
            _problem(graph, node.id, f"Channel {position} is not a set of keys.")
            continue
        label = str(channel.get("name", ""))
        where = f"Channel {label!r}" if label else f"Channel {position}"
        pattern = schema.channel_name_pattern()
        if not label:
            _problem(graph, node.id, f"{where} needs a name.")
        elif pattern is not None and not pattern.match(label):
            _problem(graph, node.id, f"{where} needs a name of letters, digits and _, starting with a letter.")
        elif label in seen:
            _problem(graph, node.id, f"{where}: two channels have this name.")
        seen.add(label)
        for key in ("inMin", "inMax", "outMin", "outMax"):
            if key in channel and not (isinstance(channel[key], (int, float)) and not isinstance(channel[key], bool) and math.isfinite(channel[key])):
                _problem(graph, node.id, f"{where}: {key} must be a finite number.")
        if channel.get("inMin", 0) == channel.get("inMax", 1):
            _problem(graph, node.id, f"{where}: inMin and inMax must differ.")
        if "interp" in channel and channel["interp"] not in ramp.interps():
            _problem(graph, node.id, f"{where}: interp must be one of {', '.join(ramp.interps())}.")
        if "clamp" in channel and not isinstance(channel["clamp"], bool):
            _problem(graph, node.id, f"{where}: clamp is true or false.")
        if "curve" in channel and ramp.check(channel["curve"]):
            _problem(graph, node.id, f"{where}: {ramp.check(channel['curve'])}")
        for key in ("source", "connectTo"):
            if key in channel and not (isinstance(channel[key], str) and "." in channel[key].strip(".")):
                _problem(graph, node.id, f"{where}: {key} is written node.attribute.")


def _check_loops(graph: Graph) -> None:
    parents: dict[str, list[str]] = {}
    for edge in graph.edges:
        if edge.kind == DAG and not edge.implicit:
            parents.setdefault(edge.target, []).append(edge.source)
    done: set[str] = set()
    reported: set[str] = set()

    def visit(node_id: str, path: list[str]) -> None:
        if node_id in path:
            if node_id not in reported:
                reported.add(node_id)
                _problem(graph, node_id, "It is its own DAG parent through " + " > ".join(path[path.index(node_id):] + [node_id]) + ".")
            return
        if node_id in done:
            return
        for parent in parents.get(node_id, []):
            visit(parent, path + [node_id])
        done.add(node_id)

    for node_id in list(parents):
        visit(node_id, [])
