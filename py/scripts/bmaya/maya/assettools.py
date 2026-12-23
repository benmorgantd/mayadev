"""Asset tools for RigModules rigs, behind the RigModules menu (RigModules D30).

A rig can be built anywhere, before its asset exists. Once the asset's folder exists, these tools read and
write the asset's files. An asset holds skeletons, rigs and looks (RigModules D54): a rig is a template built on one
skeleton, and a look is the meshes and skin weights a rig of that skeleton wears. A built rig names its own asset id
and rig name (the rig root's rigName, which is the rig's folder name) and the look it wears (RigInfo.look, from its
lookRoot node, RigModules D54), read through rigmodules.query. The tools that read or write a look's files use the
look the rig wears, and take a look to override it. Nothing here walks rig nodes or parses names (RigModules D24).

The shape, weight and rig tools ask for a file or folder for a rig whose asset folder doesn't exist yet.
Once it exists, they always use the asset's paths, so a file never lands in two places.

The functions at the top take everything as arguments, so batch jobs and other tools can call them. The
*_interactive functions below are the menu's entry points: they act on the active rig (bmaya.maya.activerig), ask
the user through a Prompter (bmaya.core.prompts), and call them. Nothing here opens a dialog itself (RigModules
D49). A plain function that falls back to asking for a file, when the asset folder doesn't exist yet, takes a
prompter too.
"""

from __future__ import annotations

import dataclasses
import json
import os
import tempfile
import typing

import maya.cmds as cmds
import rigmodules.displaylayers
import rigmodules.groups
import rigmodules.jointclip
import rigmodules.markers
import rigmodules.markup
import rigmodules.naming
import rigmodules.query
import rigmodules.skinweights
import rigmodules.template

import bmaya.core.asset
import bmaya.core.asset.animproperties
import bmaya.core.asset.context
import bmaya.core.asset.guidepresets
import bmaya.core.asset.handlers
import bmaya.core.asset.library
import bmaya.core.asset.lookstatus
import bmaya.core.asset.publishes
import bmaya.core.asset.publishing
import bmaya.core.asset.sources
import bmaya.core.asset.textures
import bmaya.core.constants
import bmaya.core.log
import bmaya.core.nodenames
import bmaya.core.prompts
from bmaya.core.prompts import ImagePath
import bmaya.maya.activerig
import bmaya.maya.assethandlers
import bmaya.maya.assettextures
import bmaya.maya.devreload
import bmaya.maya.eventsregistry
import bmaya.maya.posetools
import bmaya.maya.skinbrush
from bmaya.core.util.paths import forward_slashes
from bmaya.maya.util.undo import undo_chunk

SCENE_FILTER = "Maya ASCII (*.ma)"
SHAPES_FILTER = "Shape files (*.json)"
TEMPLATE_FILTER = "Rig templates (*.json)"
DEFAULT_NAME = "default"   # the name offered for an asset's first skeleton and first look (RigModules D54)
# The six markers a RigModules ReverseFoot finds on its side (RigModules D74), which Add Foot Markers makes.
FOOT_MARKERS = ("heel", "ball", "bankIn", "bankOut", "toeTip", "toe")
POSE_FILTER = "Pose files (*.controlpose.json *.json)"
ANIMATION_FILTER = "Animation files (*.controlanim.json *.json)"
CLIP_FILTER = "FBX clips (*.fbx)"


def find_asset(asset_id: str) -> bmaya.core.asset.Asset | None:
    """The asset when its folder holds an asset.json, else None. None too, with a warning, when there is no
    projects root to look in."""
    try:
        asset = bmaya.core.asset.Asset(asset_id)
    except bmaya.core.asset.ProjectError as error:
        bmaya.core.log.warning(str(error))
        return None
    return asset if asset.exists() else None


def require_asset(asset_id: str) -> bmaya.core.asset.Asset:
    asset = bmaya.core.asset.Asset(asset_id)
    if not asset.exists():
        raise bmaya.core.asset.AssetError(f"{asset.id} has no asset.json at {asset.folder}. Create it with New Asset first.")
    return asset


def new_rig(asset_id: str, template_path: str, rig: str | None = None, skeleton: str = DEFAULT_NAME,
            skeleton_asset: str | None = None, source: bmaya.core.asset.RigRef | None = None,
            parent: bmaya.core.asset.RigRef | None = None) -> str:
    """Adds a rig to the asset: copies a template into rigs/<rig>, with its rigName set to the rig's name, and writes
    the rig's rig.json. rig is the template's own rigName when left out. skeleton is the skeleton the rig is built on,
    in this asset unless skeleton_asset names another. It needn't be saved yet. source is the rig this one is a copy
    of, whose poses and animations the library then lists beside its own. parent is the rig this one attaches to
    (RigModules D55): Build Rig builds it first and the new rig follows it. The template's own parent: ids are not
    read here: the build checks them against the parent and lists every problem. Returns the rig's name."""
    asset = require_asset(asset_id)
    rig = rig or rigmodules.template.get_rig_name(template_path)
    reference = bmaya.core.asset.SkeletonRef(skeleton, skeleton_asset)
    if asset.file_exists("riginfo", rig) or asset.file_exists("template", rig):
        raise bmaya.core.asset.AssetError(f"{asset.id} already has a rig {rig!r}: {os.path.dirname(asset.path('riginfo', rig))}")
    if parent is not None:
        asset.check_parent(rig, parent)   # before the template is copied: a refused rig writes nothing
    bmaya.maya.assethandlers.register()
    path = bmaya.core.asset.handlers.save(asset, "template", rig, source=template_path)
    asset.add_rig(rig, reference, source, parent)
    attaches = f", attached to the rig {parent.rig!r}" if parent is not None else ""
    bmaya.core.log.info(f"Added the rig {rig!r} to {asset.id}, on the skeleton {skeleton!r}{attaches}: {path}")
    return rig


def new_look(asset_id: str, look: str = DEFAULT_NAME, skeleton: str = DEFAULT_NAME, skeleton_asset: str | None = None) -> str:
    """Adds a look to the asset: writes looks/<look>/look.json, naming the skeleton its meshes bind to (in this asset
    unless skeleton_asset names another). Any rig of that skeleton can wear the look. Returns the look's name."""
    asset = require_asset(asset_id)
    asset.add_look(look, [bmaya.core.asset.SkeletonRef(skeleton, skeleton_asset)])
    bmaya.core.log.info(f"Added the look {look!r} to {asset.id}, for the skeleton {skeleton!r}: {asset.path('lookinfo', look)}")
    return look


def save_skeleton(asset_id: str, skeleton: str = DEFAULT_NAME, joints: list[str] | None = None) -> str:
    """Saves joints (every joint in the scene when left out) as a skeleton of the asset: skeletons/<skeleton>/
    skeleton.json, the only form a skeleton is stored in (RigModules D54). The scene is not saved or renamed.
    Every joint must carry joint markup, since the file holds marked joints only, and none may be driven by a rig,
    since the file records the joints as they are. Nothing is written when a joint fails. Returns the file."""
    asset = require_asset(asset_id)
    joints = list(joints) if joints else cmds.ls(type="joint", long=True)
    if not joints:
        raise RuntimeError("There are no joints to save as a skeleton.")
    driven = [joint for joint in joints if rigmodules.query.find_rig_info(joint) is not None]
    if driven:
        raise RuntimeError("These joints are driven by a rig, so they may not be at rest. Save the skeleton from a "
                           "scene without the rig: " + ", ".join(driven))
    # A first write to a scratch file: a joint without markup fails here, before the asset's file is versioned,
    # checked out or its folder made.
    handle, scratch = tempfile.mkstemp(suffix=".skeleton.json")
    os.close(handle)
    try:
        cmds.saveRigSkeleton(*joints, file=forward_slashes(scratch))
    finally:
        os.remove(scratch)
    bmaya.maya.assethandlers.register()
    path = bmaya.core.asset.handlers.save(asset, "skeleton", skeleton, joints=joints)
    bmaya.core.log.info(f"Saved the skeleton {skeleton!r} of {asset.id}: {path}")
    for rig, changes in bmaya.core.asset.publishing.skeleton_breaking_changes(asset, skeleton).items():
        bmaya.core.log.warning(f"The skeleton {skeleton!r} now breaks the last publish of the rig {rig!r} (RigModules D70): "
                               + "; ".join(changes) + ". Publishing the rig needs this acknowledged.")
    return path


def load_skeleton(asset_id: str, skeleton: str = DEFAULT_NAME, namespace: str | None = None) -> list[str]:
    """Creates the joints of a skeleton of the asset in the scene, at rest and marked, to look at or edit it. They
    go into namespace, the current one when left out. Returns the joints."""
    asset = require_asset(asset_id)
    bmaya.maya.assethandlers.register()
    joints = bmaya.core.asset.handlers.load(asset, "skeleton", skeleton, namespace=namespace)
    bmaya.core.log.info(f"Loaded the skeleton {skeleton!r} of {asset.id}: {len(joints)} joint(s).")
    return joints


def save_guides(asset_id: str, skeleton: str = DEFAULT_NAME) -> str:
    """Saves the scene's guides as the skeleton's guides file, skeletons/<skeleton>/guides.json (RigModules D93): the
    placement rigs that make its joints. One file per skeleton, and the scene has one set of guides. Returns the file."""
    asset = require_asset(asset_id)
    bmaya.maya.assethandlers.register()
    path = bmaya.core.asset.handlers.save(asset, "guides", skeleton)
    bmaya.core.log.info(f"Saved the guides of the skeleton {skeleton!r} of {asset.id}: {path}")
    return path


def load_guides(asset_id: str, skeleton: str = DEFAULT_NAME) -> list[str]:
    """Creates the skeleton's guides in the scene, to look at or edit them. Returns the first pin of each top guide."""
    asset = require_asset(asset_id)
    bmaya.maya.assethandlers.register()
    pins = bmaya.core.asset.handlers.load(asset, "guides", skeleton)
    bmaya.core.log.info(f"Loaded the guides of the skeleton {skeleton!r} of {asset.id}.")
    return pins


def guide_names() -> list[str]:
    """The names of the scene's guides (a Right follower is a guide too)."""
    return [json.loads(entry)["name"] for entry in cmds.getRigGuides() or []]


def guides_report(removable: bool = False) -> dict:
    """What making the skeleton from the scene's guides would do, without doing it: the joints it would create, move and
    change, and the unguided ones it would leave (or delete with removable). Keys: created, moved, changed, unguided."""
    flags = {"removeUnguided": True} if removable else {}
    return json.loads(cmds.createRigSkeletonFromGuides(query=True, **flags))


def make_skeleton_from_guides(remove_unguided: bool = False) -> list[str]:
    """Makes or updates the skeleton the scene's guides describe, in place. Joints no guide makes are left unless
    remove_unguided. Returns the joints."""
    flags = {"removeUnguided": True} if remove_unguided else {}
    return cmds.createRigSkeletonFromGuides(**flags) or []


def make_guides_from_skeleton(asset_id: str | None = None, rig: str | None = None, namespace: str | None = None) -> list[str]:
    """Makes the guides that would make the skeleton in the scene again (RigModules createRigGuidesFromSkeleton), from the
    skeleton in namespace (the current one when left out) and its marker locators. The asset's rig template, when asset_id
    and rig name one that is saved, says which joints are a limb or an aim, so they come back as that kind of guide. The
    skeleton is not changed. Returns the first pin of each top guide."""
    flags: dict[str, str] = {}
    if namespace:
        flags["namespace"] = namespace.lstrip(":")
    if asset_id and rig:
        asset = require_asset(asset_id)
        if asset.file_exists("template", rig):
            flags["template"] = forward_slashes(asset.path("template", rig))
    return cmds.createRigGuidesFromSkeleton(**flags) or []


def make_markers_from_guides() -> list[str]:
    """Makes the markers the scene's marker guides describe, on the skeleton. Returns them."""
    return cmds.createRigMarkersFromGuides() or []


def save_guide_preset(asset_id: str, name: str, guides: list[str]) -> str:
    """Saves the named guides as a user preset of the asset's project, <project>/presets/rigging/guides/<name>.json. A
    guide whose parent is not among them is written as a root, so the preset loads under any guide. This is content:
    it writes one file and touches no code repository. Raises when a preset of the name exists. Returns the file."""
    if not guides:
        raise RuntimeError("Select the guides to make a preset of.")
    asset = require_asset(asset_id)
    path = bmaya.core.asset.guidepresets.user_path(asset.project.root, name)
    if os.path.exists(path):
        raise bmaya.core.asset.guidepresets.PresetError(f"There is already a user preset named {name!r}.")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmds.saveRigGuides(file=forward_slashes(path), guides=list(guides))
    bmaya.core.log.info(f"Saved the guide preset {name!r}: {path}")
    return path


def load_guide_preset(preset: bmaya.core.asset.guidepresets.Preset, parent: str | None = None) -> list[str]:
    """Creates a preset's guides in the scene, its top guide under the guide pin parent (such as 'arm_00_L_GDE.end') when
    given, else under the set's root. Returns the first pin of each top guide."""
    flags = {"parent": parent} if parent else {}
    return cmds.loadRigGuides(file=forward_slashes(preset.path), **flags) or []


def save_markers(asset_id: str, markers: list[str] | None = None) -> str:
    """Saves marker locators (every one in the current namespace when left out) as the asset's markers file,
    markers/markers.json (RigModules D73): points that follow its joints, such as a foot's pivots. One file per asset.
    Each marker is stored as an offset from its joint, so the joints should be at rest. Returns the file."""
    asset = require_asset(asset_id)
    markers = list(markers) if markers else rigmodules.markers.get_markers(cmds.namespaceInfo(currentNamespace=True, absoluteName=True))
    if not markers:
        raise RuntimeError("There are no marker locators to save. Add them with Add Foot Markers, or load the markers first.")
    bmaya.maya.assethandlers.register()
    path = bmaya.core.asset.handlers.save(asset, "markers", markers=markers)
    bmaya.core.log.info(f"Saved {len(markers)} marker(s) of {asset.id}: {path}")
    return path


