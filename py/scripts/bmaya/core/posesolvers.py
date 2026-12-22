"""The pose solver editor's model: the solvers of a scene, their poses, and the commands that edit them (RigModules D98).

No Qt and no Maya import. `commands` is `maya.cmds` or anything with the calls named in `PoseSolverSession`, which is
how the tests run it, so this is plain Python. The window (bmaya.maya_ui.posesolvers) reads it and calls it, and
bmaya.maya.posesolvers makes the one that talks to Maya.

The session never touches a node plug: it reads `getRigPoseSolver` and `getRigPoseSolverCandidates`, edits with `setRigPose`
(a capture reads the targets' own controls, `fromControls`), `removeRigPose`, `renameRigPose`, `mirrorRigSolverPose` and
`loadRigSolverPoses`, writes with `saveRigSolverPoses`, and shows and hides the authoring display with `showRigPoseSolvers` and
`hideRigPoseSolvers`. The one exception is Go to pose, which writes
the channels a pose stored in its `controlPose` (documented on the method).
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
from collections.abc import Callable, Iterable, Sequence
from typing import Any

import bmaya.core.asset.posefiles
import bmaya.core.log
import bmaya.core.observable
from bmaya.core.nodenames import split_node
from bmaya.core.asset.posefiles import SolverFile
from bmaya.core.util.paths import forward_slashes

SOLVER_TYPE = "rigPoseSolver"
GHOST_TYPE = "rigControlNode"
GHOST_SHAPE, GHOST_ALPHA = "Pivot", 0.5
MAX_RADIUS = 1.0e6   # the node attribute's limit; 0 is automatic   # a ghost is drawn as a Pivot (three flat double arrows, one per axis: it shows direction), at half opacity
REMAP_TYPE = "rigRemap"
WEIGHT_DECIMALS = 2   # a weight shows with this many decimals, so a smaller move is not a change
BASE, COMBO, UNDEFINED = "base", "combo", "undefined"
MIN_COMBO_PARENTS, MAX_COMBO_PARENTS = 2, 4
SAVED, LOAD_OK, LOAD_ID_MISMATCH = "saved", "ok", "idMismatch"


class PoseSolverError(RuntimeError):
    """A refusal that changes nothing: no solver, no pose, a name that is taken, a combo of the wrong size."""


def twin_name(node: str) -> str | None:
    """The node name of the other side's solver, found by the side token of its name (_L_ or _R_), or None for a
    solver with no side (Center). The twin may not exist: ask the scene."""
    namespace, name = split_node(node)
    twin = bmaya.core.asset.posefiles.twin_name(name)
    if twin is None:
        return None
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
    driver_specs: tuple[DriverSpec, ...] = ()   # the drivers with their spaces and weights, as an edit starts from them
    stored_poses: tuple[dict, ...] = dataclasses.field(default=(), compare=False, repr=False)   # the poses as getRigPoseSolver stores them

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
        return (self.node, self.mode, self.status, self.drivers, self.targets, self.driver_specs,
                tuple((pose.name, pose.kind, pose.combo, json.dumps([pose.drivers, pose.fixups, pose.control_pose], sort_keys=True))
                      for pose in self.poses))


def parse_solver(node: str, text: str) -> SolverInfo:
    """Reads getRigPoseSolver's JSON. Raises PoseSolverError for text that is not a solver's state, or has a pose or a driver
    that is not shaped as one."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as error:
        raise PoseSolverError(f"{node}: getRigPoseSolver returned text that is not JSON.") from error
    if not isinstance(data, dict):
        raise PoseSolverError(f"{node}: getRigPoseSolver did not return an object.")
    try:
        return _parse_state(node, data)
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise PoseSolverError(f"{node}: getRigPoseSolver returned a state that is not a solver's ({type(error).__name__}: {error}).") from error


def _parse_state(node: str, data: dict) -> SolverInfo:
    weights = data.get("weights") or {}
    stored = data.get("poses") or {}
    entries = stored.get("poses", []) if isinstance(stored, dict) else stored   # a payload that is the list itself is read too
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
    drivers = tuple(_id_of(entry) for entry in data.get("drivers") or ())
    specs = {str(entry.get("source")): entry for entry in data.get("driverSpecs") or () if isinstance(entry, dict)}
    driver_specs = tuple(DriverSpec(driver, str(specs.get(driver, {}).get("space") or ""), float(specs.get(driver, {}).get("weight", 1.0)))
                         for driver in drivers)
    return SolverInfo(node=node, mode=str(data.get("mode", "")), status=str(data.get("status") or ""), drivers=drivers,
                      targets=tuple(_id_of(entry) for entry in data.get("targets") or ()), poses=tuple(poses), driver_specs=driver_specs,
                      stored_poses=tuple(entries))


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

