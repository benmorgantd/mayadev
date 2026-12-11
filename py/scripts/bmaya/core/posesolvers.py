"""The pose solver editor's model: the solvers of a scene, their poses, and the commands that edit them (RigModules D98).

No Qt and no Maya import. `commands` is `maya.cmds` or anything with the calls named in `PoseSolverSession`, which is
how the tests run it, so this is plain Python. The window (bmaya.maya_ui.posesolvers) reads it and calls it, and
bmaya.maya.posesolvers makes the one that talks to Maya.

The session never touches a node plug: it reads `getRigPoseSolver`, edits with `setRigPose`, `removeRigPose`,
`renameRigPose`, `mirrorRigSolverPose` and `loadRigSolverPoses`, writes with `saveRigSolverPoses`, and shows and hides
the authoring display with `showRigPoseSolvers` and `hideRigPoseSolvers`. The one exception is Go to pose, which writes
the channels a pose stored in its `controlPose` (documented on the method).
"""

from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Callable, Iterable, Sequence
from typing import Any

import bmaya.core.observable

SOLVER_TYPE = "rigPoseSolver"
GHOST_TYPE = "rigControlNode"
GHOST_SHAPE, GHOST_ALPHA = "Pivot", 0.5
MAX_RADIUS = 1.0e6   # the node attribute's limit; 0 is automatic   # a ghost is drawn as a Pivot (three flat double arrows, one per axis: it shows direction), at half opacity
REMAP_TYPE = "rigRemap"
WEIGHT_DECIMALS = 2   # a weight shows with this many decimals, so a smaller move is not a change
BASE, COMBO, UNDEFINED = "base", "combo", "undefined"
MIN_COMBO_PARENTS, MAX_COMBO_PARENTS = 2, 4
SIDE_PATTERN = re.compile(r"_([LR])_")
SAVED, LOAD_OK, LOAD_ID_MISMATCH = "saved", "ok", "idMismatch"


class PoseSolverError(RuntimeError):
    """A refusal that changes nothing: no solver, no pose, a name that is taken, a combo of the wrong size."""


def split_node(node: str) -> tuple[str, str]:
    """(namespace, name) of a node path: 'hero:shoulderFix_00_L_CON' is ('hero', 'shoulderFix_00_L_CON'). The root
    namespace is ''."""
    leaf = node.rsplit("|", 1)[-1]
    namespace, _, name = leaf.rpartition(":")
    return namespace, name


def twin_name(node: str) -> str | None:
    """The node name of the other side's solver, found by the side token of its name (_L_ or _R_), or None for a
    solver with no side (Center). The twin may not exist: ask the scene."""
    namespace, name = split_node(node)
    match = SIDE_PATTERN.search(name)
    if match is None:
        return None
    other = "R" if match.group(1) == "L" else "L"
    twin = name[:match.start()] + f"_{other}_" + name[match.end():]
    return f"{namespace}:{twin}" if namespace else twin


def format_values(values: Any) -> str:
    """One line for a driver value or a fixup: a float driver's number, or 'translate 0, 0.4, 0  rotate 0, 10, 0'."""
    if isinstance(values, dict):
        parts = []
        for key, value in values.items():
            parts.append(f"{key} {format_values(value)}")
        return "  ".join(parts)
    if isinstance(values, (list, tuple)):
        return ", ".join(format_values(value) for value in values)
    if isinstance(values, float):
        return f"{values:.4g}"
    return str(values)


def _id_of(entry: Any) -> str:
    """A driver or target as the solver reports it: a bare id, or an object that names it."""
    if isinstance(entry, dict):
        for key in ("id", "source", "name", "target"):
            if isinstance(entry.get(key), str):
                return entry[key]
        return json.dumps(entry, sort_keys=True)
    return str(entry)


@dataclasses.dataclass(frozen=True)
class PoseInfo:
    """One pose of a solver. kind is base (a location in driver space), combo (parents named in combo) or undefined
    (a name only, weight held at 0). drivers and fixups map an id to its value; control_pose maps a control to its
    channel values, empty when the pose has none."""

    name: str
    kind: str
    weight: float = 0.0
    combo: tuple[str, ...] = ()
    drivers: dict = dataclasses.field(default_factory=dict)
    fixups: dict = dataclasses.field(default_factory=dict)
    control_pose: dict = dataclasses.field(default_factory=dict)

    @property
    def can_go_to(self) -> bool:
        return bool(self.control_pose)


@dataclasses.dataclass(frozen=True)
class SolverInfo:
    """One solver as getRigPoseSolver reports it. node is the name that commands take."""

    node: str
    mode: str
    status: str
    drivers: tuple[str, ...]
    targets: tuple[str, ...]
    poses: tuple[PoseInfo, ...]

    @property
    def namespace(self) -> str:
        return split_node(self.node)[0]

    @property
    def name(self) -> str:
        return split_node(self.node)[1]

    @property
    def has_problem(self) -> bool:
        """Whether the status is an id mismatch or a solve error (shown in red). An empty status or 'ok' is healthy."""
        status = self.status.lower()
        return any(word in status for word in ("mismatch", "error", "fail", "invalid"))

    def pose(self, name: str) -> PoseInfo | None:
        return next((pose for pose in self.poses if pose.name == name), None)

    @property
    def base_poses(self) -> tuple[str, ...]:
        return tuple(pose.name for pose in self.poses if pose.kind == BASE)

    def structure(self) -> tuple:
        """Everything but the live weights, to tell an edit from a weight change."""
        return (self.node, self.mode, self.status, self.drivers, self.targets,
                tuple((pose.name, pose.kind, pose.combo, json.dumps([pose.drivers, pose.fixups, pose.control_pose], sort_keys=True))
                      for pose in self.poses))