def load_markers(asset_id: str, namespace: str | None = None) -> list[str]:
    """Creates a locator for each of the asset's markers, on the marked joints of namespace (the current one when left
    out), to look at or edit them. The skeleton's joints must be in the scene. Returns the locators."""
    asset = require_asset(asset_id)
    bmaya.maya.assethandlers.register()
    markers = bmaya.core.asset.handlers.load(asset, "markers", namespace=namespace)
    bmaya.core.log.info(f"Loaded the markers of {asset.id}: {len(markers)} locator(s).")
    return markers


def add_foot_markers(joint: str, side: str) -> list[str]:
    """Makes the six markers a ReverseFoot needs (FOOT_MARKERS) at the joint, following it, on the side. Move them into
    place, then Save Markers. Returns them."""
    return rigmodules.markers.add_markers(joint, list(FOOT_MARKERS), side)


def save_model(asset_id: str, look: str, meshes: list[str] | None = None) -> str:
    """Saves meshes (every visible mesh in the scene when left out) as the look's model file. A model file is only
    meshes (RigModules D54): each is exported from its undeformed shape with no skinning, no history and no joints,
    under its own name, with its meshId and its shading. The scene is not saved, renamed or changed. Warns about
    meshes without a meshId, because their weights can't be saved or loaded."""
    asset = require_asset(asset_id)
    if look not in asset.looks:
        raise bmaya.core.asset.AssetError(f"{asset.id} has no look {look!r}. Add it with New Look first.")
    meshes = list(meshes) if meshes else bmaya.maya.assethandlers.get_scene_meshes()
    unmarked = [mesh for mesh in meshes if not rigmodules.skinweights.get_mesh_id(mesh)]
    if unmarked:
        bmaya.core.log.warning("These meshes have no meshId, so their weights can't be saved. Mark them with "
                               "Mark Meshes for Skinning: " + ", ".join(unmarked))
    bmaya.maya.assethandlers.register()
    path = bmaya.core.asset.handlers.save(asset, "model", look, meshes=meshes)
    bmaya.core.log.info(f"Saved the model of {asset.id} look {look!r}: {path}")
    return path


def build_rig(asset_id: str, rig: str, look: str | None = None, namespace: str | None = None,
              parent_rig_root: str | None = None, publish: str | None = None, look_publish: str | None = None) -> str:
    """Builds a rig of the asset in the open scene: creates its skeleton's joints from the skeleton file (the
    skeleton may be another asset's), builds the rig's template on them with the asset's markers file
    (markers/markers.json) when it has one, and loads the rig's shape file. Then it puts
    a look on the rig: the look's model is imported into the same namespace and its skin weights are loaded onto the
    rig's joints. look is the asset's "default" look when left out and it has one, else none. A look that is named and
    missing, or whose look.json doesn't name the rig's skeleton, fails before anything is created. Builds into
    "{asset name}_{rig}" unless namespace is given, the namespace RigModules gives a rig (D54).

    A rig whose rig.json has a parent is an attachment (RigModules D55) and follows that rig. parent_rig_root is the
    parent's rig root. Left out, the parent is found in the scene by its asset id and rig name: one is used, none is
    built first with its own default look (and its own parent before it), and several raise an error that names them.
    The parent stays in the scene when the attachment fails to build.

    publish builds from a rig publish and not from the working files (RigModules D81): a publish id or "latest". It
    is never assumed, so a build with no publish reads the working files as always. The rig is built from the publish's
    copies of its skeleton, template, rig.json, shape file and markers, runs through the update tables when the open
    plugin is newer than the one that made the publish, and has the publish id stamped on its rig root as
    publishVersion. An attachment's parent is then built from its latest publish. look_publish does the same for the
    look, and needs look. A rig publish never implies a look publish, because they are published separately.
    Returns the rig root."""
    rig_root = _build_rig(asset_id, rig, look, namespace, parent_rig_root, (), publish, look_publish)
    # Posted once for the whole build, a built parent included, so a listener (the Asset Editor) reads the scene once.
    bmaya.maya.eventsregistry.post_user_event(bmaya.maya.eventsregistry.RIG_BUILT_EVENT)
    return rig_root


def _build_rig(asset_id: str, rig: str, look: str | None, namespace: str | None, parent_rig_root: str | None,
               chain: tuple[tuple[str, str], ...], publish: str | None = None, look_publish: str | None = None) -> str:
    asset = require_asset(asset_id)
    if (asset.id, rig) in chain:
        raise bmaya.core.asset.AssetError(
            "The rigs attach to each other in a loop: " + " -> ".join(f"{a}:{r}" for a, r in chain + ((asset.id, rig),)))
    if look_publish is not None and look is None:
        raise bmaya.core.asset.AssetError("look_publish names a look publish, so pass the look it is a publish of.")
    if look is None and DEFAULT_NAME in asset.looks:
        look = DEFAULT_NAME
    # Resolves "latest" and checks both ids before anything is created.
    sources = bmaya.core.asset.sources.Sources.of(asset, rig, publish, look, look_publish)
    _check_plugin_version(asset, sources)
    bmaya.maya.assethandlers.register()
    template = bmaya.core.asset.handlers.load(asset, "template", rig, path=sources.path("template", rig))
    skeleton_asset, skeleton = sources.skeleton_of()
    if sources.rig_publish is not None:
        if not sources.file_exists("skeleton", skeleton):
            raise bmaya.core.asset.AssetError(
                f"The publish {sources.rig_publish} of the rig {rig!r} of {asset.id} has no skeleton file: "
                f"{sources.path('skeleton', skeleton)}.")
    elif not skeleton_asset.exists() or skeleton not in skeleton_asset.skeletons:
        raise bmaya.core.asset.AssetError(
            f"The rig {rig!r} of {asset.id} is built on the skeleton {skeleton!r} of {skeleton_asset.id}, which has no "
            f"skeleton file. Save it with Save Skeleton first.")
    if look is not None and not sources.look_fits():   # raises for a look the asset doesn't have
        raise bmaya.core.asset.AssetError(
            f"The look {look!r} of {asset.id} is not for the skeleton {skeleton!r} that the rig {rig!r} is built on.")
    # The skeleton goes into the namespace before the build, so the namespace is decided here. The rig's name is
    # the template's rigName, so this is RigModules' own default.
    namespace = namespace or f"{asset.name}_{rig}"
    # A namespace holds one rig (RigModules D54), and createRigFromTemplate refuses a second. Failing here keeps
    # the skeleton out of a namespace that can't take the build.
    if rigmodules.query.get_rigs(namespace):
        raise RuntimeError(f"Namespace {namespace!r} already holds a rig. Build into a new scene or another namespace.")

    parent_ref = sources.rig_record().parent
    parent = None if parent_ref is None else asset.resolve_rig(parent_ref)
    if parent is None:
        if parent_rig_root is not None:
            raise bmaya.core.asset.AssetError(
                f"The rig {rig!r} of {asset.id} attaches to no rig, so it takes no parent_rig_root. Set its parent "
                f"in {asset.path('riginfo', rig)}.")
        parent_root = None
    else:
        # A parent that has to be built comes from its latest publish when this rig was built from one (RigModules D81).
        parent_root = _find_or_build_parent(parent[0], parent[1], parent_rig_root, chain + ((asset.id, rig),),
                                            bmaya.core.asset.publishes.LATEST if publish is not None else None)
    try:
        rig_root = _build_rig_nodes(sources, look, namespace, template, skeleton_asset, skeleton, parent_root)
    except Exception as error:
        if parent_root is None:
            raise
        raise RuntimeError(f"The attachment {rig!r} of {asset.id} failed to build: {error} "
                           f"The parent rig {parent_root!r} is built and was left in the scene.") from error
    # The imports leave their nodes selected. A finished build starts with nothing selected.
    cmds.select(clear=True)
    # The build selects nothing, so the tracker would never see the new rig. It becomes the active rig.
    tracker = bmaya.maya.activerig.ActiveRigTracker.current()
    if tracker is not None:
        tracker.set_rig_root(rig_root)
    wearing = f" wearing the look {look!r}" if look is not None else " with no look"
    following = f", following {parent_root!r}" if parent_root is not None else ""
    published = f" from the publish {sources.rig_publish}" if sources.rig_publish else ""
    bmaya.core.log.info(f"Built the rig {rig!r} of {asset.id}{published} into namespace {namespace!r},{wearing}{following}.")
    return rig_root


def open_plugin_version() -> str | None:
    """The version of the loaded RigModules plugin, None when it is not loaded."""
    if not cmds.pluginInfo(bmaya.maya.devreload.PLUGIN_FILE, query=True, loaded=True):
        return None
    return cmds.pluginInfo(bmaya.maya.devreload.PLUGIN_FILE, query=True, version=True)


def _check_plugin_version(asset: bmaya.core.asset.Asset, sources: bmaya.core.asset.sources.Sources) -> None:
    """Fails a build from a publish made with a newer plugin than the open one, before anything is created: its
    template or files may use what this plugin does not know. A newer open plugin builds it through the update tables
    (RigModules D33), which the build does not need to announce. A publish that records no version builds."""
    for kind, name, publish_id in ((bmaya.core.asset.publishes.RIG, sources.rig, sources.rig_publish),
                                   (bmaya.core.asset.publishes.LOOK, sources.look, sources.look_publish)):
        if publish_id is None:
            continue
        made_with = bmaya.core.asset.publishes.info(asset, kind, name, publish_id).get("pluginVersion")
        have = open_plugin_version()
        if made_with and have:
            try:
                too_old = bmaya.core.asset.publishes.parse_version(have) < bmaya.core.asset.publishes.parse_version(made_with)
            except ValueError:
                continue
            if too_old:
                raise bmaya.core.asset.AssetError(
                    f"The publish {publish_id} of the {kind} {name!r} of {asset.id} was made with RigModules {made_with}, "
                    f"and the open plugin is {have}. Load a plugin of {made_with} or newer.")


def _find_or_build_parent(parent_asset: bmaya.core.asset.Asset, parent_rig: str, parent_rig_root: str | None,
                          chain: tuple[tuple[str, str], ...], publish: str | None = None) -> str:
    """The rig root of the rig an attachment follows (RigModules D55): the one given, else the scene's one rig of that
    asset id and rig name, else a new build of it. Several in the scene are an error, since the choice is the author's."""
    if parent_rig_root is not None:
        info = rigmodules.query.find_rig_info(parent_rig_root)
        if info is None:
            raise bmaya.core.asset.AssetError(f"parent_rig_root {parent_rig_root!r} is not a rig.")
        if (info.asset_id, info.rig_name) != (parent_asset.id, parent_rig):
            raise bmaya.core.asset.AssetError(
                f"parent_rig_root {parent_rig_root!r} is the rig {info.rig_name!r} of {info.asset_id}, but the rig "
                f"attaches to the rig {parent_rig!r} of {parent_asset.id}.")
        return info.rig_root
    candidates = [info.rig_root for info in rigmodules.query.get_rigs()
                  if (info.asset_id, info.rig_name) == (parent_asset.id, parent_rig)]
    if len(candidates) > 1:
        raise bmaya.core.asset.AssetError(
            f"The scene holds {len(candidates)} copies of the rig {parent_rig!r} of {parent_asset.id}: "
            f"{', '.join(candidates)}. Pass parent_rig_root to say which one to follow.")
    if candidates:
        return candidates[0]
    return _build_rig(parent_asset.id, parent_rig, None, None, None, chain, publish)


def _build_rig_nodes(sources: bmaya.core.asset.sources.Sources, look: str | None, namespace: str, template: str,
                     skeleton_asset: bmaya.core.asset.Asset, skeleton: str, parent_root: str | None) -> str:
    """The build proper: the skeleton's joints, the rig on them (following parent_root when it is given), the shape
    file and the look, each read from sources: the working files or a publish. Returns the rig root."""
    asset, rig = sources.asset, sources.rig
    joints = bmaya.core.asset.handlers.load(skeleton_asset, "skeleton", skeleton, namespace=namespace,
                                            path=sources.path("skeleton", skeleton))
    if not joints:
        raise RuntimeError(f"The skeleton {skeleton!r} of {skeleton_asset.id} has no joints.")
    flags = {"parentRig": parent_root} if parent_root is not None else {}
    if sources.file_exists("markers"):
        flags["markers"] = forward_slashes(sources.path("markers"))
    elif sources.rig_publish is not None:
        # A publish made before markers were copied into it. The working file is not used: it may have moved since.
        bmaya.core.log.warning(f"The publish {sources.rig_publish} of the rig {rig!r} of {asset.id} has no markers, so "
                               f"the rig is built with none. Publish the rig again to keep its markers.")
    cmds.createRigFromTemplate(*joints, template=forward_slashes(template), asset=asset.id, namespace=namespace, **flags)

    (rig_info,) = rigmodules.query.get_rigs(namespace)
    rig_root = rig_info.rig_root
    if sources.rig_publish is not None:
        cmds.setAttr(rig_root + ".publishVersion", sources.rig_publish, type="string")
    if sources.file_exists("shapes", rig):
        bmaya.core.asset.handlers.load(asset, "shapes", rig, rig_root=rig_root, path=sources.path("shapes", rig))
    if look is not None and sources.file_exists("model", look):
        apply_look(rig_root, look, sources.look_publish)   # records the look on the rig when it has a marked mesh
    return rig_root