@dataclasses.dataclass(frozen=True)
class DriverSpec:
    """One driver of a new solver. In matrix mode source is a socket or control id `module.name` and space an optional
    `module.name` whose frame the motion is measured in. In float mode source is `control.channel` and space is empty."""

    source: str
    space: str = ""
    weight: float = 1.0   # scales this driver's share of a pose distance; 1 is left out of the entry


@dataclasses.dataclass(frozen=True)
class TargetCandidate:
    """A child plug a fixup can sit on, as getRigPoseSolverCandidates reports it: id `module.plug`, the plug's control (with its
    namespace), the solver that corrects it already ('' for none), the drivers asked about (and their spaces) that already depend
    on it or sit on its module (a fixup there would make a dependency cycle) and, in words, why."""

    id: str
    control: str = ""
    solver: str = ""
    loops_with: tuple[str, ...] = ()
    reason: str = ""


@dataclasses.dataclass(frozen=True)
class RigChoices:
    """What the New Solver pickers offer, read from the active rig: socket ids (matrix drivers and spaces), the target candidates
    (child plugs that have a control) and control channel ids (float drivers), each id `thing.name` with no namespace, as a
    template writes them. `targets` comes from the session (`choices`), not from the rig reader."""

    sockets: tuple[str, ...] = ()
    targets: tuple[TargetCandidate, ...] = ()
    channels: tuple[str, ...] = ()

    @property
    def child_plugs(self) -> tuple[str, ...]:
        """Every target candidate's id."""
        return tuple(target.id for target in self.targets)

    @property
    def free_plugs(self) -> tuple[str, ...]:
        """The candidates no solver corrects yet: the ones a new solver can take."""
        return tuple(target.id for target in self.targets if not target.solver)

    @property
    def taken_plugs(self) -> dict[str, str]:
        """Candidate id to the solver that has it, for the ones a solver has."""
        return {target.id: target.solver for target in self.targets if target.solver}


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
        if not driver.weight > 0:
            raise PoseSolverError(f"The weight of {record['source']} must be above 0.")
        if driver.weight != 1.0:
            record["weight"] = driver.weight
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


# ---- the solver list kept beside a pose file ------------------------------------------------------------------
# A pose file holds poses and the ids they name, not the solver (its name, mode, spaces, kernel). So a new scene and a rebuild
# have nothing to load the poses into. Saving poses also writes `<name>.rigsolver.json` beside them: a bare list of one
# poseSolvers entry, which Create Solvers from File reads. The rig template is never written.

POSE_SUFFIX = ".rigposes.json"
SIDECAR_SUFFIX = ".rigsolver.json"


def sidecar_path(pose_file: str) -> str:
    """The solver list that goes with a pose file: `poses/a.rigposes.json` -> `poses/a.rigsolver.json`."""
    stem = pose_file[:-len(POSE_SUFFIX)] if pose_file.lower().endswith(POSE_SUFFIX) else os.path.splitext(pose_file)[0]
    return stem + SIDECAR_SUFFIX


def solver_entry(info: SolverInfo, kernel: str = "", radius: float = 0.0) -> dict:
    """The `poseSolvers` entry that would build this solver again: name, mode (float only), drivers with their space and weight,
    targets, and the kernel and radius when they are set. No poseFile and no mirror: the entry is for createRigPoseSolvers."""
    entry: dict = {"name": info.name}
    if info.mode and info.mode != MATRIX:
        entry["mode"] = info.mode
    drivers = []
    for spec in info.driver_specs or tuple(DriverSpec(driver) for driver in info.drivers):
        record = {"source": spec.source}
        if spec.space:
            record["space"] = spec.space
        if spec.weight != 1.0:
            record["weight"] = spec.weight
        drivers.append(record)
    entry["drivers"] = drivers
    entry["targets"] = list(info.targets)
    if kernel:
        entry["kernel"] = kernel
    if radius:
        entry["radius"] = radius
    return entry


def write_sidecar(pose_file: str, entry: dict) -> str:
    """Writes the solver list beside pose_file (a list of the one entry) and returns its path."""
    path = sidecar_path(pose_file)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump([entry], handle, indent=2)
        handle.write("\n")
    return path