def parse_solver(node: str, text: str) -> SolverInfo:
    """Reads getRigPoseSolver's JSON. Raises PoseSolverError for text that is not a solver's state."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as error:
        raise PoseSolverError(f"{node}: getRigPoseSolver returned text that is not JSON.") from error
    if not isinstance(data, dict):
        raise PoseSolverError(f"{node}: getRigPoseSolver did not return an object.")
    weights = data.get("weights") or {}
    stored = data.get("poses") or {}
    entries = stored.get("poses", []) if isinstance(stored, dict) else stored
    poses = []
    for entry in entries:
        combo = tuple(entry.get("combo") or ())
        drivers = entry.get("drivers") or {}
        fixups = entry.get("fixups") or {}
        if combo:
            kind = COMBO
        elif drivers:
            kind = BASE
        else:
            kind = UNDEFINED
        poses.append(PoseInfo(name=entry["name"], kind=kind, weight=float(weights.get(entry["name"], 0.0)), combo=combo,
                              drivers=drivers, fixups=fixups, control_pose=entry.get("controlPose") or {}))
    return SolverInfo(node=node, mode=str(data.get("mode", "")), status=str(data.get("status") or ""),
                      drivers=tuple(_id_of(entry) for entry in data.get("drivers") or ()),
                      targets=tuple(_id_of(entry) for entry in data.get("targets") or ()), poses=tuple(poses))


# ---- a new solver: the entry for the rig template's poseSolvers list ------------------------------------------
# RigModules docs/naming.md (the name), docs/templates.md#pose-solvers (the keys) and docs/pose-solver.md. The rules here are
# the ones the template checks first; the plugin still has the last word (a missing module, a plug that takes no constraint).

MATRIX, FLOAT = "matrix", "float"
MODES = (MATRIX, FLOAT)
DEFAULT_SOLVER_BASE, DEFAULT_SOLVER_SIDE = "poseFix", "M"
_INDEX = r"(?:\d\d|[1-9]\d{2,})"   # at least two digits, no leading zero past two: 00, 07, 100
_NAME = r"[a-z][A-Za-z0-9]*_" + _INDEX + r"_[LRM]_"
SOLVER_NAME = re.compile(r"^(?P<base>[a-z][A-Za-z0-9]*)_(?P<index>" + _INDEX + r")_(?P<side>[LRM])_CON$")
_MODULE_ID = re.compile(r"^(?P<module>" + _NAME + r"MOD)\.(?P<name>[A-Za-z][A-Za-z0-9_]*)$")
_PLUG_ID = re.compile(r"^(?P<module>" + _NAME + r"MOD)\.(?P<name>[A-Za-z][A-Za-z0-9]*)$")
_CHANNEL_ID = re.compile(r"^(?P<control>" + _NAME + r"CTRL)\.(?P<name>[A-Za-z][A-Za-z0-9]*)$")

# The child plugs of each module type that has a control, from RigModules docs/modules.md. RigModules has no query that lists a
# module's child plugs, so this is a table; the picker is editable, so a plug it lacks (a ReverseFoot's) can be typed.
CHILD_PLUGS_BY_MODULE_TYPE = {
    "FkChain": ("start",), "FkHierarchy": ("start",), "SingleJoint": ("start",), "Aim": ("target", "up"),
    "TwoBoneIk": ("start", "ik", "pole", "settings", "ikStart"), "Ribbon": ("start", "end"),
}


@dataclasses.dataclass(frozen=True)
class DriverSpec:
    """One driver of a new solver. In matrix mode source is a socket or control id `module.name` and space an optional
    `module.name` whose frame the motion is measured in. In float mode source is `control.channel` and space is empty."""

    source: str
    space: str = ""


@dataclasses.dataclass(frozen=True)
class RigChoices:
    """What the New Solver pickers offer, read from the active rig: socket ids (matrix drivers and spaces), child plug ids
    (targets) and control channel ids (float drivers), each `thing.name` with no namespace, as a template writes them."""

    sockets: tuple[str, ...] = ()
    child_plugs: tuple[str, ...] = ()
    channels: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class CreatedSolver:
    """A solver the window made: its node, and the `poseSolvers` entry that would rebuild it from a template."""

    node: str
    entry: dict

    @property
    def text(self) -> str:
        return entry_text(self.entry)


@dataclasses.dataclass(frozen=True)
class CheckReport:
    """What a dry-run check found. errors would stop the solver being made (or are wrong in it); notes are ids the rig's lists do
    not show, which the plugin may still accept (RigModules has no query that lists every plug)."""

    errors: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def text(self) -> str:
        lines = [f"Problem: {line}" for line in self.errors] + [f"Note: {line}" for line in self.notes]
        return "\n".join(lines) if lines else "No problems found."


@dataclasses.dataclass(frozen=True)
class SolverSettings:
    """A solver's kernel (one of kernels) and radius (0 is automatic: the mean nearest-pose distance times 1.5)."""

    kernel: str
    radius: float
    kernels: tuple[str, ...]