def apply_look(node: str, look: str, publish: str | None = None) -> str | None:
    """Puts the rig that node belongs to in a look of its asset (RigModules D54): imports the look's model into the
    rig's namespace, then cmds.setRigLook loads the look's weight files onto the rig's joints, deletes the previous
    look's meshes and records the look on the rig's lookRoot. The new meshes join the rig's mesh layer and group. The
    controls and animation are not touched. A look that is not synced yet is synced first (source control), and then
    checked against the rig like any other. One undo step.

    Missing or mismatched weights never fail the build (RigModules D68). The model's meshes are matched to the weight
    files by meshId:
    - a marked mesh (it has a meshId) with a weight file has the file loaded;
    - a marked mesh with no weight file is bound whole to the rig's topmost skin joint (setRigLook rigidMesh), with a
      warning: it is tracked like the others, so it can be skinned in the rig and saved with Save Skin Weights;
    - an unmarked mesh joins the mesh layer and group but not the look, with a warning: mark it and save the model;
    - a weight file with no mesh in the model is skipped, with a warning that points to load_skin_weights_by_name.
    A look whose model has no marked mesh is imported that way and records no look, and None is returned.

    A weight file that no longer fits never fails the build (RigModules D70). setRigLook gives each mesh a result and
    this logs it: "loaded" is the file as saved; "folded" means a joint the file names is gone, so its weight went to
    the next skin joint up the skeleton; "rigid" means the topology changed or a joint could not be folded, so the mesh
    is bound whole to the topmost skin joint and is to be skinned again; a file saved from another skeleton (its
    skeletonHash is not the rig's, as after joints were added) is marked stale. Save the weights again to clear a
    stale or degraded file. A failed swap deletes everything the model import created. Raises AssetError for a look
    the asset doesn't have, one that doesn't fit the rig's skeleton, or one with no model.

    A look can name several skeletons (a body and its attachment, RigModules D55), with one model and one weights
    folder. Then the rig takes only the weight files saved from its own skeleton (the file's skeletonHash is the
    rig's), and only the marked meshes those files are for: the rest of the imported model's marked meshes are
    deleted, because they may be the other rig's and there is no telling which rig to bind them to. A file with no hash
    can't be placed on such a look, so it is an error.

    publish applies the look from a look publish and not from the working files (RigModules D81): a publish id or
    "latest". The look's model, weights, textures and look.json are then read from the publish folder, and its id is
    recorded as the look's publishVersion on the rig. The rig's own files are the publish it was built from when it has
    a publishVersion, so a look publish is checked against the rig publish and not the working rig.json.
    Returns the lookRoot node, or None when no look was recorded."""
    info = rigmodules.query.get_rig_info(node)
    asset = require_asset(info.asset_id)
    if publish is None and look in {entry.name for entry in asset.all_looks() if not entry.local}:
        asset.sync_look(look)   # before the scene is touched: a failed sync changes nothing
    rig = info.rig_name if info.rig_name in asset.rigs else None
    rig_publish = (info.publish_version if info.publish_version in bmaya.core.asset.publishes.list_ids(
        asset, bmaya.core.asset.publishes.RIG, rig) else None) if rig else None
    sources = bmaya.core.asset.sources.Sources.of(asset, rig, rig_publish, look, publish)
    sources.look_record()   # raises for a look the asset doesn't have
    if rig and not sources.look_fits():
        raise bmaya.core.asset.AssetError(
            f"The look {look!r} of {asset.id} is not for the skeleton that the rig {info.rig_name!r} is built on.")
    if not sources.file_exists("model", look):
        raise bmaya.core.asset.AssetError(f"The look {look!r} of {asset.id} has no model file. Save it first.")
    files = (bmaya.maya.assethandlers.RigSkinWeightsHandler.files(sources.path("weights", look))
             if sources.file_exists("weights", look) else [])
    spans = len(sources.look_record().skeletons) > 1
    if spans and files:
        files = _weight_files_of_rig(asset, look, info, files)
    file_ids = {rigmodules.skinweights.read_file_mesh_id(path): path for path in files}

    bmaya.maya.assethandlers.register()
    with undo_chunk("Apply Look"):
        model_nodes = bmaya.core.asset.handlers.load(asset, "model", look, namespace=info.namespace,
                                                     path=sources.path("model", look))
        try:
            mesh_nodes = [model_node for model_node in model_nodes if cmds.nodeType(model_node) == "transform"
                          and cmds.listRelatives(model_node, shapes=True, type="mesh", noIntermediate=True)]
            marked = {rigmodules.skinweights.get_mesh_id(mesh): mesh for mesh in mesh_nodes
                      if rigmodules.skinweights.get_mesh_id(mesh)}
            unmarked = [mesh for mesh in mesh_nodes if not rigmodules.skinweights.get_mesh_id(mesh)]
            weighted = [mesh_id for mesh_id in marked if mesh_id in file_ids]
            unweighted = [mesh_id for mesh_id in marked if mesh_id not in file_ids]
            orphans = sorted(set(file_ids) - set(marked))
            bare = []   # imported outside the look, like unmarked meshes, but with nothing to warn about
            if spans and file_ids:
                # A marked mesh with no file of this rig's may be the other rig's, and can't be bound: it goes.
                for mesh_id in unweighted:
                    cmds.delete(marked.pop(mesh_id))
                unweighted = []
            elif spans:
                # No weights for any skeleton yet: which rig a mesh is for can't be told, so each rig gets the whole
                # model bare and untracked, to skin its own meshes from.
                bmaya.core.log.warning(f"The look {look!r} names several skeletons and has no weights yet, so its "
                                       f"model was imported bare, outside the look. Skin each rig's meshes and save.")
                bare = [marked.pop(mesh_id) for mesh_id in unweighted]
                unweighted = []
            if unweighted:
                bmaya.core.log.warning(
                    f"The look {look!r} has no weight file for these meshes, so they were bound to the rig's top skin "
                    f"joint. Skin them and Save Skin Weights: {', '.join(marked[mesh_id] for mesh_id in unweighted)}")
            if unmarked:
                bmaya.core.log.warning(
                    f"These meshes of the look {look!r} have no meshId, so they are not part of the look. Mark them "
                    f"with Mark Meshes for Skinning and save the model: {', '.join(unmarked)}")
            if orphans:
                bmaya.core.log.warning(
                    f"The look {look!r} has weight files for meshes its model doesn't have, so they were skipped: "
                    + ", ".join(f"{os.path.basename(file_ids[mesh_id])} (meshId {mesh_id})" for mesh_id in orphans)
                    + ". If the meshes are there under another meshId, Load Skin Weights by Name matches them by name.")
            look_root = None
            if weighted or unweighted:
                flags = {"rigidMesh": [marked[mesh_id] for mesh_id in unweighted]} if unweighted else {}
                if weighted:
                    flags["mesh"] = [marked[mesh_id] for mesh_id in weighted]
                    flags["file"] = [forward_slashes(file_ids[mesh_id]) for mesh_id in weighted]
                status = bmaya.core.asset.lookstatus.LookStatus.parse(
                    cmds.setRigLook(info.rig_root, asset=asset.id, look=look, publishVersion=sources.look_publish or "", **flags))
                look_root = status.look_root
                _remember_look_status(info.rig_root, status)
                _log_look_status(look, info, status)
            elif not bare:
                bmaya.core.log.warning(f"The model of the look {look!r} has no mesh with a meshId"
                                       + (f" for the rig {info.rig_name!r}" if spans else "")
                                       + ", so no look was recorded on the rig.")
        except Exception:
            # The import is not part of setRigLook's undo, so a failed swap takes out everything the import made.
            for model_node in model_nodes:
                if cmds.objExists(model_node):
                    cmds.delete(model_node)
            raise
        # setRigLook renamed the meshes after their files, so they are found again by id.
        wanted = set(weighted) | set(unweighted)
        new_meshes = [mesh for mesh_id, mesh in rigmodules.skinweights.get_meshes(info.namespace).items() if mesh_id in wanted]
        new_meshes += unmarked + bare
        rigmodules.displaylayers.add_meshes(info.rig_root, new_meshes)
        rigmodules.groups.parent_meshes(info.rig_root, new_meshes)
        _apply_textures(look, sources.path("textures", look), info.namespace)
        cmds.select(clear=True)   # inside the chunk, so an undo takes the whole apply and not just the selection
    if look_root is not None:
        bmaya.core.log.info(f"Put the rig {info.rig_name!r} of {asset.id} in the look {look!r}.")
    return look_root


def _apply_textures(look: str, folder: str, namespace: str) -> None:
    """Builds the look's shading from the textures.json in its textures folder, when it has one
    (bmaya.maya.assettextures). A problem with the file is a warning: the look still goes on, with the meshes unshaded."""
    path = bmaya.core.asset.textures.get_path(folder)
    if not os.path.isfile(path):
        return
    try:
        report = bmaya.maya.assettextures.apply(bmaya.core.asset.textures.read(path),
                                                rigmodules.skinweights.get_meshes(namespace), folder, namespace)
    except bmaya.core.asset.textures.TexturesError as error:
        bmaya.core.log.warning(f"The textures of the look {look!r} were not applied: {error}")
        return
    _log_texture_report(look, report)


def _log_texture_report(look: str, report: bmaya.maya.assettextures.ApplyReport) -> None:
    if report.unlisted:
        bmaya.core.log.warning(f"The textures file of the look {look!r} has no entry for: {', '.join(report.unlisted)}. "
                               f"Save Textures from a rig that has them.")
    if report.orphans:
        bmaya.core.log.warning(f"The textures file of the look {look!r} has entries for meshes the rig doesn't have: "
                               f"{', '.join(report.orphans)}.")
    if report.missing_files:
        bmaya.core.log.warning(f"The look {look!r} names texture files that are not in its textures folder: "
                               f"{', '.join(report.missing_files)}.")


def save_textures(node: str, look: str | None = None, copy_in: bool = False) -> str:
    """Records the shading of the rig's meshes as the look's textures.json: which image goes on which mesh (by meshId)
    and what it is for. look is as in save_skin_weights. An image outside the look's textures folder is an error
    unless copy_in=True copies it in. Returns the file."""
    info = rigmodules.query.get_rig_info(node)
    asset = require_asset(info.asset_id)
    look = _require_look(asset, info.rig_name, look, _worn_look(info))
    folder = asset.path("textures", look)
    texture_map = bmaya.maya.assettextures.read_scene(rigmodules.skinweights.get_meshes(info.namespace), folder, copy_in)
    path = bmaya.maya.assettextures.save_file(asset, look, texture_map)
    bmaya.core.log.info(f"Saved the textures of {asset.id} look {look!r}: {path}")
    return path


def import_textures(node: str, material: str, sources: dict[str, str], look: str | None = None,
                    meshes: list[str] | None = None, packing=None, adjust=None
                    ) -> bmaya.maya.assettextures.ApplyReport:
    """Brings images into the look's textures folder under the naming convention,
    <asset>_<look>_<material>_<kind>.<extension> (bmaya.core.asset.textures.import_images), maps them in the look's
    textures file and builds the rig's shading from it. material names the material (body, head, ...): a look with
    several imports each under its own name. sources maps an image kind (albedo, normal, rough, metal, ao, emission,
    opacity, packed) to a file. A packed image holds several values, one per channel, and packing says which slot
    reads which channel (a name from bmaya.core.asset.textures.PACKINGS, or a dict of slot -> Slot, which can also
    aim a slot at the alpha of the albedo). adjust maps a slot to the invert, scale or offset to put on it. Both work
    on the material's existing images, so sources can be empty. The material is worn by meshes (transforms in the
    rig's namespace, every marked mesh of the rig when left out), and it keeps the slots the import doesn't set. Other materials and the meshes that wear them are
    left as they are, and a mesh named here moves to this material. look is as in save_skin_weights. Raises
    TexturesError before a file is touched for a bad image or material name, and AssetError for a mesh with no
    meshId. Returns what load_textures does."""
    info = rigmodules.query.get_rig_info(node)
    asset = require_asset(info.asset_id)
    look = _require_look(asset, info.rig_name, look, _worn_look(info))
    in_rig = rigmodules.skinweights.get_meshes(info.namespace)
    if meshes is None:
        chosen = dict(in_rig)
    else:
        chosen = {}
        for mesh in meshes:
            mesh_id = rigmodules.skinweights.get_mesh_id(mesh)
            if not mesh_id or mesh_id not in in_rig:
                raise bmaya.core.asset.AssetError(f"{mesh} is not a marked mesh of the rig {info.rig_name!r}.")
            chosen[mesh_id] = mesh
    if not chosen:
        raise bmaya.core.asset.AssetError(f"The rig {info.rig_name!r} has no marked mesh to put the images on.")
    texture_map = bmaya.core.asset.textures.import_images(
        asset, look, material, sources, {mesh_id: _short_node_name(mesh) for mesh_id, mesh in chosen.items()}, packing,
        adjust)
    path = bmaya.maya.assettextures.save_file(asset, look, texture_map)
    bmaya.core.log.info(f"Imported {len(sources)} image(s), {len(packing or {})} channel setting(s) and "
                        f"{len(adjust or {})} adjustment(s) as the material {material!r} of {asset.id} look {look!r}: "
                        f"{path}")
    return load_textures(node, look)


Packing = typing.Literal["", "orm", "gltf", "metalSmooth"]
ChannelFrom = typing.Literal["", "packed.r", "packed.g", "packed.b", "packed.a", "albedo.a"]
Toggle = typing.Literal["", "yes", "no"]
PACKED_SLOTS = ("occlusion", "roughness", "metalness", "opacity")   # the single values the form can aim at a channel


