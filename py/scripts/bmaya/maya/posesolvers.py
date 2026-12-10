"""The pose solver editor's session on a real Maya: `maya.cmds`, the active rig's namespace, and the asset's `poses/`
folder (RigModules D98). The model is bmaya.core.posesolvers, which has no Maya import so a fake `cmds` can run it."""

from __future__ import annotations

import os

import maya.cmds as cmds
import rigmodules.query

import bmaya.core.asset
import bmaya.core.posesolvers
import bmaya.maya.activerig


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
                return os.path.join(bmaya.core.asset.Asset(rig.asset_id).folder, "poses")
    except (RuntimeError, ValueError, bmaya.core.asset.AssetError):
        pass
    return ""


def make_session() -> bmaya.core.posesolvers.PoseSolverSession:
    """A session on this Maya. It follows the active rig tracker (a listener is held weakly, so a closed window's
    session is not kept alive by it)."""
    session = bmaya.core.posesolvers.PoseSolverSession(cmds, active_namespace=active_namespace, poses_folder=poses_folder)
    bmaya.maya.activerig.ActiveRigTracker.changed.connect(session.follow_active_rig)
    return session