def validate_solver_name(name: str, taken: Iterable[str] = ()) -> str:
    """The solver's name, stripped, when it is `<camelCase>_<##>_<L|R|M>_CON` and not in taken. Raises PoseSolverError."""
    name = name.strip()
    if not SOLVER_NAME.match(name):
        raise PoseSolverError(f"{name or 'The name'!r} is not a solver name: it is <camelCaseName>_<##>_<L|R|M>_CON, "
                              "such as shoulderFix_00_L_CON (two digit index, a side letter, CON).")
    if name in set(taken):
        raise PoseSolverError(f"There is already a solver named {name}.")
    return name


def default_solver_name(taken: Iterable[str] = (), base: str = DEFAULT_SOLVER_BASE, side: str = DEFAULT_SOLVER_SIDE) -> str:
    """base_00_side_CON, or the first index that taken does not have."""
    taken = set(taken)
    index = 0
    while f"{base}_{index:02d}_{side}_CON" in taken:
        index += 1
    return f"{base}_{index:02d}_{side}_CON"


def suggest_solver_name(target: str, taken: Iterable[str] = ()) -> str:
    """A name from a target id: 'deltoidHelper_00_L_MOD.start' suggests deltoidHelperFix_00_L_CON. Anything else gets the default."""
    match = _PLUG_ID.match(target.strip())
    if match is None:
        return default_solver_name(taken)
    base, _, rest = match.group("module").partition("_")
    side = rest.split("_")[1]
    return default_solver_name(taken, f"{base}Fix", side)


def module_of(entry_id: str) -> str:
    """The module or control of an id: 'armFk_00_L_MOD.start' is 'armFk_00_L_MOD'."""
    return entry_id.rpartition(".")[0]


def _check_id(pattern: re.Pattern, value: str, what: str, example: str) -> str:
    value = value.strip()
    if ":" in value:
        value = value.rpartition(":")[2]   # a namespace is not part of a template id
    if not pattern.match(value):
        raise PoseSolverError(f"{value or what!r} is not a {what}: write it as {example}.")
    return value


def build_solver_entry(name: str, mode: str, drivers: Sequence[DriverSpec], targets: Sequence[str],
                       taken_names: Iterable[str] = (), taken_targets: Iterable[str] = ()) -> dict:
    """The `poseSolvers` entry for a new solver: {name, [mode], drivers, targets}, checked. A matrix solver leaves mode out, as
    the template's default; no `mirror` (createRigPoseSolvers does not accept it: make both sides). taken_names and
    taken_targets are what the rig's other solvers already have (a plug is the target of one solver at most). Raises
    PoseSolverError, naming what to fix, before anything is sent to Maya."""
    name = validate_solver_name(name, taken_names)
    if mode not in MODES:
        raise PoseSolverError(f"The mode is {MATRIX} or {FLOAT}, not {mode!r}.")
    if not drivers:
        raise PoseSolverError("Add at least one driver.")
    if not targets:
        raise PoseSolverError("Add at least one target.")
    clean_targets: list[str] = []
    for target in targets:
        target = _check_id(_PLUG_ID, target, "child plug", "deltoidHelper_00_L_MOD.start")
        if target in clean_targets:
            raise PoseSolverError(f"{target} is a target twice.")
        if target in set(taken_targets):
            raise PoseSolverError(f"{target} is already the target of another solver: a plug has one pose solver at most.")
        clean_targets.append(target)
    entries: list[dict] = []
    seen: list[str] = []
    for driver in drivers:
        if mode == MATRIX:
            source = _check_id(_MODULE_ID, driver.source, "socket or control id", "armFk_00_L_MOD.start")
            record = {"source": source}
            if driver.space.strip():
                record["space"] = _check_id(_MODULE_ID, driver.space, "space socket", "spine_00_M_MOD.end")
            if module_of(source) in {module_of(target) for target in clean_targets}:
                raise PoseSolverError(f"{source} is on a target's own module: a module cannot drive its own child plug.")
        else:
            if driver.space.strip():
                raise PoseSolverError("A float driver has no space.")
            record = {"source": _check_id(_CHANNEL_ID, driver.source, "control channel", "armFk_00_L_CTRL.rotateZ")}
        if record["source"] in seen:
            raise PoseSolverError(f"{record['source']} is a driver twice.")
        seen.append(record["source"])
        entries.append(record)
    entry: dict = {"name": name}
    if mode != MATRIX:
        entry["mode"] = mode
    entry["drivers"] = entries
    entry["targets"] = clean_targets
    return entry


def entry_text(entry: dict) -> str:
    """The entry as JSON text, ready to paste into a template's poseSolvers list."""
    return json.dumps(entry, indent=2)


def child_plug_ids(modules: Iterable[tuple[str, str]]) -> list[str]:
    """Target ids for (module name, module type) pairs, from CHILD_PLUGS_BY_MODULE_TYPE, sorted. A type it lacks gives none."""
    return sorted(f"{module}.{plug}" for module, module_type in modules for plug in CHILD_PLUGS_BY_MODULE_TYPE.get(module_type, ()))


