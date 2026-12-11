"""Pose solver tools, behind the RigModules menu's "pose solvers" submenu (RigModules D98, docs/pose-solver.md).

Every tool is a thin wrapper over one RigModules command and asks only for what the command needs: a pose name
through the session's prompter, a file through its file dialog. The solver a tool acts on comes from pick_solver:
the selected rigPoseSolver node, else the only solver of the active rig, else a choice between the active rig's
solvers. Results go through bmaya.core.log. The commands set poses and key nothing.

FOLLOW-UP, the Pose Solvers editor window: it is not built here. pose-editor-ui registers it as its own registry
entry (the id "rigmodules.pose_solver.editor" is suggested) and a menu item at the top of the "pose solvers"
submenu in toolsets/rigmodules_menu.json, so nothing in this module changes when it lands.
"""

from __future__ import annotations

import json

import maya.cmds as cmds

import bmaya.core.log
import bmaya.core.posesolvers
import bmaya.core.prompts
import bmaya.maya.activerig

SOLVER_TYPE = "rigPoseSolver"
REMAP_TYPE = "rigRemap"
POSE_FILE_FILTER = "Pose solver files (*.rigposes.json);;JSON files (*.json)"
SOLVER_LIST_FILTER = "Pose solver lists or templates (*.json)"
NEW_POSE = "<new pose>"
ADD_TARGET, REMOVE_TARGET, ADD_DRIVER, REMOVE_DRIVER = "Add target", "Remove target", "Add driver", "Remove driver"
EDIT_ACTIONS = (ADD_TARGET, REMOVE_TARGET, ADD_DRIVER, REMOVE_DRIVER)


def _prompter(prompter: bmaya.core.prompts.Prompter | None) -> bmaya.core.prompts.Prompter:
    return prompter or bmaya.core.prompts.current()


def _short(node: str) -> str:
    return node.rsplit("|", 1)[-1]


def _namespace_of(node: str) -> str:
    """The namespace of a node, without a leading colon: 'rig:armPose_00_L_CON' is 'rig'."""
    short = _short(node)
    return short.rsplit(":", 1)[0].lstrip(":") if ":" in short else ""


def get_active_namespace() -> str | None:
    """The active rig's namespace, or None when the scene has no RigModules rig."""
    try:
        return bmaya.maya.activerig.get_active_rig().namespace
    except RuntimeError:
        return None


def list_nodes(node_type: str, namespace: str | None = None) -> list[str]:
    """Every node of a type in the scene, or only those in a namespace, by full name."""
    nodes = cmds.ls(type=node_type, long=True) or []
    if namespace is None:
        return nodes
    return [node for node in nodes if _namespace_of(node) == namespace]


def _pick_node(node_type: str, label: str, title: str, prompter: bmaya.core.prompts.Prompter | None) -> str | None:
    """The selected node of a type, else the only one in the active rig (or in the scene with no active rig), else a
    choice between them. None when the user cancels. Raises RuntimeError when there is none."""
    selected = cmds.ls(selection=True, type=node_type, long=True) or []
    if selected:
        return selected[0]
    namespace = get_active_namespace()
    nodes = list_nodes(node_type, namespace) or list_nodes(node_type)
    if not nodes:
        raise RuntimeError(f"No {label} in the scene.")
    if len(nodes) == 1:
        return nodes[0]
    names = [_short(node) for node in nodes]
    chosen = _prompter(prompter).choose(title, f"Select a {label}, or choose one:", names)
    return nodes[names.index(chosen)] if chosen in names else None


