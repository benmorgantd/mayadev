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
from collections.abc import Callable, Sequence
from typing import Any

import bmaya.core.observable

SOLVER_TYPE = "rigPoseSolver"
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
                 poses_folder: Callable[[str], str] = lambda namespace: "") -> None:
        self.commands = commands
        self.active_namespace = active_namespace
        self.poses_folder = poses_folder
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
        return previous

    def poll(self) -> None:
        """Called on a timer: reads the scene, and emits changed when the structure moved (an edit, an undo, a new
        scene) or weights_changed when only the weights did."""
        previous = self._scan()
        old = (previous.structure() if previous else None, tuple(sorted(self.nodes)))
        new = (self.solver.structure() if self.solver else None, tuple(sorted(self.nodes)))
        if old != new:
            self.changed.emit()
        elif previous and self.solver and [pose.weight for pose in previous.poses] != [pose.weight for pose in self.solver.poses]:
            self.weights_changed.emit()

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
        return self._edit("Capture pose", lambda: self.commands.setRigPose(solver.node, **flags) or pose.name, lambda result: [result])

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
        return list(shown)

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