def _kernel_names(commands: Any, node: str) -> list[str]:
    return (commands.attributeQuery("kernel", node=node, listEnum=True) or [""])[0].split(":")


def read_settings(commands: Any, node: str) -> SolverSettings:
    """The kernel and radius of a solver node, read from it."""
    kernels = _kernel_names(commands, node)
    index = int(commands.getAttr(f"{node}.kernel"))
    kernel = kernels[index] if 0 <= index < len(kernels) else ""
    return SolverSettings(kernel, float(commands.getAttr(f"{node}.radius")), tuple(kernels))


def save_solver_list(commands: Any, node: str, pose_file: str) -> str | None:
    """Writes the definition of the solver `node` beside its pose file (the one writer, for the Pose Solvers window and the
    asset's pose files handler), so a new scene can build the solver again with Create Solvers from File. Returns the path. A
    solver that cannot be read, or a folder that cannot be written, leaves the poses saved: it logs a warning and returns None."""
    try:
        info = parse_solver(node, commands.getRigPoseSolver(node))
        settings = read_settings(commands, node)
        return write_sidecar(pose_file, solver_entry(info, settings.kernel, settings.radius))
    except (OSError, RuntimeError, PoseSolverError) as error:
        bmaya.core.log.warning(f"The poses of {node} are saved, but its solver list was not: {error}")
        return None