@dataclasses.dataclass
class TextureFiles:
    """The form of Import Textures: the material's name, and a file for each kind of image. An empty file is left as it
    is, so a later import can add a kind to a material.

    packed is one image with several values in its channels. packing picks a layout that sets the channels: orm
    (occlusion, roughness, metalness in R, G, B), gltf (roughness G, metalness B) or metalSmooth (metalness R,
    smoothness in A). Each <slot>_from sets one slot by hand and wins over the packing: packed.g reads the green
    channel of the packed image, albedo.a the alpha of the albedo. <slot>_invert, <slot>_scale and <slot>_offset adjust
    what the slot reads (value * scale + offset, after an invert) for the settings that are filled in; a slot the
    material already has can be adjusted with no image at all."""

    material: str = ""
    albedo: ImagePath = ImagePath("")
    normal: ImagePath = ImagePath("")
    rough: ImagePath = ImagePath("")
    metal: ImagePath = ImagePath("")
    ao: ImagePath = ImagePath("")
    emission: ImagePath = ImagePath("")
    opacity: ImagePath = ImagePath("")
    packed: ImagePath = ImagePath("")
    packing: Packing = ""
    occlusion_from: ChannelFrom = ""
    occlusion_invert: Toggle = ""
    occlusion_scale: str = ""
    occlusion_offset: str = ""
    roughness_from: ChannelFrom = ""
    roughness_invert: Toggle = ""
    roughness_scale: str = ""
    roughness_offset: str = ""
    metalness_from: ChannelFrom = ""
    metalness_invert: Toggle = ""
    metalness_scale: str = ""
    metalness_offset: str = ""
    opacity_from: ChannelFrom = ""
    opacity_invert: Toggle = ""
    opacity_scale: str = ""
    opacity_offset: str = ""


def _form_channels(answer: TextureFiles) -> tuple[dict[str, bmaya.core.asset.textures.Slot] | None, dict | None]:
    """The packing and the adjustments a filled-in TextureFiles asks for (import_textures' packing and adjust).
    Raises TexturesError for a scale or offset that isn't a number."""
    textures = bmaya.core.asset.textures
    packing: dict[str, textures.Slot] = dict(textures.PACKINGS[answer.packing]) if answer.packing else {}
    adjust: dict[str, dict] = {}
    for slot in PACKED_SLOTS:
        source = getattr(answer, slot + "_from")
        if source:
            image, channel = source.split(".")
            packing[slot] = textures.Slot("" if image == textures.PACKED_WORD else image, channel)
        changes: dict = {}
        if getattr(answer, slot + "_invert"):
            changes["invert"] = getattr(answer, slot + "_invert") == "yes"
        for key in ("scale", "offset"):
            text = getattr(answer, f"{slot}_{key}").strip()
            if text:
                try:
                    changes[key] = float(text)
                except ValueError:
                    raise textures.TexturesError(f"The {key} of the {slot} is {text!r}: use a number.") from None
        if changes:
            adjust[slot] = changes
    return packing or None, adjust or None


def ask_and_import_textures(rig_root: str, look: str | None = None,
                            prompter: bmaya.core.prompts.Prompter | None = None
                            ) -> bmaya.maya.assettextures.ApplyReport | None:
    """Asks for the material's name and the image file of each slot (a form with a Browse button for each), then
    import_textures them for the rig's selected meshes. The selection is the meshes that wear the material, so it is
    required: the head and the body are imported one after the other, each with its own meshes selected. Returns None
    when cancelled. Raises AssetError, before asking, when no mesh of the rig is selected."""
    info = rigmodules.query.get_rig_info(rig_root)
    chosen = set(cmds.ls(selection=True, long=True) or []) & set(rigmodules.skinweights.get_meshes(info.namespace).values())
    if not chosen:
        raise bmaya.core.asset.AssetError("Select the meshes that wear these textures first (the head, or the body and "
                                          "its props), then import them.")
    answer = bmaya.core.prompts.or_current(prompter).ask_form("Import Textures", TextureFiles())
    if answer is None:
        return None
    textures = bmaya.core.asset.textures
    sources = {word: str(path) for word, path in dataclasses.asdict(answer).items()
               if (word in textures.FILE_SLOTS or word == textures.PACKED_WORD) and path}
    packing, adjust = _form_channels(answer)
    return import_textures(rig_root, answer.material.strip(), sources, look, sorted(chosen), packing, adjust)


def import_textures_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> None:
    """Import Textures for the active rig: asks which look when the rig can wear several."""
    rig = bmaya.maya.activerig.get_active_rig()
    look, cancelled = _ask_rig_look(bmaya.core.prompts.or_current(prompter), "Import Textures", rig)
    if not cancelled:
        ask_and_import_textures(rig.rig_root, look, prompter)


def _short_node_name(node: str) -> str:
    return bmaya.core.nodenames.leaf_name(node)


def load_textures(node: str, look: str | None = None) -> bmaya.maya.assettextures.ApplyReport:
    """Builds the rig's shading from the look's textures.json again, replacing what an earlier load built. Returns what
    it did. Raises AssetError when the look has no textures file."""
    info = rigmodules.query.get_rig_info(node)
    asset = require_asset(info.asset_id)
    look = _require_look(asset, info.rig_name, look, _worn_look(info))
    folder = asset.path("textures", look)
    path = bmaya.core.asset.textures.get_path(folder)
    if not os.path.isfile(path):
        raise bmaya.core.asset.AssetError(f"The look {look!r} of {asset.id} has no textures file. Save Textures first.")
    with undo_chunk("Load Textures"):
        report = bmaya.maya.assettextures.apply(bmaya.core.asset.textures.read(path),
                                                rigmodules.skinweights.get_meshes(info.namespace), folder, info.namespace)
    _log_texture_report(look, report)
    return report


# What the last apply_look did with each mesh, per rig, for the Asset Editor (RigModules D70). Memory only: the status is
# computed by each build and never saved (D44), so a scene that was not built here shows none. Keyed by the rig root's
# uuid, which survives a rename and is new in a new scene.
_LOOK_STATUS: dict[str, bmaya.core.asset.lookstatus.LookStatus] = {}


def _status_key(rig_root: str) -> str:
    return cmds.ls(rig_root, uuid=True)[0]


def _remember_look_status(rig_root: str, status: bmaya.core.asset.lookstatus.LookStatus) -> None:
    _LOOK_STATUS[_status_key(rig_root)] = status


def get_look_status(rig_root: str) -> bmaya.core.asset.lookstatus.LookStatus | None:
    """What the last apply_look did with each of the rig's meshes, less the meshes whose weights were saved since, or
    None when the rig was not put in a look in this session."""
    if not cmds.objExists(rig_root):
        return None
    return _LOOK_STATUS.get(_status_key(rig_root))


def _forget_saved_meshes(rig_root: str, mesh_ids: set[str]) -> None:
    """A weight save wrote these meshes' files from the scene, so they match them again."""
    status = get_look_status(rig_root)
    if status is not None:
        _remember_look_status(rig_root, status.saved(mesh_ids))


def _log_look_status(look: str, info: rigmodules.query.RigInfo, status: bmaya.core.asset.lookstatus.LookStatus) -> None:
    """Logs what cmds.setRigLook did with each mesh (RigModules D70). A mesh that is not "loaded" is a warning with its
    reasons, because "rigid" is a quiet failure: the mesh exports skinned to the root. A stale file or look is a
    warning too, with what to do."""
    for mesh in status.meshes:
        if mesh.result != bmaya.core.asset.lookstatus.LOADED:
            bmaya.core.log.warning(f"The look {look!r}: {mesh.mesh_name} was {mesh.result}. " + " ".join(f"{reason[:1].upper()}{reason[1:]}." for reason in mesh.reasons)
                                   + " Skin it, then Save Skin Weights.")
    stale = [mesh.mesh_name for mesh in status.meshes if mesh.stale_skeleton]
    if stale:
        bmaya.core.log.warning(f"The look {look!r} has weight files saved from another skeleton than the rig {info.rig_name!r} "
                               f"(skeleton hash {info.skeleton_hash}): {', '.join(stale)}. Save Skin Weights to clear this.")


def _weight_files_of_rig(asset: bmaya.core.asset.Asset, look: str, info: rigmodules.query.RigInfo,
                         files: list[str]) -> list[str]:
    """The weight files of a look that spans several skeletons which belong to a rig: the ones saved from its
    skeleton, by the file's skeletonHash against the rig's. A file with no hash is an error, since which skeleton it
    is for can't be told."""
    mine = []
    for path in files:
        skeleton_hash = rigmodules.skinweights.read_file_skeleton_hash(path)
        if not skeleton_hash:
            raise bmaya.core.asset.AssetError(
                f"The look {look!r} of {asset.id} names several skeletons, and the weight file {path} has no "
                f"skeletonHash to say which one it is for. Save the weights again from a built rig.")
        if skeleton_hash == info.skeleton_hash:
            mine.append(path)
    if not mine:
        raise bmaya.core.asset.AssetError(
            f"The look {look!r} of {asset.id} has no weight file for the skeleton of the rig {info.rig_name!r} "
            f"(skeleton hash {info.skeleton_hash}).")
    return mine


