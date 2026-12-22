"""The Asset Editor's Guides tab view-model: the scene's guides, the ones selected, the guide presets, and the commands
that make a skeleton or markers from them (RigModules D93, design/skeleton-guides.md).

No Qt. A view connects to changed and reads guides, selected, presets and summary. Every rule lives in RigModules'
guide commands, so this model reads the scene and calls them. It reads the scene only while it is active, which the
window sets for the tab that is showing.

A preset is a guides file (bmaya.core.asset.guidepresets): shipped ones are read-only, user ones live in the project's
presets/rigging/guides folder. Making one from the selected guides writes a file there and nothing else.
"""

from __future__ import annotations

import contextlib
import json

import maya.cmds as cmds

import bmaya.core.asset.context
import bmaya.core.asset.guidefields
import bmaya.core.asset.guidepresets
import bmaya.core.nodenames
import bmaya.core.observable
import bmaya.maya.assettools

Preset = bmaya.core.asset.guidepresets.Preset


@contextlib.contextmanager
def undo_chunk(name: str):
    """One undo step for everything inside, so a tool over several guides is undone at once."""
    cmds.undoInfo(openChunk=True, chunkName=name)
    try:
        yield
    finally:
        cmds.undoInfo(closeChunk=True)


class GuidesModel:
    """The guides of the scene. changed emits with no arguments after a read.

    guides is one dict per guide, as getRigGuides returns them (name, kind, side, jointCount, parent, warnings).
    selected is the names of the guides the selection touches: a guide's pins and joints carry its name."""

    def __init__(self, context: bmaya.core.asset.context.AssetContext, selection_changed: bmaya.core.observable.Event) -> None:
        self.changed = bmaya.core.observable.Event()
        self.context = context
        self.active = False
        self.guides: list[dict] = []
        self.selected: list[str] = []
        self.presets: list[Preset] = []
        self.summary = ""
        self.display_size = 2.0
        self._scrubbing = False
        selection_changed.connect(self._on_selection_changed)

    # ---- reading ---------------------------------------------------------------------------

    def set_active(self, active: bool) -> None:
        """A view calls it with True while the tab shows (and reads the scene then), False when it hides."""
        self.active = active
        if active:
            self.refresh()

    def project_root(self) -> str | None:
        """The folder of the asset's project, or None with no asset. User presets live below it."""
        if not self.context.asset_id:
            return None
        return self.context.asset.project.root

    def refresh(self) -> None:
        """Reads the guides, the selection and the presets again."""
        self.guides = [json.loads(entry) for entry in cmds.getRigGuides() or []]
        self.hide_helpers()
        self.selected = self._selected_guides()
        self.presets = bmaya.core.asset.guidepresets.list_presets(self.project_root())
        self.summary = self._summary()
        self.display_size = cmds.setRigGuideDisplaySize()
        self.changed.emit()

    def hide_helpers(self) -> None:
        """Keeps the outliner readable: a guide's other pins and drawing, and its sockets that no guide hangs from, are hidden there.
        The roll pins (the shared one and each joint's) stay shown: an author turns them to fix a joint's orientation. A socket with a guide under it stays shown, because Maya hides a hidden node's whole subtree and
        would take the guide with it. Only the outliner row changes (hiddenInOutliner); the viewport and the solver do not.
        Not undoable, and only for the guides the scene has when the tab reads it."""
        if self._scrubbing:
            return   # switching the undo state inside the drag's chunk could split it: end_scrub hides them
        changes: list[tuple[str, bool]] = []
        for guide in self.guides:
            name = guide["name"]
            for child in cmds.listRelatives(name, children=True, type="transform", fullPath=True) or []:
                short = bmaya.core.nodenames.short_name(child)
                nodes = [child]
                if short.startswith(name + "_socket"):
                    hidden = not cmds.listRelatives(child, children=True, type="transform")
                elif short == name + "_roll":
                    hidden = False
                    nodes += cmds.listRelatives(child, children=True, type="transform", fullPath=True) or []
                else:
                    hidden = True
                changes += [(node, hidden) for node in nodes if bool(cmds.getAttr(node + ".hiddenInOutliner")) != hidden]
        if not changes:
            return
        cmds.undoInfo(stateWithoutFlush=False)
        try:
            for node, hidden in changes:
                cmds.setAttr(node + ".hiddenInOutliner", hidden)
        finally:
            cmds.undoInfo(stateWithoutFlush=True)

    def _selected_guides(self) -> list[str]:
        selected = {bmaya.core.nodenames.short_name(node) for node in cmds.ls(selection=True, long=True) or []}
        # The longest names first, so "arm_00_L_GDE_pin1" is matched by arm_00_L_GDE and not by a shorter guide's name.
        names = sorted((guide["name"] for guide in self.guides), key=len, reverse=True)
        found = {name for node in selected for name in names if node == name or node.startswith(name + "_")}
        return [guide["name"] for guide in self.guides if guide["name"] in found]

    def _summary(self) -> str:
        if not self.guides:
            return "There are no guides in the scene. Load a preset, or load the skeleton's guides in the Files tab."
        warned = sum(1 for guide in self.guides if guide["warnings"])
        text = f"{len(self.guides)} guide(s), {len(self.selected)} selected"
        return text + (f", {warned} with warnings" if warned else "")

    # ---- editing ---------------------------------------------------------------------------

    def select(self, names: list[str]) -> None:
        """Selects the guides in the scene, which the list does when its rows are picked."""
        if names:
            cmds.select(names, replace=True)
        else:
            cmds.select(clear=True)

    def add_guide(self, kind: str, name: str, side: str, joint_count: int | None = None, joint_names: list[str] | None = None,
                  parent: str | None = None, placement: str | None = None, curve_fit: str | None = None) -> str:
        """Makes one guide (cmds.createRigGuide), selects it and returns its first pin.

        joint_count is a chain's joint count; joint_names a limb's or an aim's joints. placement is a chain's "pins" or "curve"
        (None leaves RigModules' default, pins), and curve_fit a curve chain's "through" or "cv" (shape pins that are control
        vertices of a smooth curve, for a long even shape such as a tail). parent is "<guide>.<joint>" or
        "<guide>.end", None to hang it from the set root. Every rule (a marker needs a parent, names have no underscore)
        is RigModules'. A Right guide is made as it is: mirror a Left guide to get the Right one."""
        flags: dict = {"kind": kind, "name": name, "side": side}
        if kind == "chain":
            flags["jointCount"] = joint_count
            if placement:
                flags["placement"] = placement
            if curve_fit:
                flags["curveFit"] = curve_fit
        if kind in ("limb", "aim"):
            flags["jointNames"] = list(joint_names or [])
        if parent:
            flags["parent"] = parent
        pin = cmds.createRigGuide(**flags)
        cmds.select(pin, replace=True)
        self.refresh()
        return pin

    def rename_selected(self, name: str) -> str:
        """Gives the one selected guide a new full name (cmds.renameRigGuide), which renames its nodes and its Right guide's, and
        selects it again under the new name. The guides under it stay under it. Returns the name."""
        self.refresh()
        if len(self.selected) != 1:
            raise RuntimeError("Select one guide to rename.")
        renamed = cmds.renameRigGuide(self.selected[0], name=name)
        cmds.select(renamed, replace=True)
        self.refresh()
        return renamed

    def delete_selected(self) -> list[str]:
        """Deletes each selected guide whole (cmds.deleteRigGuide): its nodes, its Right guide and the guides under it. Returns
        every guide deleted."""
        self.refresh()
        if not self.selected:
            raise RuntimeError("Select the guides to delete.")
        deleted: list[str] = []
        with undo_chunk("Delete guides"):
            for guide in self.selected:
                # A guide under an earlier one went with it.
                if guide not in deleted:
                    deleted.extend(cmds.deleteRigGuide(guide))
        cmds.select(clear=True)
        self.refresh()
        return deleted

    def duplicate_selected(self) -> list[str]:
        """Duplicates each selected guide (cmds.duplicateRigGuide) and selects the copies. Returns their names."""
        self.refresh()
        if not self.selected:
            raise RuntimeError("Select the guides to duplicate.")
        with undo_chunk("Duplicate guides"):
            names = [name for guide in self.selected for name in cmds.duplicateRigGuide(guide)]
            cmds.select(names, replace=True)
        self.refresh()
        return names

    def set_mirror(self, mirror: bool) -> None:
        """Turns the live mirror of each selected guide on or off (cmds.setRigGuideMirror)."""
        self.refresh()
        if not self.selected:
            raise RuntimeError("Select the guides to change.")
        with undo_chunk("Mirror guides"):
            for guide in self.selected:
                cmds.setRigGuideMirror(guide, mirror=mirror)
        self.refresh()

    def begin_scrub(self) -> None:
        """Opens one undo chunk that the edits of a middle-button drag share, so one undo takes the whole drag back. Does nothing
        when a drag is already open."""
        if not self._scrubbing:
            cmds.undoInfo(openChunk=True, chunkName="Scrub Guide Property")
            self._scrubbing = True

    def end_scrub(self) -> None:
        """Closes the chunk begin_scrub opened. Does nothing when none is open."""
        if self._scrubbing:
            self._scrubbing = False
            cmds.undoInfo(closeChunk=True)
            self.hide_helpers()

    def selected_guides(self) -> list[dict]:
        """The dicts of the selected guides."""
        return [guide for guide in self.guides if guide["name"] in self.selected]

    def plan_edit(self, field: str, value: object) -> list[bmaya.core.asset.guidefields.Call]:
        """The commands an edit of a property of the selected guides calls (bmaya.core.asset.guidefields)."""
        return bmaya.core.asset.guidefields.plan_edit(self.selected_guides(), field, value)

    def apply_calls(self, calls: list[bmaya.core.asset.guidefields.Call]) -> list[object]:
        """Runs the calls (cmds.<command>(guide, **flags)) as one undo step, selects again what was selected (under the new name
        after a rename) and returns each command's result. Every rule is RigModules': a refusal raises and the step so far stays."""
        results: list[object] = []
        picked = cmds.ls(selection=True) or []
        cmds.undoInfo(openChunk=True, chunkName="Edit guide properties")
        try:
            for call in calls:
                results.append(getattr(cmds, call.command)(call.guide, **call.flags))
            # The selection is inside the chunk: outside it, the first undo would only undo the selecting.
            renamed = {call.guide: result for call, result in zip(calls, results) if call.command in bmaya.core.asset.guidefields.RENAMING_COMMANDS}
            cmds.select(self._reselection(picked, renamed), replace=True)
        finally:
            cmds.undoInfo(closeChunk=True)
        self.refresh()
        return results

    def _reselection(self, picked: list[str], renamed: dict[str, str]) -> list[str]:
        """What to select after an edit: the nodes that were selected (a pin, a socket, a handle), under their new names after a
        rename. A node the edit removed (a pin of a shorter chain) is replaced by its guide's handle, and a guide handle stays one."""
        names = sorted((guide["name"] for guide in self.guides), key=len, reverse=True)
        chosen: list[str] = []
        for node in picked:
            guide = next((name for name in names if node == name or node.startswith(name + "_")), None)
            new_guide = renamed.get(guide, guide)
            target = new_guide + node[len(guide):] if guide is not None and new_guide != guide else node
            if not cmds.objExists(target) and new_guide is not None:
                target = new_guide
            if target not in chosen:
                chosen.append(target)
        return chosen or [renamed.get(name, name) for name in self.selected]

    def set_display_size(self, size: float) -> None:
        """Sizes every guide's pin spheres, axes and joint frames (cmds.setRigGuideDisplaySize), for a rig built at a large scale."""
        cmds.setRigGuideDisplaySize(displaySize=size)
        self.refresh()

    def fit_lengths(self) -> None:
        """Sets a curve chain's segment lengths to what its curve gives (cmds.fitRigGuideLengths), for each selected guide."""
        self.refresh()
        if not self.selected:
            raise RuntimeError("Select the curve chains to fit.")
        with undo_chunk("Fit guide lengths"):
            for guide in self.selected:
                cmds.fitRigGuideLengths(guide)
        self.refresh()

    # ---- making ----------------------------------------------------------------------------

    def preview_skeleton(self, remove_unguided: bool = False) -> dict:
        """What Make Skeleton would do, without doing it: created, moved, changed and unguided joints."""
        return bmaya.maya.assettools.guides_report(remove_unguided)

    def make_skeleton(self, remove_unguided: bool = False) -> list[str]:
        joints = bmaya.maya.assettools.make_skeleton_from_guides(remove_unguided)
        self.refresh()
        return joints

    def has_skeleton(self) -> bool:
        """True when the current namespace holds joints, which Make Guides from Skeleton reads."""
        return bool(cmds.ls(type="joint"))

    def make_guides_from_skeleton(self) -> list[str]:
        """Makes guides that rebuild the skeleton in the scene (and its markers). The asset's chosen rig's template, when
        it has one, says which joints are a limb or an aim. The skeleton is not changed. Returns the first pins."""
        asset_id = self.context.asset_id
        pins = bmaya.maya.assettools.make_guides_from_skeleton(asset_id, self.context.rig if asset_id else None)
        self.refresh()
        return pins

    def make_markers(self) -> list[str]:
        markers = bmaya.maya.assettools.make_markers_from_guides()
        self.refresh()
        return markers

    # ---- presets ---------------------------------------------------------------------------

    def create_preset(self, name: str) -> str:
        """Saves the selected guides as a user preset of the asset's project. Returns the file."""
        self.refresh()
        if not self.context.asset_id:
            raise RuntimeError("Pick an asset first: user presets live in its project.")
        path = bmaya.maya.assettools.save_guide_preset(self.context.asset_id, name, self.selected)
        self.refresh()
        return path

    def load_preset(self, preset: Preset, parent: str | None = None) -> list[str]:
        """Creates a preset's guides in the scene, hung under the guide pin parent when given, and selects them."""
        pins = bmaya.maya.assettools.load_guide_preset(preset, parent)
        cmds.select(pins, replace=True)
        self.refresh()
        return pins

    def delete_preset(self, preset: Preset) -> None:
        bmaya.core.asset.guidepresets.delete_user_preset(preset)
        self.refresh()

    def rename_preset(self, preset: Preset, new_name: str) -> Preset:
        root = self.project_root()
        if root is None:
            raise RuntimeError("Pick an asset first: user presets live in its project.")
        renamed = bmaya.core.asset.guidepresets.rename_user_preset(root, preset, new_name)
        self.refresh()
        return renamed

    # ---- events ----------------------------------------------------------------------------

    def _on_selection_changed(self) -> None:
        if self.active:
            self.refresh()
