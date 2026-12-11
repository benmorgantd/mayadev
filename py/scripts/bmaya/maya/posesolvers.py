"""The pose solver editor's session on a real Maya: `maya.cmds`, the active rig's namespace, and the asset's `poses/`
folder (RigModules D98). The model is bmaya.core.posesolvers, which has no Maya import so a fake `cmds` can run it."""

from __future__ import annotations

import os

import maya.cmds as cmds
import rigmodules.query

import bmaya.core.asset
import bmaya.core.driver_catalog
import bmaya.core.posesolvers
import bmaya.maya.activerig
import bmaya.maya.posefiles
import bmaya.maya.posesolvertools
import bmaya.maya.posetools


def active_namespace() -> str | None:
    """The active rig's namespace, or None when the scene has no rig."""
    try:
        return bmaya.maya.activerig.get_active_rig().namespace
    except RuntimeError:
        return None


def poses_folder(namespace: str) -> str:
    """The `poses/` folder of the asset the rig in this namespace was built from (it sits beside `rigs/`, RigModules
    D98), or '' when no rig has this namespace or it names no asset."""
    try:
        for rig in rigmodules.query.get_rigs():
            if rig.namespace == namespace and rig.asset_id:
                return bmaya.core.asset.Asset(rig.asset_id).path("poses")
    except (RuntimeError, ValueError, bmaya.core.asset.AssetError, bmaya.core.asset.ProjectError):
        pass
    return ""


def read_rig_choices(namespace: str) -> bmaya.core.posesolvers.RigChoices:
    """What the New Solver pickers offer for the rig in a namespace. `sockets` are every candidate driver
    (`getRigConstraintCandidates`), controls and sockets (bind joints) alike, asked of one control per module so each
    module's entries show from another module; channels are every control's channels. The targets are not read here: the session
    asks `getRigPoseSolverCandidates` for them (`PoseSolverSession.choices`). A part that cannot be read is left out: the dialog's
    pickers are editable."""
    rigs = rigmodules.query.get_rigs(namespace)
    if not rigs:
        return bmaya.core.posesolvers.RigChoices()
    controls = rigmodules.query.get_rig_controls(rigs[0].rig_root)
    leaf = bmaya.core.driver_catalog.leaf_name
    first_of_module: dict[str, object] = {}
    for control in controls:
        first_of_module.setdefault(control.module, control)
    candidate_ids: set[str] = set()
    for control in first_of_module.values():
        try:
            candidate_ids.update(candidate.id for candidate in rigmodules.query.get_constraint_candidates(control.node))
        except RuntimeError:
            continue
    entries = bmaya.core.driver_catalog.build_entries(namespace, sorted(candidate_ids), controls)
    sockets = tuple(entry.id for entry in entries)
    channels: list[str] = []
    try:
        for node, found in rigmodules.query.get_channels([control.node for control in controls]).items():
            channels.extend(f"{leaf(node)}.{channel.name}" for channel in found)
    except RuntimeError:
        pass
    return bmaya.core.posesolvers.RigChoices(sockets, (), tuple(channels))


def zero_rig(namespace: str) -> int:
    """Puts the controls of the rig in a namespace to rest (the pose tools' Zero). Returns how many changed."""
    rigs = rigmodules.query.get_rigs(namespace)
    if not rigs:
        raise RuntimeError(f"There is no rig in the namespace '{namespace}'.")
    return bmaya.maya.posetools.zero_pose([rigs[0].rig_root])


def make_session() -> bmaya.core.posesolvers.PoseSolverSession:
    """A session on this Maya. It follows the active rig tracker (a listener is held weakly, so a closed window's
    session is not kept alive by it)."""
    session = bmaya.core.posesolvers.PoseSolverSession(cmds, active_namespace=active_namespace, poses_folder=poses_folder,
                                                        rig_choices=read_rig_choices,
                                                        create_solvers=bmaya.maya.posesolvertools.create_pose_solvers,
                                                        zero_rig=zero_rig, asset_file=bmaya.maya.posefiles.solver_file,
                                                        save_to_asset=bmaya.maya.posefiles.save_solver)
    bmaya.maya.activerig.ActiveRigTracker.changed.connect(session.follow_active_rig)
    return session
