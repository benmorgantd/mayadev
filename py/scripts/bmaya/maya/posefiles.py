"""The pose solvers' files of an asset, on this Maya (RigModules D98): what the scene's solvers hold, where their files are,
and Save and Load through the `poses` file type's handler.

The Asset Editor's Poses row and the Pose Solvers editor both call these, so a save from either is the same save: a local
version of the poses folder, source control told, and the Asset Editor's rows read again (the handler posts the event).
Which file a solver uses and how it stands is `bmaya.core.asset.posefiles`. The rig template is read, never written.
"""

from __future__ import annotations

import os

import maya.cmds as cmds
import rigmodules.query

import bmaya.core.asset
import bmaya.core.asset.handlers
import bmaya.core.asset.posefiles
import bmaya.core.log
import bmaya.core.nodenames
import bmaya.core.posesolvers
import bmaya.maya.assethandlers

from bmaya.core.asset.posefiles import PoseFilesReport, SolverData, SolverFile

FILE_TYPE = "poses"


def scene_solvers(namespace: str, only: str | None = None) -> list[SolverData]:
    """The pose solvers of the rig in a namespace, as the comparison needs them, or only the one node `only` names. A solver
    that can't be read is left out."""
    found = []
    for node in cmds.ls(type=bmaya.core.posesolvers.SOLVER_TYPE, long=True) or []:
        if bmaya.core.nodenames.namespace_of(node) != namespace:
            continue
        if only is not None and bmaya.core.nodenames.short_name(node) != bmaya.core.nodenames.short_name(only):
            continue
        try:
            info = bmaya.core.posesolvers.parse_solver(node, cmds.getRigPoseSolver(node))
        except RuntimeError as error:   # PoseSolverError is one
            bmaya.core.log.warning(f"The pose solver {node} could not be read: {error}")
            continue
        found.append(SolverData(node, info.name, info.drivers, info.targets, info.stored_poses))
    return sorted(found, key=lambda solver: solver.name)


def report(asset: bmaya.core.asset.Asset, rig: str | None, namespace: str,
           solvers: list[SolverData] | None = None) -> PoseFilesReport:
    """Every solver of the rig in the scene with its file and the file's state. The rig's template is read for each solver's
    poseFile and mirror; a rig with none is read as a template with no solvers. solvers are the scene's, when the caller has
    them already."""
    entries = bmaya.core.asset.posefiles.template_solvers(asset.path("template", rig)) if rig else {}
    return bmaya.core.asset.posefiles.assess(asset.folder, _poses_relative(asset), scene_solvers(namespace) if solvers is None else solvers, entries)


def _poses_relative(asset: bmaya.core.asset.Asset) -> str:
    return asset.project.file_type(FILE_TYPE).relative_path(asset.name)


def rig_of(namespace: str) -> tuple[bmaya.core.asset.Asset, str] | None:
    """(the asset, the rig's name) of the rig built in a namespace, or None when there is none or it names no asset."""
    try:
        for found in rigmodules.query.get_rigs(namespace):
            if found.asset_id:
                return bmaya.core.asset.Asset(found.asset_id), found.rig_name
    except (RuntimeError, ValueError, bmaya.core.asset.AssetError):
        pass
    return None


def save(asset: bmaya.core.asset.Asset, files: list[SolverFile]) -> list[str]:
    """Writes the files through the poses handler: a local version of the poses folder first. Not undoable. Returns the paths.
    Two solvers that share a file (the template names one for both) write it in turn: the last one's poses stay, so Save
    only the one solver that owns it."""
    if not files:
        return []
    bmaya.maya.assethandlers.register()
    bmaya.core.asset.handlers.save(asset, FILE_TYPE, files=[(file.node, file.path) for file in files])
    return [file.path for file in files]


def load(asset: bmaya.core.asset.Asset, files: list[SolverFile]) -> dict[str, str]:
    """Replaces each solver's poses with its file's, in one undo step. Returns "ok" or "idMismatch" by solver node."""
    if not files:
        return {}
    bmaya.maya.assethandlers.register()
    folder = os.path.dirname(files[0].path)   # a template may name a file outside poses/: the folder only has to exist
    return bmaya.core.asset.handlers.load(asset, FILE_TYPE, path=folder, files=[(file.node, file.path) for file in files])


# ---- one solver, for the Pose Solvers editor ---------------------------------------------------------

def solver_file(node: str) -> SolverFile | None:
    """The file of one solver and how it stands, or None when its rig was not built from an asset."""
    return _file_of(node, rig_of(bmaya.core.nodenames.namespace_of(node)))


def _file_of(node: str, found: tuple[bmaya.core.asset.Asset, str] | None) -> SolverFile | None:
    if found is None:
        return None
    namespace = bmaya.core.nodenames.namespace_of(node)
    solvers = scene_solvers(namespace, only=node)
    if not solvers:
        return None
    files = report(found[0], found[1], namespace, solvers).files
    return files[0] if files else None


def save_solver(node: str) -> str:
    """Writes one solver's poses to its file in its asset. Raises RuntimeError for a rig with no asset and for a mirror copy."""
    found = rig_of(bmaya.core.nodenames.namespace_of(node))
    file = _file_of(node, found)
    if found is None or file is None:
        raise RuntimeError(f"{node} is not on a rig built from an asset, so it has no poses folder.")
    if not file.writes:
        raise RuntimeError(f"{file.name} is the template's mirror and uses {file.relative}: save its other side.")
    save(found[0], [file])
    return file.path