def pick_solver(title: str, prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    return _pick_node(SOLVER_TYPE, "pose solver", title, prompter)


def get_pose_names(solver: str) -> list[str]:
    """The names of the poses of a solver, in file order."""
    return [pose["name"] for pose in json.loads(cmds.getRigPoseSolver(solver))["poses"]["poses"]]


def pick_pose(solver: str, title: str, prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """One of the solver's poses. None when the user cancels. Raises RuntimeError when it has none."""
    names = get_pose_names(solver)
    if not names:
        raise RuntimeError(f"{_short(solver)} has no poses.")
    return _prompter(prompter).choose(title, f"Pose of {_short(solver)}:", names)


def get_opposite_solver(solver: str) -> str | None:
    """The solver on the other side, by the naming convention (_L_ and _R_ swapped), or None."""
    local = _short(solver).rsplit(":", 1)[-1]
    for left, right in (("_L_", "_R_"), ("_R_", "_L_")):
        if left in local:
            candidate = local.replace(left, right, 1)
            namespace = _namespace_of(solver)
            full = f"{namespace}:{candidate}" if namespace else candidate
            found = cmds.ls(full, type=SOLVER_TYPE, long=True)
            return found[0] if found else None
    return None


def get_free_pose_name(solver: str, base: str = "pose") -> str:
    """base, or base1, base2... the first that the solver does not have."""
    taken = set(get_pose_names(solver))
    if base not in taken:
        return base
    index = 1
    while f"{base}{index}" in taken:
        index += 1
    return f"{base}{index}"


def get_scope_namespace() -> str:
    """What show and hide act on: the namespace of the selected solver, else of the active rig. Raises RuntimeError
    when neither exists."""
    selected = cmds.ls(selection=True, type=SOLVER_TYPE, long=True) or []
    if selected:
        return _namespace_of(selected[0])
    namespace = get_active_namespace()
    if namespace is None:
        raise RuntimeError("No RigModules rig in the scene. Select a pose solver or build a rig.")
    return namespace


# ---- authoring --------------------------------------------------------------------------------

def add_pose(solver: str, pose: str, capture: bool = False) -> str:
    """Adds a pose slot to a solver (an undefined pose, weight 0), or with capture reads the drivers and the ghosts
    into the pose. Returns the pose's name."""
    name = cmds.setRigPose(solver, pose=pose, capture=capture)
    what = "Captured" if capture else "Added"
    bmaya.core.log.info(f"{what} pose {name!r} on {_short(solver)}.")
    return name


def add_pose_interactive(capture: bool = False, prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Add Pose (an empty slot) or Capture Pose (capture=True: the posed drivers and the ghosts' offsets). Capture
    offers the solver's poses and a new one, since a capture refines an existing pose. Returns the pose's name, or
    None when cancelled."""
    title = "Capture Pose" if capture else "Add Pose"
    solver = pick_solver(title, prompter)
    if solver is None:
        return None
    asker = _prompter(prompter)
    names = get_pose_names(solver)
    pose = None
    if capture and names:
        pose = asker.choose(title, f"Pose of {_short(solver)} to capture, or a new one:", [*names, NEW_POSE])
        if pose is None:
            return None
    if pose in (None, NEW_POSE):
        pose = asker.ask_text(title, f"Pose name on {_short(solver)}:", get_free_pose_name(solver))
        if not pose:
            return None
    return add_pose(solver, pose, capture)


def remove_pose_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    solver = pick_solver("Remove Pose", prompter)
    if solver is None:
        return None
    pose = pick_pose(solver, "Remove Pose", prompter)
    if pose is None:
        return None
    cmds.removeRigPose(solver, pose=pose)
    bmaya.core.log.info(f"Removed pose {pose!r} from {_short(solver)}.")
    return pose


def rename_pose_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    solver = pick_solver("Rename Pose", prompter)
    if solver is None:
        return None
    pose = pick_pose(solver, "Rename Pose", prompter)
    if pose is None:
        return None
    name = _prompter(prompter).ask_text("Rename Pose", f"New name for {pose!r}:", pose)
    if not name or name == pose:
        return None
    renamed = cmds.renameRigPose(solver, pose=pose, name=name)
    bmaya.core.log.info(f"Renamed pose {pose!r} to {renamed!r} on {_short(solver)}.")
    return renamed


def mirror_pose_to_solver_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Copies a pose to the opposite-side solver, reflected across X. The other solver is the one the naming
    convention pairs with this one (_L_ and _R_ swapped), else a choice between the other solvers."""
    solver = pick_solver("Mirror Solver Pose", prompter)
    if solver is None:
        return None
    pose = pick_pose(solver, "Mirror Solver Pose", prompter)
    if pose is None:
        return None
    target = get_opposite_solver(solver)
    if target is None:
        others = [_short(node) for node in list_nodes(SOLVER_TYPE) if node != solver]
        if not others:
            raise RuntimeError(f"{_short(solver)} has no opposite-side solver to mirror onto.")
        chosen = _prompter(prompter).choose("Mirror Solver Pose", f"Solver that gets {pose!r}:", others)
        if chosen is None:
            return None
        target = chosen
    name = cmds.mirrorRigSolverPose(solver, pose=pose, toSolver=target)
    bmaya.core.log.info(f"Mirrored pose {name!r} from {_short(solver)} onto {_short(target)}.")
    return name


def delete_solver_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> list[str] | None:
    """Deletes a solver with its fixups, ghosts and display (deleteRigPoseSolver), after a confirmation. Each corrected control goes
    back to following what fed it. The rig template keeps the solver, so a rebuild brings it back. One undo step. Returns the
    deleted node names, or None when cancelled."""
    solver = pick_solver("Delete Pose Solver", prompter)
    if solver is None:
        return None
    if not _prompter(prompter).confirm("Delete Pose Solver", f"Delete {_short(solver)}? Its targets go back to following their parents. "
                                       "Undo brings it back.", "Delete"):
        return None
    names = list(cmds.deleteRigPoseSolver(solver) or [])
    bmaya.core.log.info(f"Deleted {_short(solver)} ({len(names)} node(s)).")
    return names


def edit_solver_interactive(prompter: bmaya.core.prompts.Prompter | None = None, session: bmaya.core.posesolvers.PoseSolverSession | None = None
                            ) -> bmaya.core.posesolvers.EditResult | None:
    """Adds or removes one driver or one target of a solver (editRigPoseSolver, through the Pose Solvers session's checks: a dependency
    cycle, a target another solver has). The window's Edit Solver changes several at once and keeps a driver's space. Returns what the
    edit says to capture again, or None when cancelled."""
    solver = pick_solver("Edit Pose Solver", prompter)
    if solver is None:
        return None
    session = session or _make_session()
    session.select_solver(solver)
    info = session.solver
    asker = _prompter(prompter)
    action = asker.choose("Edit Pose Solver", f"Change {info.name}:", list(EDIT_ACTIONS))
    if action is None:
        return None
    drivers, targets = list(info.driver_specs), list(info.targets)
    is_float = info.mode == bmaya.core.posesolvers.FLOAT
    if action == ADD_TARGET:
        found, _ = session.candidates(info.namespace, drivers=[driver.source for driver in drivers],
                                      spaces=[driver.space for driver in drivers if driver.space], solver=info.node,
                                      mode=bmaya.core.posesolvers.FLOAT if is_float else "")
        options = [target.id for target in found if not target.solver and not target.loops_with and target.id not in targets]
        picked = _choose(asker, action, f"Target to add to {info.name}:", options, "No child plug can be added: each has a solver or follows a driver.")
        targets.append(picked) if picked else None
    elif action == REMOVE_TARGET:
        picked = _choose(asker, action, f"Target to remove from {info.name}:", targets, f"{info.name} has no targets.")
        targets.remove(picked) if picked else None
    elif action == ADD_DRIVER:
        choices = session.edit_choices()
        allowed = None if is_float else session.driver_candidates(targets, info.namespace)
        pool = choices.channels if is_float else choices.sockets
        taken = {driver.source for driver in drivers}
        options = [item for item in pool if item not in taken and (allowed is None or item in allowed)]
        picked = _choose(asker, action, f"Driver to add to {info.name}:", options, "The rig offers no driver that can be added.")
        drivers.append(bmaya.core.posesolvers.DriverSpec(picked)) if picked else None
    else:
        picked = _choose(asker, action, f"Driver to remove from {info.name}:", [driver.source for driver in drivers], f"{info.name} has no drivers.")
        drivers = [driver for driver in drivers if driver.source != picked] if picked else drivers
    if not picked:
        return None
    result = session.edit_solver(drivers, targets)
    bmaya.core.log.info(result.text)
    if result.recapture:
        bmaya.core.log.warning(f"{info.name}: capture again {', '.join(result.recapture)}: their drivers are not the ones they were made with.")
    return result


def _make_session() -> bmaya.core.posesolvers.PoseSolverSession:
    import bmaya.maya.posesolvers   # here: that module imports this one
    return bmaya.maya.posesolvers.make_session()


def _choose(asker: bmaya.core.prompts.Prompter, title: str, message: str, options: list[str], none_text: str) -> str | None:
    if not options:
        raise RuntimeError(none_text)
    return asker.choose(title, message, options)


def show_pose_solvers_interactive() -> list[str]:
    """Shows the ghosts and the pose display of the rig of the selected solver, else of the active rig."""
    namespace = get_scope_namespace()
    nodes = cmds.showRigPoseSolvers(namespace=namespace) or []
    bmaya.core.log.info(f"Showing {len(nodes)} pose solver node(s) in {namespace or 'the root namespace'}.")
    return nodes


def hide_pose_solvers_interactive() -> list[str]:
    namespace = get_scope_namespace()
    nodes = cmds.hideRigPoseSolvers(namespace=namespace) or []
    bmaya.core.log.info(f"Removed {len(nodes)} pose solver node(s) in {namespace or 'the root namespace'}.")
    return nodes


# ---- files ------------------------------------------------------------------------------------

def save_solver_poses_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Writes the solver's poses to a *.rigposes.json file the user picks. Returns the path, or None when cancelled."""
    solver = pick_solver("Save Solver Poses", prompter)
    if solver is None:
        return None
    path = _prompter(prompter).ask_file("Save Solver Poses", POSE_FILE_FILTER, save=True)
    if not path:
        return None
    saved = cmds.saveRigSolverPoses(solver, file=path.replace("\\", "/"))
    bmaya.core.log.info(f"Saved the poses of {_short(solver)}: {saved}")
    return saved


def load_solver_poses_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Replaces the solver's poses with a file's. Returns the path, or None when cancelled."""
    solver = pick_solver("Load Solver Poses", prompter)
    if solver is None:
        return None
    path = _prompter(prompter).ask_file("Load Solver Poses", POSE_FILE_FILTER, save=False)
    if not path:
        return None
    status = cmds.loadRigSolverPoses(solver, file=path.replace("\\", "/"))
    if status == "ok":
        bmaya.core.log.info(f"Loaded the poses of {_short(solver)}: {path}")
    else:
        bmaya.core.log.warning(f"Loaded the poses of {_short(solver)} from {path}, but the file's ids differ from the "
                               f"solver's ({status}): some ids were dropped.")
    return path


# ---- queries and creation ----------------------------------------------------------------------

def print_pose_solver_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> dict | None:
    """Prints the solver's drivers, targets, status, live weights and pose names. Returns the full report."""
    solver = pick_solver("Print Pose Solver", prompter)
    if solver is None:
        return None
    report = json.loads(cmds.getRigPoseSolver(solver))
    weights = ", ".join(f"{name}={weight:.3f}" for name, weight in report["weights"].items()) or "no poses"
    bmaya.core.log.info(f"{_short(solver)}: mode {report['mode']}, drivers {report['drivers']}, targets {report['targets']}, "
                        f"status {report['status'] or 'ok'}, weights: {weights}")
    return report


def print_remap_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> list | None:
    """Prints a rigRemap node's channels as the template's JSON (the ramp as sculpted now). Returns the channels."""
    remap = _pick_node(REMAP_TYPE, "remap", "Print Remap", prompter)
    if remap is None:
        return None
    channels = json.loads(cmds.getRigRemap(remap))
    bmaya.core.log.info(f"{_short(remap)}: {json.dumps(channels)}")
    return channels


def read_solver_list(path: str) -> tuple[list, bool]:
    """The poseSolvers list in a JSON file, and whether the file is a template (an object with a poseSolvers key) as
    opposed to a bare list. Raises RuntimeError when it holds neither."""
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if isinstance(data, list):
        return data, False
    if isinstance(data, dict) and isinstance(data.get("poseSolvers"), list):
        return data["poseSolvers"], True
    raise RuntimeError(f"{path} holds neither a list of pose solvers nor a template with a poseSolvers list.")


def create_pose_solvers(solvers: list, namespace: str, template_file: str | None = None) -> list[str]:
    """Builds pose solvers on the rig in a namespace from poseSolvers entries, with createRigPoseSolvers, and logs them. A
    template's path lets a relative poseFile resolve from its asset folder. The solvers exist in the scene only: the rig's
    template is not changed. Shared by Create Pose Solvers and the Pose Solvers window's New Solver. Returns the node names."""
    kwargs = {"solvers": json.dumps(solvers), "namespace": namespace}
    if template_file:
        kwargs["templateFile"] = template_file.replace("\\", "/")
    made = cmds.createRigPoseSolvers(**kwargs) or []
    bmaya.core.log.info(f"Created {len(made)} pose solver(s): {', '.join(made)}")
    return made


def create_pose_solvers_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> list[str] | None:
    """Builds pose solvers on the active rig from a JSON file the user picks: a template, or a list of poseSolvers
    entries. A template also gives the command its templateFile, so a relative poseFile resolves from its asset
    folder. Returns the solver names, or None when cancelled."""
    namespace = get_active_namespace()
    if namespace is None:
        raise RuntimeError("No RigModules rig in the scene.")
    path = _prompter(prompter).ask_file("Create Pose Solvers", SOLVER_LIST_FILTER, save=False)
    if not path:
        return None
    solvers, is_template = read_solver_list(path)
    return create_pose_solvers(solvers, namespace, path if is_template else None)