def read_json(file: str) -> object:
    """The parsed JSON of a file. Raises PoseSolverError when it cannot be read or parsed."""
    try:
        with open(file, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as error:
        raise PoseSolverError(f"{file} cannot be read as JSON: {error}") from error


def solver_entries(data: object, file: str) -> tuple[list[dict], bool]:
    """The poseSolvers entries in the parsed JSON of file, and whether it is a template (an object with a `poseSolvers` list) as
    opposed to a bare list of entries. Raises PoseSolverError when it holds neither."""
    is_template = isinstance(data, dict) and isinstance(data.get("poseSolvers"), list)
    solvers = data["poseSolvers"] if is_template else data
    if not isinstance(solvers, list) or not solvers or not all(isinstance(entry, dict) for entry in solvers):
        raise PoseSolverError(f"{file} holds neither a list of pose solvers nor a template with a poseSolvers list.")
    return solvers, is_template


def is_pose_file(data: object) -> bool:
    """Whether parsed JSON is a pose file (an object with a `poses` list), which is not a list of solvers."""
    return isinstance(data, dict) and isinstance(data.get("poses"), list) and not isinstance(data.get("poseSolvers"), list)


def pose_file_message(file: str, data: dict) -> str:
    """What to tell a user who gave a pose file where a solver list is wanted, in plain words."""
    drivers: set[str] = set()
    targets: set[str] = set()
    for pose in data["poses"]:
        if isinstance(pose, dict):
            drivers.update(pose.get("drivers") or {})
            targets.update(pose.get("fixups") or {})
    ids = ""
    if drivers or targets:
        ids = f" Its poses name the drivers {', '.join(sorted(drivers)) or 'none'} and the targets {', '.join(sorted(targets)) or 'none'}."
    return (f"{os.path.basename(file)} is a pose file: it holds poses, not the solver they belong to.{ids} "
            "Create the solver first (New Solver, a solver list, or a poseSolvers entry in the rig's template), "
            "then Tools > Load Poses From... puts the poses in it.")


def parse_candidates(text: str) -> tuple[tuple[TargetCandidate, ...], tuple[str, ...] | None]:
    """Reads getRigPoseSolverCandidates' JSON: (targets, drivers). drivers is None when the query had no `target` (the key is
    absent). Raises PoseSolverError for text that is not that."""
    try:
        data = json.loads(text)
        targets = tuple(TargetCandidate(str(entry["id"]), str(entry.get("control") or ""), str(entry.get("solver") or ""),
                                        tuple(str(driver) for driver in entry.get("loopsWith") or ()), str(entry.get("reason") or ""))
                        for entry in data["targets"])
        drivers = tuple(str(driver) for driver in data["drivers"]) if "drivers" in data else None
    except (TypeError, ValueError, KeyError, AttributeError) as error:
        raise PoseSolverError("getRigPoseSolverCandidates returned text that is not a candidate list.") from error
    return targets, drivers


def parse_blocked(text: str) -> dict[str, str]:
    """The drivers getRigPoseSolverCandidates left out for the targets asked about, as driver id to why: each depends on a target's
    plug or sits on its module. Empty when the query had no `target`, or the plugin predates the key."""
    try:
        return {str(entry["id"]): str(entry.get("reason") or "") for entry in json.loads(text).get("blockedDrivers") or ()}
    except (TypeError, ValueError, KeyError, AttributeError) as error:
        raise PoseSolverError("getRigPoseSolverCandidates returned text that is not a candidate list.") from error


@dataclasses.dataclass(frozen=True)
class EditResult:
    """What editRigPoseSolver did to the poses: the base poses to capture again (their drivers are not the ones they were made
    with), the ids no pose names any more, and its warnings."""

    name: str
    warnings: tuple[str, ...] = ()
    recapture: tuple[str, ...] = ()
    dropped_drivers: tuple[str, ...] = ()
    dropped_targets: tuple[str, ...] = ()

    @property
    def text(self) -> str:
        parts = []
        if self.recapture:
            parts.append(f"capture again: {', '.join(self.recapture)}")
        if self.dropped_drivers:
            parts.append(f"dropped from the poses: {', '.join(self.dropped_drivers)}")
        if self.dropped_targets:
            parts.append(f"fixups dropped: {', '.join(self.dropped_targets)}")
        return f"Edited {self.name}" + (" (" + "; ".join(parts) + ")" if parts else "") + ". It is in this scene only: copy its template entry to keep it."


def parse_edit_result(text: str) -> EditResult:
    """Reads editRigPoseSolver's JSON. Raises PoseSolverError for text that is not that."""
    try:
        data = json.loads(text)
        return EditResult(str(data["name"]), tuple(data.get("warnings") or ()), tuple(data.get("recapture") or ()),
                          tuple(data.get("droppedDrivers") or ()), tuple(data.get("droppedTargets") or ()))
    except (TypeError, ValueError, KeyError, AttributeError) as error:
        raise PoseSolverError("editRigPoseSolver returned text that is not an edit report.") from error


class PoseSolverSession:
    """The solvers of a scene and the editing of one solver's poses.

    A view connects to `changed` (the solver list, the selected solver or a pose changed: read everything again),
    `selection_changed` (only the selected poses) and `weights_changed` (only the live weights moved), and calls `poll` on a timer while it shows, which also picks up
    an undo, a redo and an edit made outside the window.

    commands needs ls, objExists, setAttr, select, undoInfo and the RigModules commands above. active_namespace returns the
    active rig's namespace or None, and poses_folder returns where a namespace's rig keeps its pose files or ''.

    Undo (design): every edit is one undo chunk, holding the command and the re-show of the ghosts that follows it, so
    one Ctrl + Z takes both back. Save and the queries are not undoable and make no chunk.
    """

    def __init__(self, commands: Any, *, active_namespace: Callable[[], str | None] = lambda: None,
                 poses_folder: Callable[[str], str] = lambda namespace: "",
                 rig_choices: Callable[[str], RigChoices] = lambda namespace: RigChoices(),
                 create_solvers: Callable[..., list[str]] | None = None,
                 zero_rig: Callable[[str], int] | None = None,
                 asset_file: Callable[[str], SolverFile | None] = lambda node: None,
                 save_to_asset: Callable[[str], str] | None = None) -> None:
        self.commands = commands
        self._asset_file = asset_file
        self._save_to_asset = save_to_asset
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
        self.skipped_plugs = 0                # the channels the last go_to_pose could not set (locked or driven)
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
        namespace = split_node(node)[0]
        if namespace != self.namespace:
            self.select_namespace(namespace)   # pins it, so the next scan does not snap back to the old one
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
        """One undo step: the action, then the ghosts shown again, then the state read again. The action has been done
        when the ghosts cannot be shown again, so the state is read and changed is emitted before that error is raised."""
        self.commands.undoInfo(openChunk=True, chunkName=label)
        ghost_error: RuntimeError | None = None
        try:
            result = action()
            if self.ghosts_namespace is not None:
                try:
                    self.commands.showRigPoseSolvers(namespace=self.ghosts_namespace)
                    self.style_ghosts()
                except RuntimeError as error:
                    ghost_error = error
        finally:
            self.commands.undoInfo(closeChunk=True)
        self._scan()
        if reselect is not None:
            self.selected = [name for name in reselect(result) if self.solver and self.solver.pose(name)]
        self.changed.emit()
        if ghost_error is not None:
            raise ghost_error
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
            flags.update(capture=True, combo=list(combo), fromControls=True)
        return self._edit("Add pose", lambda: self.commands.setRigPose(solver.node, **flags) or name, lambda result: [result])

    def _check_combo(self, solver: SolverInfo, combo: Sequence[str]) -> None:
        if not MIN_COMBO_PARENTS <= len(combo) <= MAX_COMBO_PARENTS or len(set(combo)) != len(combo):
            raise PoseSolverError(f"A combo is {MIN_COMBO_PARENTS} to {MAX_COMBO_PARENTS} different base poses.")
        for parent in combo:
            if parent not in solver.base_poses:
                raise PoseSolverError(f"{parent} is not a base pose of {solver.name}: a combo is made of base poses.")

    def capture(self, name: str | None = None) -> str:
        """Captures the drivers, and the fixups read from the targets' own controls (`fromControls`: the animator poses a
        control, the capture takes its offset and puts the control back to rest in the same undo step), into the pose, the
        selected one by default. A ghost that was moved and a control at rest still count (RigModules reads both); a target
        with its ghost and its control both moved, or a moved control with a locked, keyed or driven channel, is refused and
        nothing changes. A combo passes its parents again."""
        solver = self._need_solver()
        pose = self._need_pose(name)
        flags: dict[str, Any] = {"pose": pose.name, "capture": True, "fromControls": True}
        if pose.kind == COMBO:
            flags["combo"] = list(pose.combo)
        try:
            return self._edit("Capture pose", lambda: self.commands.setRigPose(solver.node, **flags) or pose.name, lambda result: [result])
        except RuntimeError as error:
            if isinstance(error, PoseSolverError):
                raise
            text = str(error).strip()
            if "control and its ghost are moved" in text:
                raise PoseSolverError(
                    f"{pose.name}: a target's control and its ghost are both moved, and the capture cannot tell which one you mean. "
                    f"Put one back: set the ghost's channels to 0 (or hide the ghosts), or put the control back to rest. ({text})") from error
            if "locked, keyed or driven" in text:
                raise PoseSolverError(
                    f"{pose.name}: a moved control has a channel that is locked, keyed or driven, so the capture could not put it back "
                    "to rest. Unkey or unlock that channel (or break what drives it) and capture again, or put the control back to rest "
                    f"and move the target's ghost instead (Ghosts on). ({text})") from error
            if "at rest" not in text:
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
        """A dry run of a new solver: the checks create_solver makes (including RigModules' candidates, asked now: a target with no
        control, a dependency cycle), then the ids against the rig's lists. Creates nothing and changes nothing. What would be
        refused is an error; an id the lists do not show is a note."""
        try:
            entry = self.build_entry(name, mode, drivers, targets)
        except PoseSolverError as error:
            return CheckReport(errors=(str(error),))
        namespace = self.create_namespace()
        return CheckReport(notes=tuple(self._unlisted(entry, self.choices(namespace))))

    def check_solver(self) -> CheckReport:
        """The selected solver's drivers and targets against the rig's lists, and its status. Reads only."""
        solver = self._need_solver()
        errors = [f"status: {solver.status}"] if solver.has_problem else []
        choices = self.choices(solver.namespace)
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
        return notes

    # --- candidates (getRigPoseSolverCandidates)

    def _candidate_flags(self, namespace: str | None, drivers: Sequence[str], targets: Sequence[str], spaces: Sequence[str],
                         solver: str, mode: str) -> dict[str, Any]:
        flags: dict[str, Any] = {"namespace": self.namespace if namespace is None else namespace}
        if drivers:
            flags["driver"] = list(drivers)
        if spaces:
            flags["space"] = list(spaces)
        if targets:
            flags["target"] = list(targets)
        if solver:
            flags["solver"] = solver
        if mode:
            flags["mode"] = mode
        return flags

    def candidates(self, namespace: str | None = None, drivers: Sequence[str] = (), targets: Sequence[str] = (),
                   spaces: Sequence[str] = (), solver: str = "", mode: str = ""
                   ) -> tuple[tuple[TargetCandidate, ...], tuple[str, ...] | None]:
        """What a pose solver can be built on in a rig, from RigModules: (the child plugs that have a control, each with the solver
        that corrects it and which of `drivers` and `spaces` already depend on it or sit on its module; the matrix drivers that
        depend on none of `targets` and are not on their modules, or None when no targets were given). `solver` is a solver being
        edited: its own targets do not count as taken. `mode` is "float" to read `drivers` as control channels. Ids have no
        namespace. Reads only. Raises RuntimeError (the command's) when the plugin refuses."""
        return parse_candidates(self.commands.getRigPoseSolverCandidates(
            **self._candidate_flags(namespace, drivers, targets, spaces, solver, mode)))

    def blocked_drivers(self, targets: Sequence[str], namespace: str | None = None) -> dict[str, str]:
        """The matrix drivers these targets rule out, as driver id to the reason (a dependency cycle). Empty when there are no
        targets or the query failed, which means "nothing is known to be blocked"."""
        if not targets:
            return {}
        try:
            return parse_blocked(self.commands.getRigPoseSolverCandidates(
                **self._candidate_flags(self.create_namespace() if namespace is None else namespace, (), targets, (), "", "")))
        except RuntimeError:
            return {}

    def choices(self, namespace: str | None) -> RigChoices:
        """The New Solver pickers' lists: the rig reader's sockets and channels, and the targets RigModules says have a control.
        A rig the query cannot read gives no targets."""
        if namespace is None:
            return RigChoices()
        choices = self.rig_choices(namespace)
        try:
            targets, _ = self.candidates(namespace)
        except RuntimeError:
            return choices
        return dataclasses.replace(choices, targets=targets)

    def driver_candidates(self, targets: Sequence[str], namespace: str | None = None) -> tuple[str, ...] | None:
        """The matrix driver ids that would not make a dependency cycle with these targets (none depends on their plugs, none is on
        their modules), or None when there are no targets or the query failed, which means "do not filter"."""
        if not targets:
            return None
        try:
            return self.candidates(self.create_namespace() if namespace is None else namespace, targets=targets)[1]
        except RuntimeError:
            return None

    def _candidate_problems(self, entry: dict) -> list[str]:
        """What RigModules would refuse about an entry's targets, asked now: a target with no control, and a matrix driver that already
        depends on a target's plug (a dependency cycle). Empty when the query fails or the scene has no rig: createRigPoseSolvers
        has the last word."""
        namespace = self.create_namespace()
        if namespace is None:
            return []
        return self._problems_of(namespace, entry["targets"], entry["drivers"], entry.get("mode") or MATRIX)

    def _problems_of(self, namespace: str, targets: Sequence[str], drivers: Sequence[dict], mode: str, solver: str = "") -> list[str]:
        """The refusals of _candidate_problems for these targets and drivers (dicts with `source` and maybe `space`), the spaces
        counted too. `solver` is the solver being edited: its own targets are not taken."""
        try:
            found, _ = self.candidates(namespace, drivers=[driver["source"] for driver in drivers],
                                       spaces=[driver["space"] for driver in drivers if driver.get("space")], solver=solver,
                                       mode=FLOAT if mode == FLOAT else "")
        except RuntimeError:
            return []
        by_id = {candidate.id: candidate for candidate in found}
        problems = []
        for target in targets:
            candidate = by_id.get(target)
            if candidate is None:
                problems.append(f"{target} has no control, or is not a child plug of this rig: a fixup is read from the target's control, "
                                "so pick a plug the list offers.")
            elif candidate.loops_with:
                problems.append(candidate.reason or f"{', '.join(candidate.loops_with)} already depends on {target}, so a fixup there would "
                                "make a dependency cycle. Drive from a part that does not follow this target, or pick another target.")
        return problems

    def select_target_controls(self) -> list[str]:
        """Selects the controls of the selected solver's targets, to pose them. Returns their names."""
        solver = self._need_solver()
        found, _ = self.candidates(solver.namespace)
        controls = [target.control for target in found if target.id in solver.targets and target.control]
        if not controls:
            raise PoseSolverError(f"{solver.name} has no target with a control in this scene.")
        self.commands.select(controls, replace=True)
        return controls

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
        return read_settings(self.commands, self._need_solver().node)

    def set_settings(self, kernel: str, radius: float) -> SolverSettings:
        """Sets the selected solver's kernel and radius (0 is automatic) in one undo step. The scene's node only: the template's
        `kernel` and `radius` keys are what a rebuild reads, so change them there to keep it. Returns the new settings."""
        solver = self._need_solver()
        kernels = _kernel_names(self.commands, solver.node)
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
        none found is an error. A channel that cannot be set (locked or driven) is skipped and counted in `skipped_plugs`,
        which the caller says; all of them skipped is an error.
        """
        solver = self._need_solver()
        pose = self._need_pose(name)
        if not pose.can_go_to:
            raise PoseSolverError(f"{pose.name} has no stored control pose: capture it with the rig posed first.")
        prefix = f"{solver.namespace}:" if solver.namespace else ""
        count = 0
        self.skipped_plugs = 0
        self.commands.undoInfo(openChunk=True, chunkName="Go to pose")
        try:
            for control, channels in pose.control_pose.items():
                for channel, value in channels.items():
                    plug = f"{prefix}{control}.{channel}"
                    if self.commands.objExists(plug):
                        try:
                            self.commands.setAttr(plug, value)
                        except RuntimeError:   # locked, or fed by a connection
                            self.skipped_plugs += 1
                            continue
                        count += 1
        finally:
            self.commands.undoInfo(closeChunk=True)
        if not count and self.skipped_plugs:
            raise PoseSolverError(f"None of the {self.skipped_plugs} channels of {pose.name} could be set: they are locked or driven.")
        if not count:
            raise PoseSolverError(f"None of the controls of {pose.name} are in the scene under '{solver.namespace}'.")
        self.poll()
        return count

    # --- files

    def default_folder(self) -> str:
        return self.poses_folder(self.namespace)

    def asset_file(self) -> SolverFile | None:
        """The selected solver's pose file in its asset and how it stands (bmaya.core.asset.posefiles), or None when no solver
        is selected or its rig was not built from an asset. Read on each call: the files are not watched."""
        solver = self.solver
        return self._asset_file(solver.node) if solver is not None else None

    def save_to_asset(self) -> str:
        """Writes the selected solver's poses to its file in the asset: the template's poseFile, else poses/<name>.rigposes.json.
        A local version of the poses folder is kept. Not undoable. Returns the path. A solver the template mirrors is the other
        side's copy and has no file of its own."""
        solver = self._need_solver()
        file = self.asset_file()
        if file is None or self._save_to_asset is None:
            raise PoseSolverError("This rig was not built from an asset, so it has no poses folder. Save Poses As... writes anywhere.")
        if not file.writes:
            raise PoseSolverError(f"{solver.name} is the template's mirror of its other side and uses that side's file ({file.relative}). "
                                  "Save the other side's solver.")
        return self._save_to_asset(solver.node)

    def load_from_asset(self) -> str:
        """Replaces the selected solver's poses with its asset file's, in one undo step. Returns 'ok' or 'idMismatch'."""
        file = self.asset_file()
        if file is None:
            raise PoseSolverError("This rig was not built from an asset, so it has no poses folder. Load Poses From... reads any file.")
        if not file.loads:
            raise PoseSolverError(f"There is no pose file to load: {file.relative} is {bmaya.core.asset.posefiles.STATE_TEXT[file.state]}.")
        return self.load(file.path)

    def created_text(self) -> str:
        """The template entry of the solver made here, as JSON. With a pose file in the asset it also names it as `poseFile`, from
        the asset folder, so pasting it into the template makes a rebuild read the poses. The template is not written."""
        created = self.created
        if created is None:
            raise PoseSolverError("No solver was made in this window.")
        entry = dict(created.entry)
        file = self.asset_file() if self.solver is not None and self.solver.node == created.node else None
        if file is not None and file.loads and file.writes and "poseFile" not in entry:
            entry["poseFile"] = file.relative
        return entry_text(entry)

    def save(self, file: str) -> str:
        """Writes the solver's poses to file. Not undoable. Returns the path the command wrote."""
        solver = self._need_solver()
        saved = self.commands.saveRigSolverPoses(solver.node, file=forward_slashes(file)) or file
        self.write_solver_list(saved)
        return saved

    def write_solver_list(self, pose_file: str) -> str | None:
        """Writes the selected solver's definition beside its pose file (`<name>.rigsolver.json`), so a new scene can build the
        solver again with Create Solvers from File. A solver that can't be read leaves the poses saved and writes nothing."""
        solver = self.solver
        return save_solver_list(self.commands, solver.node, pose_file) if solver is not None else None

    def load(self, file: str) -> str:
        """Replaces the solver's poses with the file's, in one undo step. Returns 'ok' or 'idMismatch'."""
        solver = self._need_solver()
        return self._edit("Load poses", lambda: self.commands.loadRigSolverPoses(solver.node, file=forward_slashes(file)),
                          lambda result: [])

    # --- a new solver

    def _create_with_commands(self, solvers: list[dict], namespace: str, template_file: str | None = None) -> list[str]:
        kwargs = {"templateFile": forward_slashes(template_file)} if template_file else {}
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
        """The checked poseSolvers entry for these choices, against this rig's other solvers and RigModules' candidates (a target
        with no control, a dependency cycle). Creates nothing."""
        if self.create_namespace() is None:
            raise PoseSolverError("There is no RigModules rig in the scene to put a solver on.")
        entry = build_solver_entry(name, mode, drivers, targets, self.taken_names(), self.taken_targets())
        problems = self._candidate_problems(entry)
        if problems:
            raise PoseSolverError("\n".join(problems))
        return entry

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
        data = read_json(file)
        if is_pose_file(data):
            beside = sidecar_path(file)
            if not os.path.exists(beside):
                raise PoseSolverError(pose_file_message(file, data))
            file = beside   # saved poses leave their solver beside them: build from that, then the poses load into it
            data = read_json(file)
        solvers, is_template = solver_entries(data, file)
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

    # --- taking a solver apart and changing it (deleteRigPoseSolver, editRigPoseSolver)

    def taken_targets_except(self, node: str) -> list[str]:
        """The target ids of the solvers of the namespace but one: what an edit of that one may not take."""
        targets: list[str] = []
        for other in self.solvers_of(split_node(node)[0]):
            if other == node:
                continue
            try:
                targets.extend(self._read(other).targets)
            except RuntimeError:
                continue
        return targets

    def delete_solver(self) -> list[str]:
        """Deletes the selected solver with its fixups, ghosts and display (deleteRigPoseSolver), putting each corrected plug back on
        what fed it. The scene only: a rebuild from the template brings the solver back. One undo step. Returns the deleted nodes."""
        solver = self._need_solver()
        names = self._edit("Delete solver", lambda: list(self.commands.deleteRigPoseSolver(solver.node) or []))
        if self.created is not None and self.created.node == solver.node:
            self.created = None
        return names

    def edit_choices(self) -> RigChoices:
        """The pickers' lists for editing the selected solver: like `choices`, but its own targets are free (not marked as taken)."""
        solver = self._need_solver()
        choices = self.choices(solver.namespace)
        try:
            targets, _ = self.candidates(solver.namespace, solver=solver.node)
        except RuntimeError:
            return choices
        return dataclasses.replace(choices, targets=targets)

    def _edit_entry(self, drivers: Sequence[DriverSpec] | None, targets: Sequence[str] | None) -> dict:
        solver = self._need_solver()
        drivers = list(solver.driver_specs) if drivers is None else list(drivers)
        targets = list(solver.targets) if targets is None else list(targets)
        entry = build_solver_entry(solver.name, solver.mode, drivers, targets, (), self.taken_targets_except(solver.node))
        problems = self._problems_of(solver.namespace, entry["targets"], entry["drivers"], solver.mode, solver.node)
        if problems:
            raise PoseSolverError("\n".join(problems))
        return entry

    def check_edit(self, drivers: Sequence[DriverSpec], targets: Sequence[str]) -> CheckReport:
        """A dry run of an edit: what edit_solver would refuse before it asks the plugin (a repeat, a target another solver has, a
        dependency cycle), then the ids against the rig's lists. Changes nothing. The plugin may still refuse poses it cannot solve."""
        try:
            entry = self._edit_entry(drivers, targets)
        except PoseSolverError as error:
            return CheckReport(errors=(str(error),))
        return CheckReport(notes=tuple(self._unlisted(entry, self.edit_choices())))

    def edit_solver(self, drivers: Sequence[DriverSpec] | None = None, targets: Sequence[str] | None = None) -> EditResult:
        """Changes the selected solver's drivers and targets (editRigPoseSolver): the solver is rebuilt in place with the same name,
        mode and settings, and its poses are fitted to the new lists (ids it lacks drop out, new ids start at identity). None keeps
        a list as it is. Refused, with nothing changed, for a dependency cycle, a target another solver has, or poses that could not
        be solved. The mode never changes: make a new solver for that. One undo step. The scene only. Returns what to capture again."""
        solver = self._need_solver()
        entry = self._edit_entry(drivers, targets)
        text = self._edit("Edit solver", lambda: self.commands.editRigPoseSolver(solver.node, drivers=json.dumps(entry["drivers"]),
                                                                              target=entry["targets"]))
        result = parse_edit_result(text)
        self.created = CreatedSolver(solver.node, entry)
        return result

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