class PoseSolverSession:
    """The solvers of a scene and the editing of one solver's poses.

    A view connects to `changed` (the solver list, the selected solver or a pose changed: read everything again),
    `selection_changed` (only the selected poses) and `weights_changed` (only the live weights moved), and calls `poll` on a timer while it shows, which also picks up
    an undo, a redo and an edit made outside the window.

    commands needs ls, objExists, setAttr, undoInfo and the RigModules commands above. active_namespace returns the
    active rig's namespace or None, and poses_folder returns where a namespace's rig keeps its pose files or ''.

    Undo (design): every edit is one undo chunk, holding the command and the re-show of the ghosts that follows it, so
    one Ctrl + Z takes both back. Save and the queries are not undoable and make no chunk.
    """

    def __init__(self, commands: Any, *, active_namespace: Callable[[], str | None] = lambda: None,
                 poses_folder: Callable[[str], str] = lambda namespace: "",
                 rig_choices: Callable[[str], RigChoices] = lambda namespace: RigChoices(),
                 create_solvers: Callable[..., list[str]] | None = None,
                 zero_rig: Callable[[str], int] | None = None) -> None:
        self.commands = commands
        self.active_namespace = active_namespace
        self.poses_folder = poses_folder
        self.rig_choices = rig_choices
        self._create_solvers = create_solvers or self._create_with_commands
        self._zero_rig = zero_rig
        self.created: CreatedSolver | None = None   # the last solver made here, until it is gone
        self.changed = bmaya.core.observable.Event()
        self.weights_changed = bmaya.core.observable.Event()
        self.selection_changed = bmaya.core.observable.Event()   # the selected poses changed, nothing else did
        self.nodes: list[str] = []            # every solver in the scene
        self.namespace = ""
        self.pinned = False                   # the user chose the namespace, so the active rig does not move it
        self.solver: SolverInfo | None = None
        self.selected: list[str] = []         # the selected pose names, the first is the one the detail shows
        self.ghosts_namespace: str | None = None   # the namespace whose ghosts this session shows
        self.refresh()

    # --- reading the scene

    @property
    def namespaces(self) -> list[str]:
        return sorted({split_node(node)[0] for node in self.nodes})

    def solvers_of(self, namespace: str) -> list[str]:
        return sorted(node for node in self.nodes if split_node(node)[0] == namespace)

    @property
    def pose(self) -> PoseInfo | None:
        """The pose the detail shows: the first selected one."""
        return self.solver.pose(self.selected[0]) if self.solver and self.selected else None

    def twin(self) -> str | None:
        """The selected solver's other-side solver when the scene has it, else None."""
        if self.solver is None:
            return None
        twin = twin_name(self.solver.node)
        return twin if twin in self.nodes else None

    def solver_infos(self) -> list[SolverInfo]:
        """The solvers of the current namespace, read one by one. A solver that cannot be read is skipped."""
        infos = []
        for node in self.solvers_of(self.namespace):
            try:
                infos.append(self._read(node))
            except RuntimeError:
                continue
        return infos

    def _read(self, node: str) -> SolverInfo:
        return parse_solver(node, self.commands.getRigPoseSolver(node))

    def refresh(self) -> None:
        """Reads the scene again: the solver list, the namespace, the selected solver and its poses. Emits changed."""
        self._scan()
        self.changed.emit()

    def _scan(self) -> SolverInfo | None:
        """Updates the state and returns the previous solver. Emits nothing."""
        previous = self.solver
        self.nodes = list(self.commands.ls(type=SOLVER_TYPE) or [])
        namespaces = self.namespaces
        if not (self.pinned and self.namespace in namespaces):
            active = self.active_namespace()
            if active in namespaces:
                self.namespace = active
            elif self.namespace not in namespaces:
                self.namespace = namespaces[0] if namespaces else ""
        wanted = previous.node if previous and previous.node in self.nodes and split_node(previous.node)[0] == self.namespace else None
        candidates = self.solvers_of(self.namespace)
        node = wanted or (candidates[0] if candidates else None)
        try:
            self.solver = self._read(node) if node else None
        except RuntimeError:
            self.solver = None
        names = {pose.name for pose in self.solver.poses} if self.solver else set()
        self.selected = [name for name in self.selected if name in names]
        if self.created is not None and self.created.node not in self.nodes:
            self.created = None   # undone, or the scene changed
        return previous

    def poll(self) -> None:
        """Called on a timer: reads the scene, and emits changed when the structure moved (an edit, an undo, a new
        scene) or weights_changed when only the weights did."""
        previous = self._scan()
        old = (previous.structure() if previous else None, tuple(sorted(self.nodes)))
        new = (self.solver.structure() if self.solver else None, tuple(sorted(self.nodes)))
        if old != new:
            self.changed.emit()
        elif previous and self.solver and self._weights(previous) != self._weights(self.solver):
            self.weights_changed.emit()

    @staticmethod
    def _weights(solver: SolverInfo) -> list[float]:
        return [round(pose.weight, WEIGHT_DECIMALS) for pose in solver.poses]

    # --- selection

    def select_namespace(self, namespace: str) -> None:
        """The user picks a namespace. Its ghosts follow if they were showing."""
        if namespace == self.namespace:
            return
        showing = self.ghosts_namespace is not None
        if showing:
            self.hide_ghosts()
        self.namespace = namespace
        self.pinned = True
        self.solver = None
        self.selected = []
        self._scan()
        if showing:
            self.show_ghosts()
        self.changed.emit()

    def follow_active_rig(self, *args) -> None:
        """The active rig changed: move to its namespace, unless it has no solvers."""
        self.pinned = False
        showing = self.ghosts_namespace is not None
        before = self.namespace
        self._scan()
        if showing and self.namespace != before:
            self.commands.hideRigPoseSolvers(namespace=before)
            self.ghosts_namespace = None
            self.show_ghosts()
        self.changed.emit()

    def select_solver(self, node: str) -> None:
        if node not in self.nodes:
            raise PoseSolverError(f"There is no pose solver {node}.")
        self.solver = self._read(node)
        self.selected = []
        self.changed.emit()

    def select_poses(self, names: Sequence[str]) -> None:
        """Selects poses by name, in order. A name the solver does not have is dropped."""
        known = {pose.name for pose in self.solver.poses} if self.solver else set()
        self.selected = [name for name in names if name in known]
        self.selection_changed.emit()

    # --- editing

    def _need_solver(self) -> SolverInfo:
        if self.solver is None:
            raise PoseSolverError("There is no pose solver selected.")
        return self.solver

    def _need_pose(self, name: str | None) -> PoseInfo:
        solver = self._need_solver()
        pose = solver.pose(name) if name else self.pose
        if pose is None:
            raise PoseSolverError(f"{solver.name} has no pose {name}." if name else "There is no pose selected.")
        return pose

    def _edit(self, label: str, action: Callable[[], Any], reselect: Callable[[Any], list[str]] | None = None) -> Any:
        """One undo step: the action, then the ghosts shown again, then the state read again."""
        self.commands.undoInfo(openChunk=True, chunkName=label)
        try:
            result = action()
            if self.ghosts_namespace is not None:
                self.commands.showRigPoseSolvers(namespace=self.ghosts_namespace)
                self.style_ghosts()
        finally:
            self.commands.undoInfo(closeChunk=True)
        self._scan()
        if reselect is not None:
            self.selected = [name for name in reselect(result) if self.solver and self.solver.pose(name)]
        self.changed.emit()
        return result

    def add_pose(self, name: str, combo: Sequence[str] = ()) -> str:
        """Adds a pose. With no combo it is an undefined slot (weight 0) that Capture fills in. With combo (2 to 4
        base poses of this solver) it is captured now, with the rig posed at the combination, because a combo needs
        a capture."""
        solver = self._need_solver()
        name = name.strip()
        if not name:
            raise PoseSolverError("Name the pose.")
        if solver.pose(name):
            raise PoseSolverError(f"{solver.name} already has a pose {name}.")
        flags: dict[str, Any] = {"pose": name}
        if combo:
            self._check_combo(solver, combo)
            flags.update(capture=True, combo=list(combo))
        return self._edit("Add pose", lambda: self.commands.setRigPose(solver.node, **flags) or name, lambda result: [result])

    def _check_combo(self, solver: SolverInfo, combo: Sequence[str]) -> None:
        if not MIN_COMBO_PARENTS <= len(combo) <= MAX_COMBO_PARENTS or len(set(combo)) != len(combo):
            raise PoseSolverError(f"A combo is {MIN_COMBO_PARENTS} to {MAX_COMBO_PARENTS} different base poses.")
        for parent in combo:
            if parent not in solver.base_poses:
                raise PoseSolverError(f"{parent} is not a base pose of {solver.name}: a combo is made of base poses.")

    def capture(self, name: str | None = None) -> str:
        """Captures the drivers (and the ghosts' fixups) into the pose, the selected one by default. A combo passes
        its parents again."""
        solver = self._need_solver()
        pose = self._need_pose(name)
        flags: dict[str, Any] = {"pose": pose.name, "capture": True}
        if pose.kind == COMBO:
            flags["combo"] = list(pose.combo)
        try:
            return self._edit("Capture pose", lambda: self.commands.setRigPose(solver.node, **flags) or pose.name, lambda result: [result])
        except RuntimeError as error:
            if "at rest" not in str(error) or isinstance(error, PoseSolverError):
                raise
            raise PoseSolverError(
                f"{pose.name}: every driver of {solver.name} is at rest, so there is no location to capture. Move or rotate a driver "
                f"({', '.join(solver.drivers)}) away from rest, not only the target: the target's own control or ghost is not a driver. "
                "A driver that is a socket moves only when its module moves it (a limb's first joint may not follow the swing: "
                "drive from the joint that does move).") from error

    def remove_pose(self, name: str | None = None) -> str:
        solver = self._need_solver()
        pose = self._need_pose(name)
        users = [other.name for other in solver.poses if pose.name in other.combo]
        if users:
            raise PoseSolverError(f"{pose.name} is a parent of {', '.join(users)}: remove the combo first.")
        self._edit("Remove pose", lambda: self.commands.removeRigPose(solver.node, pose=pose.name), lambda result: [])
        return pose.name

    def remove_poses(self, names: Sequence[str]) -> list[str]:
        """Removes several poses in one undo step, combos before the base poses they name."""
        solver = self._need_solver()
        names = [self._need_pose(name).name for name in names]
        order = sorted(names, key=lambda name: 0 if solver.pose(name).kind == COMBO else 1)
        outside = [other.name for other in solver.poses if other.name not in names and set(other.combo) & set(names)]
        if outside:
            raise PoseSolverError(f"{', '.join(outside)} use the poses to remove: remove them first.")

        def run() -> None:
            for name in order:
                self.commands.removeRigPose(solver.node, pose=name)
        self._edit("Remove poses", run, lambda result: [])
        return order

    def rename_pose(self, new_name: str, name: str | None = None) -> str:
        solver = self._need_solver()
        pose = self._need_pose(name)
        new_name = new_name.strip()
        if not new_name:
            raise PoseSolverError("Name the pose.")
        if new_name != pose.name and solver.pose(new_name):
            raise PoseSolverError(f"{solver.name} already has a pose {new_name}.")
        if new_name == pose.name:
            return new_name
        return self._edit("Rename pose", lambda: self.commands.renameRigPose(solver.node, pose=pose.name, name=new_name) or new_name,
                          lambda result: [result])

    def mirror_pose(self, name: str | None = None) -> str:
        """Copies the pose to the other side's solver, replacing a pose of that name there. The view shows the twin
        afterwards, so the result can be checked."""
        solver = self._need_solver()
        pose = self._need_pose(name)
        twin = self.twin()
        if twin is None:
            raise PoseSolverError(f"{solver.name} has no other-side solver in this scene.")
        self._edit("Mirror pose", lambda: self.commands.mirrorRigSolverPose(solver.node, pose=pose.name, toSolver=twin),
                   lambda result: [pose.name])
        return twin

    def check_entry(self, name: str, mode: str, drivers: Sequence[DriverSpec], targets: Sequence[str]) -> CheckReport:
        """A dry run of a new solver: the checks create_solver makes, then the ids against the rig's lists. Sends nothing to Maya and
        changes nothing. A name, id or conflict that would be refused is an error; an id the lists do not show is a note."""
        try:
            entry = self.build_entry(name, mode, drivers, targets)
        except PoseSolverError as error:
            return CheckReport(errors=(str(error),))
        namespace = self.create_namespace()
        choices = self.rig_choices(namespace) if namespace is not None else RigChoices()
        return CheckReport(notes=tuple(self._unlisted(entry, choices)))

    def check_solver(self) -> CheckReport:
        """The selected solver's drivers and targets against the rig's lists, and its status. Reads only."""
        solver = self._need_solver()
        errors = [f"status: {solver.status}"] if solver.has_problem else []
        choices = self.rig_choices(solver.namespace)
        entry = {"mode": solver.mode, "drivers": [{"source": driver} for driver in solver.drivers], "targets": list(solver.targets)}
        return CheckReport(errors=tuple(errors), notes=tuple(self._unlisted(entry, choices)))

    @staticmethod
    def _unlisted(entry: dict, choices: RigChoices) -> list[str]:
        """The ids of an entry the rig's pickers do not list. An empty list means the lists are empty or everything is in them."""
        notes = []
        float_mode = entry.get("mode") == FLOAT
        known = set(choices.channels if float_mode else choices.sockets)
        for driver in entry["drivers"]:
            if known and driver["source"] not in known:
                notes.append(f"{driver['source']} is not in this rig's {'control channels' if float_mode else 'sockets and controls'}.")
            space = driver.get("space")
            if space and choices.sockets and space not in choices.sockets:
                notes.append(f"{space} (measure relative to) is not in this rig's sockets and controls.")
        if choices.child_plugs:
            notes.extend(f"{target} is not a child plug this rig is known to have: the plugin may still accept it, or refuse it "
                         "at once for a plug with no control." for target in entry["targets"] if target not in choices.child_plugs)
        return notes

    def compatible_solvers(self) -> list[str]:
        """The other solvers of this namespace a pose can be copied to: the same mode and the same number of drivers and targets."""
        solver = self._need_solver()
        found = []
        for node in self.solvers_of(solver.namespace):
            if node == solver.node:
                continue
            try:
                other = self._read(node)
            except RuntimeError:
                continue
            if (other.mode, len(other.drivers), len(other.targets)) == (solver.mode, len(solver.drivers), len(solver.targets)):
                found.append(node)
        return found

    def mirror_poses(self, names: Sequence[str] | None = None, to: str | None = None) -> list[str]:
        """Copies poses (all of the solver's by default) to another solver, reflected across X, in one undo step: base poses first, so
        a combo finds its parents there. `to` is the other-side solver by default, else a compatible solver. Poses of the same name
        there are replaced. Returns the names copied; the view shows the target afterwards."""
        solver = self._need_solver()
        poses = [self._need_pose(name) for name in (names if names is not None else [pose.name for pose in solver.poses])]
        if not poses:
            raise PoseSolverError(f"{solver.name} has no poses to copy.")
        target = to or self.twin()
        if target is None:
            raise PoseSolverError(f"{solver.name} has no other-side solver in this scene: choose the solver to copy to.")
        if target == solver.node:
            raise PoseSolverError("Choose a different solver to copy to.")
        if target not in self.compatible_solvers():
            raise PoseSolverError(f"{split_node(target)[1]} does not have {solver.name}'s mode and number of drivers and targets.")
        ordered = [pose.name for pose in sorted(poses, key=lambda pose: pose.kind == COMBO)]
        chosen = set(ordered)
        missing = sorted({parent for pose in poses for parent in pose.combo} - chosen - set(self._read(target).base_poses))
        if missing:
            raise PoseSolverError(f"A combo needs its parents on {split_node(target)[1]}: also copy {', '.join(missing)}.")

        def run() -> None:
            for name in ordered:
                self.commands.mirrorRigSolverPose(solver.node, pose=name, toSolver=target)
        self._edit("Mirror poses", run, lambda result: [])
        self.select_solver(target)
        self.select_poses(ordered)
        return ordered

    def mirror_solver(self) -> list[str]:
        """Every pose of the selected solver to its other-side solver (mirror_poses with the defaults)."""
        return self.mirror_poses()

    def settings(self) -> SolverSettings:
        """The selected solver's kernel and radius, read from its node."""
        solver = self._need_solver()
        kernels = self._kernel_names(solver.node)
        index = int(self.commands.getAttr(f"{solver.node}.kernel"))
        kernel = kernels[index] if 0 <= index < len(kernels) else ""
        return SolverSettings(kernel, float(self.commands.getAttr(f"{solver.node}.radius")), tuple(kernels))

    def _kernel_names(self, node: str) -> list[str]:
        return (self.commands.attributeQuery("kernel", node=node, listEnum=True) or [""])[0].split(":")

    def set_settings(self, kernel: str, radius: float) -> SolverSettings:
        """Sets the selected solver's kernel and radius (0 is automatic) in one undo step. The scene's node only: the template's
        `kernel` and `radius` keys are what a rebuild reads, so change them there to keep it. Returns the new settings."""
        solver = self._need_solver()
        kernels = self._kernel_names(solver.node)
        if kernel not in kernels:
            raise PoseSolverError(f"The kernel is one of {', '.join(kernels)}, not {kernel!r}.")
        if not 0.0 <= radius <= MAX_RADIUS:
            raise PoseSolverError(f"The radius is 0 (automatic) to {MAX_RADIUS:g}, not {radius:g}.")

        def run() -> None:
            self.commands.setAttr(f"{solver.node}.kernel", kernels.index(kernel))
            self.commands.setAttr(f"{solver.node}.radius", radius)
        self._edit("Solver settings", run)
        return SolverSettings(kernel, float(radius), tuple(kernels))

    def go_to_pose(self, name: str | None = None) -> int:
        """Puts the rig's controls at the pose, from the `controlPose` stored with it, in one undo step. Returns how
        many channels it set.

        This is the one place the editor writes plugs: RigModules has no command that takes a pose's stored channels
        (`loadRigPose` reads a markup-keyed file, not this snapshot), so it sets the channels the snapshot names, on
        the controls of this solver's namespace. Nothing is keyed. A control or channel that is gone is skipped, and
        none found is an error.
        """
        solver = self._need_solver()
        pose = self._need_pose(name)
        if not pose.can_go_to:
            raise PoseSolverError(f"{pose.name} has no stored control pose: capture it with the rig posed first.")
        prefix = f"{solver.namespace}:" if solver.namespace else ""
        count = 0
        self.commands.undoInfo(openChunk=True, chunkName="Go to pose")
        try:
            for control, channels in pose.control_pose.items():
                for channel, value in channels.items():
                    plug = f"{prefix}{control}.{channel}"
                    if self.commands.objExists(plug):
                        self.commands.setAttr(plug, value)
                        count += 1
        finally:
            self.commands.undoInfo(closeChunk=True)
        if not count:
            raise PoseSolverError(f"None of the controls of {pose.name} are in the scene under '{solver.namespace}'.")
        self.poll()
        return count

    # --- files

    def default_folder(self) -> str:
        return self.poses_folder(self.namespace)

    def save(self, file: str) -> str:
        """Writes the solver's poses to file. Not undoable. Returns the path the command wrote."""
        solver = self._need_solver()
        return self.commands.saveRigSolverPoses(solver.node, file=file.replace("\\", "/")) or file

    def load(self, file: str) -> str:
        """Replaces the solver's poses with the file's, in one undo step. Returns 'ok' or 'idMismatch'."""
        solver = self._need_solver()
        return self._edit("Load poses", lambda: self.commands.loadRigSolverPoses(solver.node, file=file.replace("\\", "/")),
                          lambda result: [])

    # --- a new solver

    def _create_with_commands(self, solvers: list[dict], namespace: str, template_file: str | None = None) -> list[str]:
        kwargs = {"templateFile": template_file.replace("\\", "/")} if template_file else {}
        return list(self.commands.createRigPoseSolvers(solvers=json.dumps(solvers), namespace=namespace, **kwargs) or [])

    def create_namespace(self) -> str | None:
        """The rig a new solver goes on: the one the user picked, else the active rig, else the one shown. None when the
        scene has no rig."""
        if self.pinned and self.namespace in self.namespaces:
            return self.namespace
        active = self.active_namespace()
        return active if active is not None else (self.namespace if self.nodes else None)

    def taken_names(self) -> list[str]:
        """The names of the solvers of the rig a new one goes on, without namespace."""
        namespace = self.create_namespace()
        return [split_node(node)[1] for node in self.solvers_of(namespace)] if namespace is not None else []

    def taken_targets(self) -> list[str]:
        """The target ids of those solvers: a plug is the target of one solver at most."""
        namespace = self.create_namespace()
        targets: list[str] = []
        for node in self.solvers_of(namespace) if namespace is not None else ():
            try:
                targets.extend(self._read(node).targets)
            except RuntimeError:
                continue
        return targets

    def build_entry(self, name: str, mode: str, drivers: Sequence[DriverSpec], targets: Sequence[str]) -> dict:
        """The checked poseSolvers entry for these choices, against this rig's other solvers. Sends nothing."""
        if self.create_namespace() is None:
            raise PoseSolverError("There is no RigModules rig in the scene to put a solver on.")
        return build_solver_entry(name, mode, drivers, targets, self.taken_names(), self.taken_targets())

    def create_solver(self, name: str, mode: str, drivers: Sequence[DriverSpec], targets: Sequence[str]) -> CreatedSolver:
        """Makes the solver on the rig with createRigPoseSolvers (the same code path as Create Pose Solvers), selects it,
        and keeps its entry in `created`. It exists in the scene only: a rebuild from the template loses it, so the view
        offers the entry's text to paste into the template. Not written to any file."""
        entry = self.build_entry(name, mode, drivers, targets)
        namespace = self.create_namespace()
        nodes = self._edit("New solver", lambda: self._create_solvers([entry], namespace))
        if not nodes:
            raise PoseSolverError("createRigPoseSolvers returned no solver.")
        self.created = CreatedSolver(nodes[0], entry)
        if namespace != self.namespace and namespace in self.namespaces:
            self.select_namespace(namespace)
        self.select_solver(nodes[0])   # emits changed, so created is set first
        return self.created

    def create_from_file(self, file: str) -> list[str]:
        """Makes the solvers of a JSON file on the rig a new solver would go on: a template (an object with a `poseSolvers` list,
        which also gives the command its path, so a relative `poseFile` resolves from its asset) or a bare list of entries. The
        file is checked for a name the rig's solvers already have. One undo step. Returns the node names; the first is selected."""
        namespace = self.create_namespace()
        if namespace is None:
            raise PoseSolverError("There is no RigModules rig in the scene to put solvers on.")
        try:
            with open(file, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as error:
            raise PoseSolverError(f"{file} cannot be read as JSON: {error}") from error
        is_template = isinstance(data, dict) and isinstance(data.get("poseSolvers"), list)
        solvers = data["poseSolvers"] if is_template else data
        if not isinstance(solvers, list) or not solvers or not all(isinstance(entry, dict) for entry in solvers):
            raise PoseSolverError(f"{file} holds neither a list of pose solvers nor a template with a poseSolvers list.")
        taken = set(self.taken_names())
        for entry in solvers:
            if entry.get("name") in taken:
                raise PoseSolverError(f"There is already a solver named {entry['name']}.")
        nodes = self._edit("Create solvers", lambda: self._create_solvers(solvers, namespace, file if is_template else None))
        if nodes:
            if namespace != self.namespace and namespace in self.namespaces:
                self.select_namespace(namespace)
            self.select_solver(nodes[0])
        return list(nodes)

    # --- reports

    def report(self) -> str:
        """One line about the selected solver: mode, drivers, targets, status and each pose's live weight. For the log."""
        solver = self._need_solver()
        weights = ", ".join(f"{pose.name}={pose.weight:.3f}" for pose in solver.poses) or "no poses"
        return (f"{solver.name}: mode {solver.mode}, drivers {list(solver.drivers)}, targets {list(solver.targets)}, "
                f"status {solver.status or 'ok'}, weights: {weights}")

    def remap_nodes(self) -> list[str]:
        """The rigRemap nodes of the current namespace."""
        return sorted(node for node in self.commands.ls(type=REMAP_TYPE) or [] if split_node(node)[0] == self.namespace)

    def remap_report(self, node: str) -> str:
        """A remap's channels as the template's JSON, the ramp as sculpted now (getRigRemap)."""
        try:
            channels = json.loads(self.commands.getRigRemap(node))
        except ValueError as error:
            raise PoseSolverError(f"getRigRemap({node}) returned text that is not JSON.") from error
        return f"{split_node(node)[1]}: {json.dumps(channels)}"

    # --- zero

    def zero(self) -> int:
        """Puts every control of the rig whose solvers are shown back to rest (the Zero pose of the pose tools) in one undo step,
        and reads the scene again. Returns how many controls changed."""
        if self._zero_rig is None:
            raise PoseSolverError("This session has no way to zero a rig.")
        namespace = self.create_namespace()
        if namespace is None:
            raise PoseSolverError("There is no RigModules rig in the scene to zero.")
        count = self._zero_rig(namespace)
        self.poll()
        return count

    # --- the display

    @property
    def ghosts_visible(self) -> bool:
        return self.ghosts_namespace is not None

    def show_ghosts(self) -> list[str]:
        """Shows the ghosts and the pose display of the current namespace, or shows them again."""
        if not self.namespace:
            raise PoseSolverError("There is no rig namespace with pose solvers.")
        shown = self.commands.showRigPoseSolvers(namespace=self.namespace) or []
        self.ghosts_namespace = self.namespace
        self.style_ghosts()
        return list(shown)

    def style_ghosts(self) -> int:
        """Draws the shown ghosts as the Pivot shape at half opacity instead of RigModules' orange sphere, which shows no
        direction. Only the `shapeType` and `wireframeAlpha` attributes are set, on the ghosts (`*_ghost` control nodes of the
        namespace), and only when they differ, so a ghost the user changed again is kept after the next edit. Display only,
        and a failure is not an error of the edit. Returns how many ghosts it changed."""
        namespace = self.ghosts_namespace
        if namespace is None:
            return 0
        changed = 0
        try:
            for ghost in self.commands.ls(f"{namespace}:*_ghost" if namespace else "*_ghost", type=GHOST_TYPE) or []:
                names = (self.commands.attributeQuery("shapeType", node=ghost, listEnum=True) or [""])[0].split(":")
                if GHOST_SHAPE not in names:
                    continue
                index = names.index(GHOST_SHAPE)
                if self.commands.getAttr(f"{ghost}.shapeType") != index:
                    self.commands.setAttr(f"{ghost}.shapeType", index)
                    self.commands.setAttr(f"{ghost}.wireframeAlpha", GHOST_ALPHA)
                    self.commands.setAttr(f"{ghost}.filled", False)
                    changed += 1
        except RuntimeError:
            return changed
        return changed

    def hide_ghosts(self) -> None:
        if self.ghosts_namespace is None:
            return
        namespace, self.ghosts_namespace = self.ghosts_namespace, None
        try:
            self.commands.hideRigPoseSolvers(namespace=namespace)
        except RuntimeError:
            pass   # the scene is gone

    def close(self) -> None:
        """The window closed: the display is not part of the rig, so it goes."""
        self.hide_ghosts()