def save_rig(node: str, prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Saves the open scene as the rig file of the rig node's asset and rig. Without an asset folder, asks
    for a file. Returns the path, or None when cancelled."""
    info = rigmodules.query.get_rig_info(node)
    asset = find_asset(info.asset_id)
    if asset is None:
        path = bmaya.core.prompts.or_current(prompter).ask_file("Save Rig", SCENE_FILTER, save=True)
        if path:
            cmds.file(rename=path)
            cmds.file(save=True, type="mayaAscii", force=True)
        return path

    if info.rig_name not in asset.rigs:
        raise bmaya.core.asset.AssetError(f"{asset.id} has no rig {info.rig_name!r}. Add it with New Rig first.")
    bmaya.maya.assethandlers.register()
    path = bmaya.core.asset.handlers.save(asset, "rig", info.rig_name)
    bmaya.core.log.info(f"Saved the rig {info.rig_name!r} of {asset.id}: {path}")
    return path


def save_control_shapes(node: str, prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Saves the rig's control shapes to its asset's shape file, or to a file the user picks when the asset
    folder doesn't exist. Returns the path, or None when cancelled."""
    info = rigmodules.query.get_rig_info(node)
    asset = find_asset(info.asset_id)
    if asset is None:
        path = bmaya.core.prompts.or_current(prompter).ask_file("Save Control Shapes", SHAPES_FILTER, save=True)
        if path:
            cmds.saveRigControlShapes(info.rig_root, file=path)
        return path

    bmaya.maya.assethandlers.register()
    path = bmaya.core.asset.handlers.save(asset, "shapes", info.rig_name, rig_root=info.rig_root)
    bmaya.core.log.info(f"Saved the control shapes of the rig {info.rig_name!r} of {asset.id}: {path}")
    return path


def load_control_shapes(node: str, prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Loads the rig's control shapes from its asset's shape file, or from a file the user picks when the
    asset folder doesn't exist. Returns the path, or None when cancelled."""
    info = rigmodules.query.get_rig_info(node)
    asset = find_asset(info.asset_id)
    if asset is None:
        path = bmaya.core.prompts.or_current(prompter).ask_file("Load Control Shapes", SHAPES_FILTER, save=False)
        if path:
            cmds.loadRigControlShapes(info.rig_root, file=path)
        return path

    bmaya.maya.assethandlers.register()
    bmaya.core.asset.handlers.load(asset, "shapes", info.rig_name, rig_root=info.rig_root)
    return asset.path("shapes", info.rig_name)


def library_meta(asset: bmaya.core.asset.Asset, scope: list[str], tags: typing.Sequence[str] = (),
                 description: str = "") -> dict:
    """The part of a library file's meta that the caller gives (RigModules D51): the author (the OS user), the rig's
    name as the template, the name of the skeleton the rig is built on when the asset says, and the tags and
    description when there are any. The rig fills the asset id, rig name, skeleton hash, plugin version and date
    itself (RigModules D54): the hash, not the skeleton's name, is what says two files are for one skeleton."""
    rig = rigmodules.query.get_rig_info(scope[0]).rig_name
    meta = {"author": bmaya.core.asset.library.login(), "template": rig}
    if asset.exists() and rig in asset.rigs:
        meta["skeleton"] = asset.rig(rig).skeleton.name
    if tags:
        meta["tags"] = list(tags)
    if description:
        meta["description"] = description
    return meta


def save_pose(asset_id: str, name: str, scope: list[str], tags: typing.Sequence[str] = (), description: str = "") -> str:
    """Saves the pose of scope (a rig root, or controls of one rig) to the own library of the current user for the
    scope's rig of the asset, as <name>.controlpose.json in its controlposes folder (RigModules D51, D54). No source
    control and no permission: a pose reaches the rig's Approved library by being published. An existing file is
    versioned first. Returns the path."""
    asset = bmaya.core.asset.Asset(asset_id)
    rig = rigmodules.query.get_rig_info(scope[0]).rig_name
    folder = bmaya.core.asset.library.user_source(asset, rig).folders[bmaya.core.asset.library.POSE]
    path = bmaya.maya.assethandlers.save_control_file(
        bmaya.maya.assethandlers.ControlPoseHandler(), asset, rig, "controlposes", name, folder=folder,
        scope=scope, meta=library_meta(asset, scope, tags, description))
    bmaya.core.log.info(f"Saved pose {name!r} of {asset.id}: {path}")
    return path


def save_animation(asset_id: str, name: str, scope: list[str], start_frame: int, end_frame: int,
                   tags: typing.Sequence[str] = (), description: str = "") -> str:
    """Saves the keys of scope (a rig root, or controls of one rig) over start_frame to end_frame to the own library
    of the current user for the scope's rig of the asset, as <name>.controlanim.json in its controlanims folder (a
    ControlAnim, RigModules D42, D51). An existing file is versioned first. Returns the path."""
    asset = bmaya.core.asset.Asset(asset_id)
    rig = rigmodules.query.get_rig_info(scope[0]).rig_name
    folder = bmaya.core.asset.library.user_source(asset, rig).folders[bmaya.core.asset.library.ANIMATION]
    path = bmaya.maya.assethandlers.save_control_file(
        bmaya.maya.assethandlers.ControlAnimHandler(), asset, rig, "controlanims", name, folder=folder,
        scope=scope, start_frame=start_frame, end_frame=end_frame, meta=library_meta(asset, scope, tags, description))
    bmaya.core.log.info(f"Saved animation {name!r} of {asset.id} on frames {start_frame} to {end_frame}: {path}")
    return path


def save_skeleton_export(asset_id: str, rig_root: str) -> tuple[str, str]:
    """Writes the skeleton export of the rig's skeleton, the skeleton asset source for the engine, and its bone map
    into that skeleton's exports folder (skeletons/<skeleton>/exports, in the asset that holds the skeleton). Returns
    the FBX and the bone map."""
    asset = require_asset(asset_id)
    rig = rigmodules.query.get_rig_info(rig_root).rig_name
    fbx, bone_map = bmaya.maya.assethandlers.save_skeleton_export(asset, rig, rig_root)
    bmaya.core.log.info(f"Saved the skeleton export of the rig {rig!r} of {asset.id}: {fbx}")
    return fbx, bone_map


def check_clip_skeleton(asset_id: str, rig: str, fbx: str) -> None:
    """Checks that the animation FBX has the joint names and parents of the skeleton export of the rig's skeleton.
    Raises FileNotFoundError when there is no skeleton export, and ValueError naming every joint that differs."""
    asset = require_asset(asset_id)
    skeleton = bmaya.maya.assethandlers.get_skeleton_export_path(asset, rig)
    if not os.path.isfile(skeleton):
        raise FileNotFoundError(f"The rig {rig!r} of {asset.id} has no skeleton export at {skeleton}. Save it with "
                                f"Save Skeleton Export first.")
    rigmodules.jointclip.check_skeleton_match(fbx, skeleton)
    bmaya.core.log.info(f"{fbx} matches the skeleton of the rig {rig!r} of {asset.id}.")


def set_clip_properties(fbx: str, **changes) -> bmaya.core.asset.animproperties.AnimProperties:
    """Changes fields of the engine properties beside the clip's FBX (loop, root_motion, additive, events, curves),
    starting from the defaults when it has none. Returns the new properties."""
    path = bmaya.core.asset.animproperties.get_path(fbx)
    current = bmaya.core.asset.animproperties.read(path) if os.path.isfile(path) else bmaya.core.asset.animproperties.AnimProperties()
    properties = dataclasses.replace(current, **changes)
    bmaya.core.asset.animproperties.write(path, properties)
    bmaya.core.log.info(f"Saved the clip properties: {path}")
    return properties


def save_skin_weights(node: str, look: str | None = None,
                      prompter: bmaya.core.prompts.Prompter | None = None) -> list[str] | None:
    """Saves the weights of every skinned mesh in the rig's namespace to a look's weights folder in its asset, or to
    a folder the user picks when the asset folder doesn't exist. Skin weights belong to a look, and a built rig
    records the look it wears (RigModules D54), so look is only an override: the rig's look when left out, else the
    asset's only look for the rig's skeleton, and an error when it has several. Returns the files written, or None
    when cancelled."""
    info = rigmodules.query.get_rig_info(node)
    asset = find_asset(info.asset_id)
    handler = bmaya.maya.assethandlers.RigSkinWeightsHandler()
    if asset is None:
        folder = _ask_folder(bmaya.core.prompts.or_current(prompter), "Save Skin Weights: pick the weights folder")
        if not folder:
            return None
        written = handler.save(None, folder, namespace=info.namespace)
        _warn_unsaved_weights(folder, info)
        _forget_saved_meshes(info.rig_root, _skinned_mesh_ids(info))
        return written

    look = _require_look(asset, info.rig_name, look, _worn_look(info))
    bmaya.maya.assethandlers.register()
    path = bmaya.core.asset.handlers.save(asset, "weights", look, namespace=info.namespace)
    bmaya.core.log.info(f"Saved the skin weights of {asset.id} look {look!r}: {path}")
    written = handler.files(path)
    _warn_unsaved_weights(path, info)
    _forget_saved_meshes(info.rig_root, _skinned_mesh_ids(info))
    return written


def _skinned_mesh_ids(info: rigmodules.query.RigInfo) -> set[str]:
    """The meshIds of the meshes skinned in the rig's namespace: the ones a weight save writes."""
    return {rigmodules.skinweights.get_mesh_id(mesh) for mesh in rigmodules.skinweights.get_skinned_meshes(info.namespace)}


def publish_rig(asset_id: str, rig: str, prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Publishes the rig of the asset (RigModules D70): a new publish folder with copies of its inputs. A rig that was
    published before is checked against that publish, its baseline, and a skeleton that removed a joint or changed a
    parent, name, rest or rotate order is listed and needs the user to accept it. A rig with no publish is a draft and
    is never refused. Returns the folder, or None when the user declined."""
    asset = require_asset(asset_id)
    changes = bmaya.core.asset.publishing.rig_breaking_changes(asset, rig)
    if changes and not bmaya.core.prompts.or_current(prompter).confirm(
            "Publish Rig", f"The skeleton of {rig!r} breaks the last publish. Animation, other rigs and exports may depend on it:\n"
            + "\n".join(changes), accept="Publish Anyway"):
        return None
    scene_rig = next((info for info in rigmodules.query.get_rigs() if info.asset_id == asset.id and info.rig_name == rig), None)
    data = ({"pluginVersion": scene_rig.plugin_version, "rigVersion": scene_rig.rig_version,
             "skeletonHash": scene_rig.skeleton_hash, "markersHash": scene_rig.markers_hash} if scene_rig else {})
    folder = bmaya.core.asset.publishing.publish_rig(asset, rig, acknowledged=True, data=data)
    bmaya.core.log.info(f"Published the rig {rig!r} of {asset.id}: {folder}")
    return folder


def publish_look(rig_root: str, look: str | None = None) -> str:
    """Publishes a look of the rig's asset from the rig in the scene (RigModules D70). The rig must wear the look, and
    every mesh must read as loaded and not stale in the look status: a mesh that was folded, bound rigid or saved from
    another skeleton blocks the publish until its weights are saved (or skinned and saved). Raises AssetError naming
    every blocker, with nothing written. look is the rig's look when left out. Returns the folder."""
    info = rigmodules.query.get_rig_info(rig_root)
    asset = require_asset(info.asset_id)
    look = look or (info.look.name if info.look else None)
    if look is None:
        raise bmaya.core.asset.AssetError(f"The rig {info.rig_name!r} wears no look, so there is none to publish.")
    blockers = bmaya.core.asset.publishing.look_blockers(get_look_status(rig_root), info.look.name if info.look else None, look)
    if blockers:
        raise bmaya.core.asset.AssetError(f"The look {look!r} of {asset.id} can't be published: " + " ".join(blockers))
    folder = bmaya.core.asset.publishing.publish_look(
        asset, look, {"rig": info.rig_name, "skeletonHash": info.skeleton_hash, "pluginVersion": info.plugin_version})
    bmaya.core.log.info(f"Published the look {look!r} of {asset.id}: {folder}")
    return folder


def _warn_unsaved_weights(folder: str, info: rigmodules.query.RigInfo) -> None:
    """Warns about weight files in the folder that the save did not write (their mesh is not skinned in the rig) and
    that carry another skeleton's hash: they stay stale, and fail the next load of the look. Nothing is deleted, since
    the mesh may be skinned in another rig of a look that spans several."""
    saved_ids = _skinned_mesh_ids(info)
    stale = [path for path in bmaya.maya.assethandlers.RigSkinWeightsHandler.files(folder)
             if rigmodules.skinweights.read_file_mesh_id(path) not in saved_ids
             and rigmodules.skinweights.read_file_skeleton_hash(path) not in ("", None, info.skeleton_hash)]
    if stale:
        bmaya.core.log.warning(
            f"These weight files were not saved, because their meshes are not skinned in the rig {info.rig_name!r}, and "
            f"they carry another skeleton's hash: {', '.join(os.path.basename(path) for path in stale)}. Skin the "
            f"meshes and save again, or delete the files if they are not needed.")


def load_skin_weights(node: str, look: str | None = None,
                      prompter: bmaya.core.prompts.Prompter | None = None, by_name: bool = False) -> list[str] | None:
    """Loads the weights in a look's weights folder onto the meshes in the rig's namespace, matched by meshId, or
    from a folder the user picks when the asset folder doesn't exist. look is as in save_skin_weights. Returns the
    meshes loaded, or None when cancelled.

    by_name matches each file to the mesh with the file's meshName instead, and gives the mesh the file's meshId
    (RigModules D68): the repair when the weights were saved against meshes whose ids have changed since. Save the
    model afterwards so the next build matches them by meshId."""
    info = rigmodules.query.get_rig_info(node)
    asset = find_asset(info.asset_id)
    title = "Load Skin Weights by Name" if by_name else "Load Skin Weights"
    if asset is None:
        folder = _ask_folder(bmaya.core.prompts.or_current(prompter), f"{title}: pick the weights folder")
        handler = bmaya.maya.assethandlers.RigSkinWeightsHandler()
        return handler.load(None, folder, namespace=info.namespace, by_name=by_name) if folder else None

    look = _require_look(asset, info.rig_name, look, _worn_look(info))
    bmaya.maya.assethandlers.register()
    return bmaya.core.asset.handlers.load(asset, "weights", look, namespace=info.namespace, by_name=by_name)


def get_rig_looks(asset: bmaya.core.asset.Asset, rig: str) -> list[str]:
    """The looks of the asset that a rig can wear: those whose look.json names the rig's skeleton. Every look when
    the asset has no such rig (a rig built from a template that was never added to the asset)."""
    if rig not in asset.rigs:
        return asset.looks
    return [look for look in asset.looks if asset.look_fits(look, rig)]


def list_rig_looks(asset: bmaya.core.asset.Asset, rig: str) -> list[bmaya.core.asset.AssetLook]:
    """The looks a rig can wear, local or not (RigModules D54 phase 6). A local look is listed when its look.json names
    the rig's skeleton (every one when the asset has no such rig). A look that is not synced can't be read, so it is
    listed as a name and its fit is checked when it is synced, by apply_look."""
    fitting = set(get_rig_looks(asset, rig))
    return [entry for entry in asset.all_looks() if entry.name in fitting or not entry.local]


def _worn_look(info: rigmodules.query.RigInfo) -> str | None:
    """The name of the look the rig wears when it is a look of the rig's own asset, else None."""
    return info.look.name if info.look is not None and info.look.asset_id == info.asset_id else None


def _require_look(asset: bmaya.core.asset.Asset, rig: str, look: str | None, worn: str | None = None) -> str:
    """look when given and the asset has it, else the look the rig wears (worn), else the one look the rig can wear.
    Raises AssetError otherwise."""
    look = look or worn
    if look is not None:
        asset.look(look)   # raises for a look the asset doesn't have
        return look
    looks = get_rig_looks(asset, rig)
    if len(looks) != 1:
        raise bmaya.core.asset.AssetError(
            f"{asset.id} has {len(looks)} looks for the rig {rig!r} ({', '.join(looks) or 'none'}): say which look. "
            f"Add one with New Look when it has none.")
    return looks[0]


def mark_meshes_for_skinning(new_ids: bool = False) -> list[str]:
    """Gives every selected mesh a meshId, the id its weight files are matched by. A mesh keeps the id it has
    unless new_ids, which a duplicated mesh needs. Returns the ids. The log says how many ids were new and how many
    were kept, so marking meshes that already have ids doesn't look like it did nothing."""
    before = {cmds.getAttr(plug) for plug in cmds.ls("*.meshId") or []}
    ids = cmds.setRigMeshId(newId=new_ids) or []
    if new_ids:
        bmaya.core.log.info(f"{len(ids)} mesh(es) given new ids.")
    else:
        kept = sum(1 for mesh_id in ids if mesh_id in before)
        bmaya.core.log.info(f"{len(ids)} mesh(es) marked for skinning: {len(ids) - kept} new id(s), "
                            f"{kept} already had one and kept it.")
    return ids


def smooth_skin_weights(iterations: int = 3, strength: float = 1.0) -> int:
    """Smooths the skin weights of the selected vertices, or of every vertex of a selected mesh: each vertex becomes the
    average of itself and its neighbors, `iterations` times, and `strength` is how far each pass goes (RigModules D64).
    Locked influences and the skinCluster's maximum influences are kept. One undo step. Returns the number of vertices
    that changed."""
    changed = cmds.smoothSkinWeights(iterations=iterations, strength=strength)
    bmaya.core.log.info(f"Smoothed the skin weights of {changed} vertex(es).")
    return changed


def prune_to_max_influences(max_influences: int = 4) -> int:
    """Limits every vertex of the selected skinned meshes to its `max_influences` largest weights and normalizes what
    is left (RigModules `pruneToMaxInfluences`). Locked influences are pruned like any other, and the skinCluster's own
    maximum is not changed. One undo step. Returns the number of vertices that changed."""
    changed = cmds.pruneToMaxInfluences(maxInfluences=max_influences)
    bmaya.core.log.info(f"Pruned {changed} vertex(es) to at most {max_influences} influences.")
    return changed


def bake_delta_mush_to_skin_cluster(smoothing_iterations: int = 10, smoothing_step: float = 0.5, envelope: float = 1.0,
                                    weight_smoothness: float = 0.25, pose_angle: float = 30.0) -> int:
    """Rewrites the skin weights of the selected skinned meshes so linear blend skinning comes close to what a delta mush
    would make of it (RigModules D83): a first pass of clean weights from a rough skin. It reads the skeleton and the
    current weights, poses the skeleton in pure math, and only sets weights, so nothing in the scene is animated or
    changed besides the weights. The rig is found from the meshes' influences. `smoothing_iterations` and
    `smoothing_step` describe the delta mush to match, `envelope` is how far the weights move toward the solution,
    `weight_smoothness` blends the change across neighbors and `pose_angle` is the joint turn, in degrees, the solve
    samples. Locked influences and the skinCluster's maximum influences are kept. One undo step. Returns the number of
    vertices that changed."""
    changed = cmds.bakeDeltaMushToSkinCluster(
        smoothingIterations=smoothing_iterations, smoothingStep=smoothing_step, envelope=envelope,
        weightSmoothness=weight_smoothness, poseAngle=pose_angle)
    bmaya.core.log.info(f"Baked a delta mush into the skin weights of {changed} vertex(es).")
    return changed


def activate_skin_brush(operation: str | None = None, radius: float | None = None, strength: float | None = None) -> str:
    """Makes the RigModules skin brush the active tool and returns the context's name (RigModules D65). Drag over the
    selected skinned meshes to paint: the weights under the brush are smoothed, the radius is a length over the mesh
    surface, Ctrl + drag resizes it, holding still repeats the dab, and one stroke is one undo step. The context is
    made the first time and kept, so the radius and strength a user set stay between activations; the arguments
    change them. Needs a GUI Maya, because Maya creates no contexts without one."""
    session = bmaya.maya.skinbrush.SkinBrushSession()
    session.apply(operation=operation, radius=radius, strength=strength)
    return session.activate()


# ---- menu entry points ---------------------------------------------------------------------
# Each takes its scope from the session (the active rig, the selection, the playback range) and asks for the rest
# through a Prompter: the one passed in, else the session's (bmaya.core.prompts.current()). Batch jobs call the
# plain functions above instead.

def new_project_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Asks for a folder and makes it a project. Returns the folder, or None when cancelled."""
    folder = _ask_folder(bmaya.core.prompts.or_current(prompter), "New Project: pick the project folder")
    if folder:
        project = bmaya.core.asset.Project.create(folder)
        bmaya.core.log.info(f"Created {project.root}")
        return project.root
    return None


def new_asset_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Asks for the new asset's id and type and makes it. Returns the id, or None when cancelled. It never offers the
    Asset Editor's asset: the id is a new one."""
    prompter = bmaya.core.prompts.or_current(prompter)
    asset_id = _ask_asset_id(prompter, "New Asset", "Asset id, its folder below the projects root (game\\project\\type\\name):",
                             use_context=False)
    if not asset_id:
        return None
    project = bmaya.core.asset.Asset(asset_id).project   # raises when no project.json is above the folder
    asset_type = prompter.choose("New Asset", f"Asset type of {asset_id}:", project.asset_types)
    if not asset_type:
        return None
    asset = bmaya.core.asset.Asset.create(asset_id, asset_type)
    bmaya.core.log.info(f"Created {asset.id}: {asset.info_path}")
    return asset.id


def new_rig_interactive(prompter: bmaya.core.prompts.Prompter | None = None, asset_id: str | None = None) -> str | None:
    """Asks for the asset (unless asset_id is given), the template to copy, the rig's name (the template's rigName
    offered) and the skeleton the rig is built on, then adds the rig. Returns the rig's name, or None when
    cancelled."""
    prompter = bmaya.core.prompts.or_current(prompter)
    asset_id = asset_id or _ask_asset_id(prompter, "New Rig")
    if not asset_id:
        return None
    asset = require_asset(asset_id)
    template = prompter.ask_file("New Rig: pick the template", TEMPLATE_FILTER, save=False)
    if not template:
        return None
    rig = prompter.ask_text("New Rig", f"Rig name, its folder in {asset_id} and the template's rigName:",
                            rigmodules.template.get_rig_name(template))
    if not rig:
        return None
    skeleton = _ask_skeleton(prompter, "New Rig", asset, f"Skeleton the rig {rig!r} is built on:")
    if not skeleton:
        return None
    parent = _ask_parent_rig(prompter, "New Rig", asset, rig)
    if parent is False:
        return None
    return new_rig(asset_id, template, rig, skeleton, parent=parent)


def new_look_interactive(prompter: bmaya.core.prompts.Prompter | None = None, asset_id: str | None = None) -> str | None:
    """Asks for the asset (unless asset_id is given), the look's name ("default" offered for its first look) and the
    skeleton its meshes bind to, then adds the look. Returns the look's name, or None when cancelled."""
    prompter = bmaya.core.prompts.or_current(prompter)
    asset_id = asset_id or _ask_asset_id(prompter, "New Look")
    if not asset_id:
        return None
    asset = require_asset(asset_id)
    look = prompter.ask_text("New Look", f"Look name, its folder in {asset_id}:", "" if asset.looks else DEFAULT_NAME)
    if not look:
        return None
    skeleton = _ask_skeleton(prompter, "New Look", asset, f"Skeleton the meshes of the look {look!r} bind to:")
    return new_look(asset_id, look, skeleton) if skeleton else None


def save_skeleton_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> None:
    """Asks for the asset and the skeleton's name (its only skeleton, or "default", offered), then saves the scene's
    joints as that skeleton."""
    prompter = bmaya.core.prompts.or_current(prompter)
    asset_id = _ask_asset_id(prompter, "Save Skeleton")
    if not asset_id:
        return
    skeletons = require_asset(asset_id).skeletons
    offered = skeletons[0] if len(skeletons) == 1 else ("" if skeletons else DEFAULT_NAME)
    known = f" It has: {', '.join(skeletons)}." if skeletons else ""
    skeleton = prompter.ask_text("Save Skeleton", f"Skeleton name, its folder in {asset_id}.{known}", offered)
    if skeleton:
        save_skeleton(asset_id, skeleton)


def load_skeleton_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> None:
    """Asks for the asset and which of its skeletons, then creates its joints in the scene and selects them."""
    prompter = bmaya.core.prompts.or_current(prompter)
    asset_id = _ask_asset_id(prompter, "Load Skeleton")
    if not asset_id:
        return
    skeleton = _choose_owner(prompter, "Load Skeleton", asset_id, "skeleton")
    if skeleton:
        cmds.select(load_skeleton(asset_id, skeleton), replace=True)


def save_markers_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> None:
    """Asks for the asset, then saves every marker locator in the current namespace as its markers file."""
    prompter = bmaya.core.prompts.or_current(prompter)
    asset_id = _ask_asset_id(prompter, "Save Markers")
    if asset_id:
        save_markers(asset_id)


def load_markers_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> None:
    """Asks for the asset, then creates its marker locators on the skeleton in the current namespace and selects them."""
    prompter = bmaya.core.prompts.or_current(prompter)
    asset_id = _ask_asset_id(prompter, "Load Markers")
    if asset_id:
        cmds.select(load_markers(asset_id), replace=True)


def add_foot_markers_interactive() -> list[str]:
    """Makes a ReverseFoot's six markers at the selected joint (the foot's ball joint is a good start), on the joint's
    side, and selects them to move into place."""
    joints = _get_selected_joints()
    if len(joints) != 1:
        raise RuntimeError("Select one joint: the markers follow it.")
    markup = rigmodules.markup.get_markup(joints)[joints[0]]
    if markup is None:
        raise RuntimeError(f"{joints[0]} has no joint markup, so the markers would have no joint to follow.")
    markers = add_foot_markers(joints[0], markup.side)
    cmds.select(markers, replace=True)
    return markers


def add_marker(joint: str, name: str, side: str) -> str:
    """Makes one marker locator named name (its usage, such as handAttach) at the joint, following it, on the side.
    A marker of that name and side already in the namespace is a RuntimeError. Returns the locator."""
    return rigmodules.markers.add_markers(joint, [name], side)[0]


def add_marker_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Asks for a marker name and a side (the joint's own side first) for the selected joint, makes the marker there
    and selects it to move into place. Returns it, None when cancelled."""
    prompter = bmaya.core.prompts.or_current(prompter)
    joints = _get_selected_joints()
    if len(joints) != 1:
        raise RuntimeError("Select one joint: the marker follows it.")
    markup = rigmodules.markup.get_markup(joints)[joints[0]]
    if markup is None:
        raise RuntimeError(f"{joints[0]} has no joint markup, so the marker would have no joint to follow.")
    joint_side = markup.side
    name = prompter.ask_text("Add Marker", "Marker name (its usage, such as handAttach):")
    if not name:
        return None
    side = prompter.choose("Add Marker", f"Side of {name}:", [joint_side] + [side for side in bmaya.core.constants.SIDES if side != joint_side])
    if not side:
        return None
    marker = add_marker(joints[0], name.strip(), side)
    cmds.select(marker, replace=True)
    return marker


def mirror_markers_interactive() -> list[str]:
    """Writes the other side's marker for each selected marker locator (cmds.mirrorRigMarkers) and selects them."""
    selected = cmds.ls(selection=True, long=True) or []
    markers = [node for node in selected if node in set(rigmodules.markers.get_markers(cmds.ls(node, showNamespace=True)[1]))]
    if not markers:
        raise RuntimeError("Select marker locators to mirror.")
    mirrored = cmds.mirrorRigMarkers(*markers)
    cmds.select(mirrored, replace=True)
    return mirrored


def save_model_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> None:
    """Asks for the asset and which of its looks, then saves every visible mesh in the scene as that look's model.
    The selection is not used: a stray selection once saved a model of one mesh over the real one."""
    prompter = bmaya.core.prompts.or_current(prompter)
    asset_id = _ask_asset_id(prompter, "Save Model")
    if not asset_id:
        return
    look = _choose_owner(prompter, "Save Model", asset_id, "look")
    if look:
        save_model(asset_id, look)


def build_rig_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> None:
    """Asks for the asset and which of its rigs, and for the look only when the rig can wear more than one, then
    builds the rig and selects its rig root."""
    prompter = bmaya.core.prompts.or_current(prompter)
    asset_id = _ask_asset_id(prompter, "Build Rig")
    if not asset_id:
        return
    rig = _choose_owner(prompter, "Build Rig", asset_id, "rig")
    if not rig:
        return
    looks = get_rig_looks(require_asset(asset_id), rig)
    look = looks[0] if len(looks) == 1 else None
    if len(looks) > 1:
        look = prompter.choose("Build Rig", f"Look the rig {rig!r} of {asset_id} wears:", looks)
        if not look:
            return
    cmds.select(build_rig(asset_id, rig, look), replace=True)


def save_rig_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> None:
    save_rig(bmaya.maya.activerig.get_active_rig().rig_root, prompter=prompter)


def save_control_shapes_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> None:
    save_control_shapes(bmaya.maya.activerig.get_active_rig().rig_root, prompter=prompter)


def load_control_shapes_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> None:
    load_control_shapes(bmaya.maya.activerig.get_active_rig().rig_root, prompter=prompter)


def mirror_control_shapes_interactive(left_to_right: bool = True) -> None:
    """Copies the control shapes of one side of the active rig onto the other."""
    cmds.mirrorRigControlShapes(bmaya.maya.activerig.get_active_rig().rig_root, leftToRight=left_to_right)


def print_joint_markup_interactive() -> None:
    """Prints each selected joint's markup, None for a joint that has none."""
    for joint, markup in rigmodules.markup.get_markup(_get_selected_joints()).items():
        print(f"{joint}: {markup}")


def _parse_joint_name(joint: str) -> rigmodules.naming.RigName | None:
    """The parts of a joint's name (path and namespace ignored), None when it isn't a joint name in the convention."""
    name = rigmodules.naming.parse(bmaya.core.nodenames.leaf_name(joint))
    return name if name is not None and name.kind == "Joint" else None


def mark_joints_from_names(joints: list[str], export: bool = True, skin: bool = True) -> dict[str, str]:
    """Marks each joint named in the naming convention (arm_00_L_JNT; a namespace is ignored) with usage arm_00, the
    side the L, R or M names, and export and skin. A joint whose name does not fit is not marked: it is a RuntimeError
    naming every one, raised before any joint is marked. Existing markup is replaced. One undo step. Returns each
    joint's usage."""
    names = {joint: _parse_joint_name(joint) for joint in joints}
    unfit = [joint for joint, name in names.items() if name is None]
    if unfit:
        raise RuntimeError("These joints are not named like arm_00_L_JNT (the naming convention), so none were marked: "
                           + ", ".join(unfit))
    usages = {joint: f"{name.base}_{name.index:02d}" for joint, name in names.items()}
    current = rigmodules.markup.get_markup(list(names))
    with undo_chunk("markJointsFromNames"):
        for joint, name in names.items():
            if current[joint] is None:
                rigmodules.markup.add_markup(joint, rigmodules.markup.JointMarkup(usages[joint], name.side, export, skin))
            else:
                rigmodules.markup.edit_markup([joint], usage=usages[joint], side=name.side, export=export, skin=skin)
    return usages


def mark_joints_from_names_interactive() -> dict[str, str]:
    """Marks the selected joints from their names (mark_joints_from_names) as exported skin joints."""
    marked = mark_joints_from_names(_get_selected_joints())
    bmaya.core.log.info(f"Marked {len(marked)} joint(s) from their names.")
    return marked


def remove_joint_markup_interactive() -> None:
    """Removes the markup of the selected joints."""
    rigmodules.markup.remove_markup(_get_selected_joints())


def mirror_joints(joints: list[str]) -> list[str]:
    """Mirrors each Left joint (``arm_00_L_JNT``, the naming convention) across YZ with mirror behavior, onto the same
    name on the Right, which gets the mirrored joint's markup side. Returns the new joints in the order of ``joints``.

    Maya's own Mirror Joint tool mirrors a joint with its children, so a flat set of joints (ribbon and twist joints
    under one parent) can't be mirrored in place. This does what a rigger does by hand: duplicates the joints under a
    temporary root, mirrors the root, parents each mirrored joint to the mirror of its parent and renames it. A joint
    whose parent is also in ``joints`` goes under that parent's mirror. Any other Left joint parent is replaced by its
    Right counterpart, which must exist. Every other parent (a Center joint) is kept.

    Nothing is changed when a joint isn't a Left joint name, its mirror name is taken, or a parent's counterpart is
    missing. One undo step.
    """
    gone = [joint for joint in joints if not cmds.ls(joint, long=True)]
    if gone:
        raise RuntimeError("These joints don't exist: " + ", ".join(gone))
    joints = [str(cmds.ls(joint, long=True)[0]) for joint in joints]
    targets = _mirror_targets(joints)
    with undo_chunk("mirrorJoints"):
        return _mirror_joints(joints, targets)


def _left_mirror_name(node: str) -> str | None:
    """The Right name of a Left joint, namespace kept. None when node isn't a Left joint name."""
    name = _parse_joint_name(node)
    if name is None or name.side != "Left":
        return None
    return rigmodules.naming.mirror_name(bmaya.core.nodenames.short_name(node))


def _mirror_targets(joints: list[str]) -> dict[str, tuple[str, str | None]]:
    """Each joint's new short name and the existing node its mirror goes under (None: under the mirror of another
    joint in ``joints``, or the world). Raises, changing nothing, when the set can't be mirrored."""
    errors = []
    chosen = set(joints)
    new_names = {}
    for joint in joints:
        new_name = _left_mirror_name(joint)
        if new_name is None:
            errors.append(f"{bmaya.core.nodenames.short_name(joint)} isn't a Left joint name like arm_00_L_JNT.")
            continue
        new_names[joint] = new_name
        if cmds.objExists(new_name):
            errors.append(f"{new_name} already exists.")
    targets = {}
    for joint, new_name in new_names.items():
        parent = (cmds.listRelatives(joint, parent=True, fullPath=True) or [None])[0]
        if parent is None or parent in chosen:
            targets[joint] = (new_name, None)
            continue
        mirror_parent = _left_mirror_name(parent)
        if mirror_parent is None:
            targets[joint] = (new_name, parent)
        elif cmds.objExists(mirror_parent):
            targets[joint] = (new_name, mirror_parent)
        else:
            errors.append(f"{new_name}'s parent {mirror_parent} doesn't exist.")
    if len(set(new_names.values())) != len(new_names):
        errors.append("Two joints have the same short name.")
    if errors:
        raise RuntimeError("Can't mirror the joints:\n" + "\n".join(errors))
    return targets


def _mirror_joints(joints: list[str], targets: dict[str, tuple[str, str | None]]) -> list[str]:
    chosen = set(joints)
    index_of = {joint: index for index, joint in enumerate(joints)}
    # The temporary names carry no side and no namespace, so the mirror's search and replace turns exactly "a" into "b".
    copy_prefix, mirror_prefix = "mirrorJointsTmp_a", "mirrorJointsTmp_b"
    cmds.select(clear=True)
    root = cmds.joint(name="mirrorJointsTmp_root")
    copies = [cmds.duplicate(joint, parentOnly=True, name=f"{copy_prefix}{index}")[0] for index, joint in enumerate(joints)]
    for index, joint in enumerate(joints):
        parent = (cmds.listRelatives(joint, parent=True, fullPath=True) or [None])[0]
        cmds.parent(copies[index], copies[index_of[parent]] if parent in chosen else root)
    mirrored_root = cmds.mirrorJoint(root, mirrorYZ=True, mirrorBehavior=True,
                                     searchReplace=(copy_prefix, mirror_prefix))[0]
    for index, joint in enumerate(joints):
        new_name, parent = targets[joint]
        node = f"{mirror_prefix}{index}"
        if parent is not None:
            cmds.parent(node, parent)
        elif (cmds.listRelatives(joint, parent=True) or [None])[0] is None:
            cmds.parent(node, world=True)
    cmds.delete(root, mirrored_root)
    results = []
    for index, joint in enumerate(joints):
        new_name = targets[joint][0]
        results.append(cmds.ls(cmds.rename(f"{mirror_prefix}{index}", new_name), long=True)[0])
    for node, markup in rigmodules.markup.get_markup(results).items():
        if markup is not None:
            rigmodules.markup.edit_markup([node], side=bmaya.core.constants.OPPOSITE_SIDES.get(markup.side, markup.side))
    cmds.select(results, replace=True)
    return results


def mirror_joints_interactive() -> None:
    """Mirrors the selected Left joints onto the Right (see ``mirror_joints``)."""
    mirror_joints(_get_selected_joints())


@dataclasses.dataclass(frozen=True)
class TwistJointSettings:
    """What Add Twist Joints asks for. ``name`` is the joints' camelCase base name, so ``shoulderTwist``
    gives ``shoulderTwist_00_L_JNT``, and the markup usage ``shoulderTwist_00``."""

    name: str = "twist"
    count: int = 3
    skin: bool = True
    include_ends: bool = True


def add_twist_joints(start: str, end: str, count: int, name: str, skin: bool = True,
                     include_ends: bool = True) -> list[str]:
    """Creates ``count`` joints in a line between two joints and parents them to ``start``, for twist and ribbon
    joints and a ribbon's control joints.

    With ``include_ends`` the first joint sits on ``start`` and the last on ``end`` (``count`` is at least 2), the
    spacing of a twist chain. Without it they are spread strictly between the two, at 1/(count+1), 2/(count+1) and so
    on. The joints have no rotation or joint orient, so they share ``start``'s orientation. They are made in
    ``start``'s namespace and named by rigmodules.naming.rename_nodes with the base ``name`` and ``start``'s side, so
    ``start`` must be a joint name in the convention. They get markup copied from ``start`` (its side) with the usage
    ``{name}_{NN}``, export on and ``skin`` as given, when ``start`` has markup. No joint is left when a name is
    refused (not camelCase, or taken). One undo step. Returns the new joints in order."""
    minimum = 2 if include_ends else 1
    if count < minimum:
        raise RuntimeError(f"Make at least {minimum} joint(s).")
    if not name:
        raise RuntimeError("Give the joints a name.")
    start_name = _parse_joint_name(start)
    if start_name is None:
        raise RuntimeError(f"{start} isn't named like arm_00_L_JNT (the naming convention).")
    namespace = cmds.ls(start, showNamespace=True)[1].strip(":")
    temporary = f":{namespace}:twistJointTmp" if namespace else ":twistJointTmp"
    first = cmds.xform(start, query=True, worldSpace=True, translation=True)
    last = cmds.xform(end, query=True, worldSpace=True, translation=True)
    start_markup = rigmodules.markup.get_markup([start])[start]
    radius = cmds.getAttr(f"{start}.radius")
    with undo_chunk("addTwistJoints"):
        created = []
        for _index in range(count):
            cmds.select(clear=True)
            created.append(cmds.joint(name=temporary, radius=radius))
        try:
            names = rigmodules.naming.rename_nodes(created, base=name, side=start_name.side)
        except RuntimeError as error:
            cmds.delete(created)
            raise RuntimeError(f"Can't add the joints: {error}") from error
        joints = []
        for index, joint in enumerate(names):
            fraction = index / (count - 1) if include_ends else (index + 1) / (count + 1)
            # relative: a plain parent keeps the world orientation by writing a joint orient, and these share start's
            joint = cmds.parent(joint, start, relative=True)[0]
            cmds.xform(joint, worldSpace=True, translation=[a + (b - a) * fraction for a, b in zip(first, last)])
            if start_markup is not None:
                markup = rigmodules.markup.JointMarkup(f"{name}_{index:02d}", start_markup.side, export=True, skin=skin)
                rigmodules.markup.add_markup(joint, markup)
            joints.append(cmds.ls(joint, long=True)[0])
        cmds.select(joints, replace=True)
    return joints


def add_twist_joints_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> list[str] | None:
    """Select the start joint, then the end joint, and fill in a form: the joints get created between them
    (``add_twist_joints``). Returns the new joints, or None when cancelled."""
    prompter = bmaya.core.prompts.or_current(prompter)
    selected = cmds.ls(orderedSelection=True, type="joint", long=True)
    if len(selected) != 2:
        raise RuntimeError("Select the start joint, then the end joint.")
    settings = prompter.ask_form("Add Twist Joints", TwistJointSettings())
    if settings is None:
        return None
    return add_twist_joints(selected[0], selected[1], **dataclasses.asdict(settings))


def _get_selected_joints() -> list[str]:
    joints = cmds.ls(selection=True, type="joint")
    if not joints:
        raise RuntimeError("Select joints.")
    return joints


def save_pose_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Saves the pose of the selected controls, or of the whole active rig, under a name the user gives, in the
    own library of the user for the asset. Before the asset's folder exists, asks for a file instead. Returns the
    path, or None when cancelled."""
    prompter = bmaya.core.prompts.or_current(prompter)
    scope = bmaya.maya.posetools.get_scope()
    info = rigmodules.query.get_rig_info(scope[0])
    asset = find_asset(info.asset_id)
    if asset is None:
        path = prompter.ask_file("Save Pose", POSE_FILTER, save=True)
        if path:
            cmds.saveRigPose(*scope, file=path)
        return path

    user = bmaya.core.asset.library.user_source(asset, info.rig_name)
    name = prompter.ask_text("Save Pose", f"Pose name, saved in your own library of the rig {info.rig_name!r} of {asset.id}:",
                             bmaya.core.asset.library.free_name(user, bmaya.core.asset.library.POSE, "pose"))
    if not name:
        return None
    taken = _library_file(user, bmaya.core.asset.library.POSE, name)
    if taken and not _confirm_replace(prompter, "Save Pose", f"Pose {name!r}"):
        return None
    return save_pose(asset.id, name, scope)


def load_pose_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Loads a pose file the user picks, starting in their own library (the asset's Approved folder when they have
    none), onto the selected controls or the whole active rig. Returns the path, or None when cancelled."""
    scope = bmaya.maya.posetools.get_scope()
    info = rigmodules.query.get_rig_info(scope[0])
    asset = find_asset(info.asset_id)
    path = bmaya.core.prompts.or_current(prompter).ask_file("Load Pose", POSE_FILTER, save=False,
                                        folder=_library_folder(asset, info.rig_name, bmaya.core.asset.library.POSE))
    if path:
        bmaya.maya.posetools.load_pose(scope, path)
    return path


def save_animation_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Saves the keys of the selected controls, or of the whole active rig, over the playback range, under a name
    the user gives, in the own library of the user for the asset. Before the asset's folder exists, asks for a file
    instead. Returns the path, or None when cancelled."""
    prompter = bmaya.core.prompts.or_current(prompter)
    scope = bmaya.maya.posetools.get_scope()
    start, end = _playback_range()
    info = rigmodules.query.get_rig_info(scope[0])
    asset = find_asset(info.asset_id)
    if asset is None:
        path = prompter.ask_file("Save Animation", ANIMATION_FILTER, save=True)
        if path:
            cmds.saveRigAnimation(*scope, file=forward_slashes(path), startFrame=start, endFrame=end)
        return path

    user = bmaya.core.asset.library.user_source(asset, info.rig_name)
    name = prompter.ask_text("Save Animation", f"Animation name, saved in your own library of the rig {info.rig_name!r} of {asset.id}:",
                             bmaya.core.asset.library.free_name(user, bmaya.core.asset.library.ANIMATION, "animation"))
    if not name:
        return None
    taken = _library_file(user, bmaya.core.asset.library.ANIMATION, name)
    if taken and not _confirm_replace(prompter, "Save Animation", f"Animation {name!r}"):
        return None
    return save_animation(asset.id, name, scope, start, end)


def load_animation_interactive(mirror: bool = False, prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Loads an animation file the user picks, starting in their own library (the asset's Approved folder when they
    have none), onto the selected controls or the whole active rig, keyed at the frames they were saved on. mirror
    puts the Left side's keys on the Right and the Right's on the Left. Returns the path, or None when cancelled."""
    scope = bmaya.maya.posetools.get_scope()
    info = rigmodules.query.get_rig_info(scope[0])
    asset = find_asset(info.asset_id)
    path = bmaya.core.prompts.or_current(prompter).ask_file("Load Animation", ANIMATION_FILTER, save=False,
                                        folder=_library_folder(asset, info.rig_name, bmaya.core.asset.library.ANIMATION))
    if path:
        bmaya.maya.posetools.load_animation(scope, path, mirror=mirror)
    return path


def save_joint_clip(asset_id: str, name: str, rig_root: str, start_frame: int, end_frame: int) -> str:
    """Captures the rig's export joints over start_frame to end_frame into exports/<name>/<name>.fbx in the exports
    folder of the rig's skeleton, which every rig of that skeleton shares. An existing clip is versioned first.
    Returns the FBX path."""
    asset = require_asset(asset_id)
    rig = rigmodules.query.get_rig_info(rig_root).rig_name
    fbx = bmaya.maya.assethandlers.save_anim_clip(
        asset, rig, name, rig_root=rig_root, start_frame=start_frame, end_frame=end_frame)
    bmaya.core.log.info(f"Saved clip {name!r} of {asset.id} on frames {start_frame} to {end_frame}: {fbx}")
    return fbx


def save_joint_clip_file(fbx: str, rig_root: str, start_frame: int, end_frame: int) -> str:
    """Captures the rig's export joints over start_frame to end_frame into the FBX file fbx, with the files a clip
    has beside it, for a rig with no asset folder. Returns the FBX path."""
    folder, file_name = os.path.split(fbx)
    path = bmaya.maya.assethandlers.AnimClipHandler().save(
        None, folder, name=os.path.splitext(file_name)[0], rig_root=rig_root,
        start_frame=start_frame, end_frame=end_frame, own_folder=False)
    bmaya.core.log.info(f"Captured the joints on frames {start_frame} to {end_frame}: {path}")
    return path


def capture_joint_clip_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Captures the active rig's export joints over the playback range as an FBX clip (RigModules D42), under a
    name the user gives, in the asset's exports folder. Before the asset's folder exists, asks for a file instead.
    Returns the FBX path, or None when cancelled."""
    start, end = _playback_range()
    return _capture_joint_clip(bmaya.core.prompts.or_current(prompter), "Capture Joint Clip", start, end)


def capture_joint_pose_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Captures the active rig's export joints at the current frame as an FBX clip with one pose, saved as
    capture_joint_clip_interactive saves a clip. Returns the FBX path, or None when cancelled."""
    frame = int(cmds.currentTime(query=True))
    return _capture_joint_clip(bmaya.core.prompts.or_current(prompter), "Capture Joint Pose", frame, frame)


def _capture_joint_clip(prompter: bmaya.core.prompts.Prompter, caption: str, start_frame: int,
                        end_frame: int) -> str | None:
    rig = bmaya.maya.activerig.get_active_rig()
    asset = find_asset(rig.asset_id)
    if asset is None:
        path = prompter.ask_file(caption, CLIP_FILTER, save=True)
        return save_joint_clip_file(path, rig.rig_root, start_frame, end_frame) if path else None

    name = prompter.ask_text(caption, f"Clip name, saved in the exports folder of {asset.id}:")
    if not name:
        return None
    fbx = bmaya.maya.assethandlers.AnimClipHandler.fbx_path(bmaya.maya.assethandlers.get_exports_folder(asset, rig.rig_name), name)
    if os.path.exists(fbx) and not _confirm_replace(prompter, caption, f"Clip {name!r}"):
        return None
    return save_joint_clip(asset.id, name, rig.rig_root, start_frame, end_frame)


def pose_from_joint_pose_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Sets the selected controls, or the whole active rig, from an FBX clip with one pose that the user picks
    (RigModules D42). Returns the FBX path, or None when cancelled."""
    clip = _ask_clip(bmaya.core.prompts.or_current(prompter), "Pose Rig From Joint Pose")
    if clip:
        changed = cmds.poseRigFromJointPose(
            *bmaya.maya.posetools.get_scope(), jointPose=forward_slashes(clip.joint_clip)) or []
        bmaya.core.log.info(f"Posed {len(changed)} control(s) from the joint pose: {clip.fbx}")
        return clip.fbx
    return None


def animate_from_joint_clip_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Keys the selected controls, or the whole active rig, from an FBX clip the user picks (RigModules D42), with
    the ControlAnim beside it as the sidecar when it has one. Returns the FBX path, or None when cancelled."""
    clip = _ask_clip(bmaya.core.prompts.or_current(prompter), "Animate Rig From Joint Clip")
    if clip:
        sidecar = {"sidecar": forward_slashes(clip.sidecar)} if clip.sidecar else {}
        cmds.animateRigFromJointClip(*bmaya.maya.posetools.get_scope(), jointClip=forward_slashes(clip.joint_clip), **sidecar)
        bmaya.core.log.info(f"Animated the rig from the joint clip: {clip.fbx}")
        return clip.fbx
    return None


def _ask_clip(prompter: bmaya.core.prompts.Prompter, caption: str) -> bmaya.maya.assethandlers.AnimClip | None:
    """An FBX clip the user picks, starting in the active rig's asset's exports folder, read into a JointClip file
    (with the bone map beside it, when there is one). None when cancelled."""
    rig = bmaya.maya.activerig.get_active_rig()
    asset = find_asset(rig.asset_id)
    path = prompter.ask_file(caption, CLIP_FILTER, save=False, folder=_exports_folder(asset, rig.rig_name))
    if not path:
        return None
    folder, file_name = os.path.split(path)
    return bmaya.maya.assethandlers.AnimClipHandler().load(asset, folder, name=os.path.splitext(file_name)[0])


def save_skeleton_export_interactive() -> str | None:
    """Writes the active rig's skeleton export (the export joints at rest, as the skeleton asset source for the
    engine, with its bone map) into the exports folder of its skeleton. Needs the asset's folder. Returns the FBX
    path."""
    rig = bmaya.maya.activerig.get_active_rig()
    fbx, _ = save_skeleton_export(rig.asset_id, rig.rig_root)
    return fbx


def check_clip_skeleton_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Checks an animation FBX the user picks against the skeleton export of the active rig's skeleton. Raises when
    the joints differ, naming them. Returns the FBX path, or None when cancelled."""
    rig = bmaya.maya.activerig.get_active_rig()
    asset = find_asset(rig.asset_id)
    path = bmaya.core.prompts.or_current(prompter).ask_file("Check Clip Against Skeleton", CLIP_FILTER, save=False,
                                        folder=_exports_folder(asset, rig.rig_name))
    if path:
        check_clip_skeleton(rig.asset_id, rig.rig_name, path)
    return path


@dataclasses.dataclass(frozen=True)
class ClipSettings:
    """The clip properties Edit Clip Properties asks for. Events and curves are kept as they are."""

    loop: bool = False
    root_motion: bool = False
    additive: typing.Literal[bmaya.core.asset.animproperties.ADDITIVE_TYPES] = "none"


def edit_clip_properties_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> str | None:
    """Sets the engine properties of an exported clip: an FBX the user picks, starting in the exports folder of the
    active rig's skeleton, then loop, root motion and additive type in a form. Events and curves are kept as they
    are. Returns the FBX path, or None when cancelled."""
    prompter = bmaya.core.prompts.or_current(prompter)
    rig = bmaya.maya.activerig.get_active_rig()
    asset = find_asset(rig.asset_id)
    path = prompter.ask_file("Edit Clip Properties: pick the clip", CLIP_FILTER, save=False,
                             folder=_exports_folder(asset, rig.rig_name))
    if not path:
        return None
    properties_path = bmaya.core.asset.animproperties.get_path(path)
    current = (bmaya.core.asset.animproperties.read(properties_path) if os.path.isfile(properties_path)
               else bmaya.core.asset.animproperties.AnimProperties())
    settings = prompter.ask_form("Clip Properties", ClipSettings(current.loop, current.root_motion, current.additive))
    if settings is None:
        return None
    set_clip_properties(path, **dataclasses.asdict(settings))
    return path


def save_skin_weights_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> None:
    """Saves the active rig's skin weights to a look of its asset: the only look the rig can wear, or one the user
    picks."""
    rig = bmaya.maya.activerig.get_active_rig()
    look, cancelled = _ask_rig_look(bmaya.core.prompts.or_current(prompter), "Save Skin Weights", rig)
    if not cancelled:
        save_skin_weights(rig.rig_root, look, prompter=prompter)


def load_skin_weights_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> None:
    """Loads a look's skin weights onto the active rig's meshes: the only look the rig can wear, or one the user
    picks."""
    rig = bmaya.maya.activerig.get_active_rig()
    look, cancelled = _ask_rig_look(bmaya.core.prompts.or_current(prompter), "Load Skin Weights", rig)
    if not cancelled:
        load_skin_weights(rig.rig_root, look, prompter=prompter)


def load_skin_weights_by_name_interactive(prompter: bmaya.core.prompts.Prompter | None = None) -> None:
    """Loads a look's skin weights onto the active rig's meshes matched by mesh name, giving each mesh its file's
    meshId (RigModules D68): the only look the rig can wear, or one the user picks."""
    rig = bmaya.maya.activerig.get_active_rig()
    look, cancelled = _ask_rig_look(bmaya.core.prompts.or_current(prompter), "Load Skin Weights by Name", rig)
    if not cancelled:
        load_skin_weights(rig.rig_root, look, prompter=prompter, by_name=True)


def _ask_rig_look(prompter: bmaya.core.prompts.Prompter, title: str,
                  rig: rigmodules.query.RigInfo) -> tuple[str | None, bool]:
    """(look, cancelled) for a tool that writes or reads a look's files of the active rig. Asks only when the rig can
    wear more than one look. look is None when there is no asset folder or no choice to make: the plain function then
    decides, and reports an asset with no look."""
    asset = find_asset(rig.asset_id)
    looks = get_rig_looks(asset, rig.rig_name) if asset is not None else []
    if len(looks) < 2:
        return None, False
    look = prompter.choose(title, f"Look of {asset.id}:", looks)
    return look, look is None


# ---- questions the workflows share ----------------------------------------------------------

def _playback_range() -> tuple[int, int]:
    return int(cmds.playbackOptions(query=True, minTime=True)), int(cmds.playbackOptions(query=True, maxTime=True))


def _exports_folder(asset: bmaya.core.asset.Asset | None, rig: str) -> str:
    """The folder a clip dialog starts in: the exports folder of the rig's skeleton when it exists, else none."""
    if asset is None or rig not in asset.rigs:
        return ""
    folder = bmaya.maya.assethandlers.get_exports_folder(asset, rig)
    return folder if os.path.isdir(folder) else ""


def _library_file(source: bmaya.core.asset.library.LibrarySource, kind: str, name: str) -> str | None:
    """The file of a name in a library source, or None."""
    return bmaya.core.asset.library.find_file(source.folders[kind], kind, name)


def _library_folder(asset: bmaya.core.asset.Asset | None, rig: str, kind: str) -> str:
    """The folder a pose or animation dialog starts in: the user's own library of the rig when it exists, else the
    rig's Approved folder when that does, else none."""
    if asset is None:
        return ""
    for source in reversed(bmaya.core.asset.library.sources(asset, rig)):
        if source.key != bmaya.core.asset.library.SHARED and os.path.isdir(source.folders[kind]):
            return source.folders[kind]
    return ""


def _ask_asset_id(prompter: bmaya.core.prompts.Prompter, title: str,
                  message: str = "Asset id (game\\project\\type\\name):", use_context: bool = True) -> str | None:
    """An asset id. While the Asset Editor is open (RigModules D61) its asset is offered first, with a way to type
    another, and cancelling cancels the tool. Otherwise the active rig's asset id is offered when the scene has a
    rig. Always asks, so the asset a tool is about to write to is on screen first. use_context is False for a tool
    whose id is a new one or another asset's."""
    context = bmaya.core.asset.context.AssetContext.current() if use_context else None
    if context is not None and context.asset_id:
        other = "Another asset..."
        answer = prompter.choose(title, f"Use the asset {context.asset_id} from the Asset Editor?", [context.asset_id, other])
        if answer != other:
            return answer
    try:
        default = bmaya.maya.activerig.get_active_rig().asset_id
    except RuntimeError:
        default = ""
    return prompter.ask_text(title, message, default)


# What each kind of an asset's parts is listed by, and the tool that adds one.
_OWNER_TOOLS = {"skeleton": "Save Skeleton", "rig": "New Rig", "look": "New Look"}


def _choose_owner(prompter: bmaya.core.prompts.Prompter, title: str, asset_id: str, kind: str) -> str | None:
    """The asset's only skeleton, rig or look (kind), or one the user picks. Raises when it has none."""
    asset = require_asset(asset_id)
    names = {"skeleton": asset.skeletons, "rig": asset.rigs, "look": asset.looks}[kind]
    if not names:
        raise bmaya.core.asset.AssetError(f"{asset_id} has no {kind}s. Add one with {_OWNER_TOOLS[kind]} first.")
    return names[0] if len(names) == 1 else prompter.choose(title, f"{kind.capitalize()} of {asset_id}:", names)


def _ask_skeleton(prompter: bmaya.core.prompts.Prompter, title: str, asset: bmaya.core.asset.Asset,
                  message: str) -> str | None:
    """The name of a skeleton of the asset for a new rig or look: its only skeleton, one the user picks, or a name
    the user types ("default" offered) when it has none saved yet."""
    skeletons = asset.skeletons
    if len(skeletons) == 1:
        return skeletons[0]
    if skeletons:
        return prompter.choose(title, message, skeletons)
    return prompter.ask_text(title, message + " None is saved yet, so name the one it will be.", DEFAULT_NAME)


def _ask_parent_rig(prompter: bmaya.core.prompts.Prompter, title: str, asset: bmaya.core.asset.Asset,
                    rig: str) -> bmaya.core.asset.RigRef | None | bool:
    """The rig a new rig attaches to (RigModules D55): None for no parent (the default), a RigRef for one of the
    asset's rigs or one of another asset's, False when the user cancels."""
    none, other = "none", "another asset..."
    answer = prompter.choose(title, f"Does the rig {rig!r} attach to a rig?", [none, *asset.rigs, other])
    if not answer:
        return False
    if answer == none:
        return None
    if answer != other:
        return bmaya.core.asset.RigRef(answer)
    other_id = _ask_asset_id(prompter, title, "Asset id of the rig it attaches to:", use_context=False)
    if not other_id:
        return False
    parent = _choose_owner(prompter, title, other_id, "rig")
    return bmaya.core.asset.RigRef(parent, other_id) if parent else False


def _confirm_replace(prompter: bmaya.core.prompts.Prompter, title: str, what: str) -> bool:
    return prompter.confirm(title, f"{what} exists. Replace it? The old file is kept as a local version.",
                            accept="Replace")


def _ask_folder(prompter: bmaya.core.prompts.Prompter, title: str) -> str | None:
    """A folder, starting in the projects root."""
    return prompter.ask_folder(title, os.environ.get(bmaya.core.asset.project.PROJECTS_ROOT_ENV, ""))
