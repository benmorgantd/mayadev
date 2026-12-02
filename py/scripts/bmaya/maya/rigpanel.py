"""The active rig panel's view-model: the rigs in the scene, the active rig's controls grouped by module and side,
and the commands the panel's buttons call (RigModules design/active-rig-panel.md, D50).

No Qt. A view connects to changed and reads rigs, rig and groups, and to spaces_changed and reads space. Every
command is a call into posetools or a RigModules command, so mayapy and tests run the same code the buttons do. The
controls are read once per refresh. The one thing read on a selection change is the selected control's space, and
only while a view is watching (watch_selection).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable

import maya.cmds as cmds
import rigmodules.constraint
import rigmodules.pose
import rigmodules.query

import bmaya.core.log
import bmaya.core.observable
import bmaya.maya.activerig
import bmaya.maya.eventsregistry
import bmaya.maya.posetools
import bmaya.maya.publishedload

SELECTION_CALLBACK = "rig_panel_selection_changed"
MAX_LIMB_SELECTION = 6   # a TwoBoneIk limb has six controls
IK_FK_BLENDS = {"IK": 1.0, "FK": 0.0}


def sole_driver(weights: tuple[float, ...]) -> int:
    """The index of the one driver at weight 1 with every other at 0, or -1 for any blend."""
    ones = [index for index, weight in enumerate(weights) if weight == 1.0]
    return ones[0] if len(ones) == 1 and sum(weights) == 1.0 else -1


@dataclasses.dataclass(frozen=True)
class ControlGroup:
    """The controls of one module on one side, in the module's control order. A module with controls on two
    sides gives two groups. Names are the controls' names as the commands return them."""

    module: str
    module_type: str
    side: str
    controls: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class SpaceState:
    """The space switch of the one selected control: the control, its constraint ("" for a module-owned space such
    as the TwoBoneIk pole's), the space labels in order, and the index of the space the control is in.

    A constraint blends its drivers: weights holds each driver's weight in the order of labels, and current is the
    index of the one driver at weight 1 with every other at 0, or -1 for a blend. A module-owned space has no weights
    and names its module."""

    control: str
    constraint: str
    labels: tuple[str, ...]
    current: int
    weights: tuple[float, ...] = ()
    module: str = ""

    @property
    def blendable(self) -> bool:
        """Whether the drivers have weights to set: a constraint space does, a module-owned one does not."""
        return bool(self.constraint)


@dataclasses.dataclass(frozen=True)
class LimbState:
    """The TwoBoneIk limb the selection names: its module, its controls, the settings control that holds
    ikFkBlend, and the blend (1 is IK, 0 is FK, between is a blend)."""

    module: str
    controls: tuple[str, ...]
    settings: str
    blend: float

    @property
    def mode(self) -> str:
        """"IK", "FK" or "Blend"."""
        if self.blend >= 1.0:
            return "IK"
        return "FK" if self.blend <= 0.0 else "Blend"


def provenance(rig: rigmodules.query.RigInfo | None) -> str:
    """Where the active rig came from: "Working rig, Look: working" for one built from the asset's working files,
    "Published rig 20261108T142012Z_bmorgan, Look: default 20261109T090000Z_bmorgan" for one built from publishes.
    A rig that wears no look says so. "" for no rig."""
    if rig is None:
        return ""
    rig_text = f"Published rig {rig.publish_version}" if rig.publish_version else "Working rig"
    if rig.look is None:
        return f"{rig_text}, no look"
    look_text = f"{rig.look.name} {rig.look.publish_version}" if rig.look.publish_version else f"{rig.look.name} (working)"
    return f"{rig_text}, look: {look_text}"


def group_controls(controls: list[rigmodules.query.RigControl]) -> list[ControlGroup]:
    """Groups controls by (module, side), in the order each group first appears."""
    members: dict[tuple[str, str], list[rigmodules.query.RigControl]] = {}
    for control in controls:
        members.setdefault((control.module, control.side), []).append(control)
    return [ControlGroup(module, group[0].module_type, side, tuple(control.node for control in group))
            for (module, side), group in members.items()]


class RigPanelSession:
    """State and commands of the active rig panel.

    changed emits with no arguments when the panel should read rigs, rig and groups again: the active rig
    changed, or the scene's rigs did. The session follows ActiveRigTracker.changed and never changes the active
    rig except through set_active. spaces_changed emits when space does: the selected control's space switch, or
    None unless exactly one control is selected and it has one.
    """

    def __init__(self) -> None:
        self.changed = bmaya.core.observable.Event()
        self.spaces_changed = bmaya.core.observable.Event()
        self.limb_changed = bmaya.core.observable.Event()
        self.space: SpaceState | None = None
        self.limb: LimbState | None = None
        self.rigs: list[rigmodules.query.RigInfo] = []
        self.rig: rigmodules.query.RigInfo | None = None
        self.groups: list[ControlGroup] = []
        self.published = bmaya.maya.publishedload.PublishedLoadModel()   # follows the active rig's asset, rig and look
        bmaya.maya.activerig.ActiveRigTracker()   # the singleton: starts the callbacks when none runs
        bmaya.maya.activerig.ActiveRigTracker.changed.connect(self._on_active_rig_changed)
        self.refresh()

    def close(self) -> None:
        """Stops following the tracker and the selection. A view calls it when its window is destroyed, so a closed
        panel isn't refreshed on every active rig change."""
        bmaya.maya.activerig.ActiveRigTracker.changed.disconnect(self._on_active_rig_changed)
        self.watch_selection(False)

    def watch_selection(self, watch: bool) -> None:
        """Follows the selection for the space switch while a view is showing, and stops when it isn't. Safe to
        call with the same value twice."""
        registry = bmaya.maya.eventsregistry.EventsRegistry()
        key = f"{SELECTION_CALLBACK}_{id(self)}"
        if watch and key not in registry.callbacks:
            registry.add_selection_changed_callback(key, self._on_selection_changed)
        elif not watch:
            registry.unregister(key)
        if watch:
            self.refresh_space()
            self.refresh_limb()

    def refresh_limb(self) -> None:
        """Reads the IK/FK limb the selection names, and emits limb_changed when it differs from before. The
        selection names a limb when it is one to MAX_LIMB_SELECTION rig controls that all belong to one TwoBoneIk
        module, so a limb's group button shows it. A bigger selection is not read: select all costs no query."""
        limb = None
        controls = cmds.ls(selection=True, type=rigmodules.query.RIG_CONTROL_TYPE, long=True)
        if 0 < len(controls) <= MAX_LIMB_SELECTION:
            try:
                found = rigmodules.query.find_ik_fk_limb(controls[0])
                if found is not None and set(controls) <= set(cmds.ls(found.controls, long=True)):
                    limb = LimbState(found.module, found.controls, found.settings, found.blend)
            except RuntimeError as error:
                bmaya.core.log.error(f"The rig panel could not read the limb of {controls[0]}: {error}")
        if limb != self.limb:
            self.limb = limb
            self.limb_changed.emit()

    def set_ik_fk(self, mode: str, key: bool = False) -> None:
        """Switches the selected limb to "IK" or "FK" (setRigIkFkBlend): the limb's joints stay where they are. With
        key, all six controls, the settings control included, are keyed on the previous frame first and on the
        current frame after, so the animation holds the old mode up to the cut. One undo reverts all of it."""
        limb = self.limb
        if limb is None:
            raise RuntimeError("Select the controls of one two-bone IK limb.")
        if mode not in IK_FK_BLENDS:
            raise RuntimeError(f"The mode must be one of {', '.join(IK_FK_BLENDS)}, not {mode!r}.")
        if limb.mode == mode:
            return
        cmds.undoInfo(openChunk=True, chunkName="Switch IK/FK")
        try:
            if key:
                rigmodules.pose.key_controls(list(limb.controls), time=cmds.currentTime(query=True) - 1)
            cmds.setRigIkFkBlend(limb.module, blend=IK_FK_BLENDS[mode])
            if key:
                rigmodules.pose.key_controls(list(limb.controls))
        finally:
            cmds.undoInfo(closeChunk=True)
        self.refresh_limb()

    def refresh_space(self) -> None:
        """Reads the space switch of the selected control, and emits spaces_changed when it differs from before.
        Exactly one selected rig control is read, with one query. Nothing else is."""
        space = None
        controls = cmds.ls(selection=True, type=rigmodules.query.RIG_CONTROL_TYPE)
        if len(controls) == 1:
            try:
                found = rigmodules.query.find_control_space(controls[0])
            except RuntimeError as error:
                bmaya.core.log.error(f"The rig panel could not read the space of {controls[0]}: {error}")
                found = None
            if found is not None:
                current = sole_driver(found.weights) if found.constraint else found.current
                space = SpaceState(controls[0], found.constraint, found.labels, current, found.weights, found.module)
        if space != self.space:
            self.space = space
            self.spaces_changed.emit()

    def set_space(self, label: str, key: bool = False) -> None:
        """Switches the selected control to the space labelled label. The control keeps its place in the world
        (setRigControlSpace). With key, the control's channels are keyed on the previous frame first and on the
        current frame after, so the animation holds the old space up to the cut. One undo reverts all of it."""
        space = self._space()
        if label not in space.labels:
            raise RuntimeError(f"{space.control} has no space labelled {label!r}. It has: {', '.join(space.labels)}.")
        index = space.labels.index(label)
        if index == space.current:
            return
        if space.blendable:
            self.set_weights([1.0 if i == index else 0.0 for i in range(len(space.labels))], key=key)
            return
        self._switch("Switch space", space, key, lambda: cmds.setRigControlSpace(space.control, label=label))

    def set_weights(self, weights: list[float], key: bool = False) -> None:
        """Sets every driver's weight on the selected control's constraint, one per driver in the order of the labels, 0 to
        1. The control keeps its place in the world. With key, it is keyed on the previous frame first and on the current
        frame after. One undo reverts all of it."""
        space = self._space()
        if not space.blendable:
            raise RuntimeError(f"{space.control}'s space is not a constraint: it has no weights. Switch it with set_space.")
        if len(weights) != len(space.labels):
            raise RuntimeError(f"{space.control} has {len(space.labels)} drivers and {len(weights)} weights were given.")
        if tuple(weights) == space.weights:
            return
        self._switch("Set driver weights", space, key, lambda: rigmodules.constraint.set_weights(space.constraint, list(weights)))

    def add_driver(self, driver: str, label: str | None = None) -> None:
        """Adds a driver to the selected control's constraint at weight 0, so nothing moves. driver is an id from
        candidates(). RuntimeError for a control with no constraint, or a driver RigModules refuses."""
        space = self._constraint_space()
        rigmodules.constraint.add_driver(space.control, driver, label=label)
        self.refresh_space()

    def remove_driver(self) -> None:
        """Removes the last driver of the selected control's constraint. RuntimeError when it is the only one."""
        space = self._constraint_space()
        rigmodules.constraint.remove_driver(space.control)
        self.refresh_space()

    def candidates(self) -> list[rigmodules.query.ConstraintCandidate]:
        """The drivers the selected control may be given, for an add-driver menu. Read when the menu opens."""
        return rigmodules.query.get_constraint_candidates(self._space().control)

    def create_constraint(self, drivers: list[str], constraint_type: str = "Parent", weights: list[float] | None = None) -> None:
        """Makes a constraint on the one selected rig control from drivers (ids from candidates()), the first at weight 1 unless
        weights says otherwise. RuntimeError when the selection is not one rig control, or RigModules refuses."""
        controls = cmds.ls(selection=True, type=rigmodules.query.RIG_CONTROL_TYPE)
        if len(controls) != 1:
            raise RuntimeError("Select one rig control to constrain.")
        rigmodules.constraint.create(controls[0], drivers, weights=weights, constraint_type=constraint_type)
        self.refresh_space()

    def _space(self) -> SpaceState:
        if self.space is None:
            raise RuntimeError("Select one control that has a space switch.")
        return self.space

    def _constraint_space(self) -> SpaceState:
        space = self._space()
        if not space.blendable:
            raise RuntimeError(f"{space.control}'s space is not a constraint, so it has no drivers to change.")
        return space

    def _switch(self, name: str, space: SpaceState, key: bool, change: Callable[[], object]) -> None:
        """Runs change, keying the control around it when asked, as one undo chunk."""
        cmds.undoInfo(openChunk=True, chunkName=name)
        try:
            if key:
                rigmodules.pose.key_controls([space.control], time=cmds.currentTime(query=True) - 1)
            change()
            if key:
                rigmodules.pose.key_controls([space.control])
        finally:
            cmds.undoInfo(closeChunk=True)
        self.refresh_space()

    def refresh(self) -> None:
        """Reads the scene's rigs and the active rig's controls. A broken rig is logged and shown as no rig, so
        a Qt slot never raises."""
        self.rigs = []
        self.rig = None
        self.groups = []
        try:
            self.rigs = rigmodules.query.get_rigs()
            tracker = bmaya.maya.activerig.ActiveRigTracker.current()
            rig_root = tracker.rig_root if tracker is not None else None
            self.rig = next((rig for rig in self.rigs if rig.rig_root == rig_root), None)
            if self.rig is not None:
                self.groups = group_controls(rigmodules.query.get_rig_controls(self.rig.rig_root))
        except RuntimeError as error:
            bmaya.core.log.error(f"The rig panel could not read the rig: {error}")
            self.rigs, self.rig, self.groups = [], None, []
        rig = self.rig
        self.published.set_target(rig.asset_id if rig else None, rig.rig_name if rig else None,
                                  rig.look.name if rig and rig.look else None, force=True)
        self.changed.emit()
        self.refresh_space()   # the selected control may belong to another rig now
        self.refresh_limb()

    def set_active(self, rig_root: str) -> None:
        """Makes a rig of the scene the active rig. The tracker announces it and the session refreshes."""
        if all(rig.rig_root != rig_root for rig in self.rigs):
            raise RuntimeError(f"{rig_root} is not a rig in the scene. Refresh the panel.")
        bmaya.maya.activerig.ActiveRigTracker().set_rig_root(rig_root)

    def select_group(self, group: ControlGroup, add: bool = False) -> None:
        """Selects the group's controls, or adds them to the selection."""
        if add:
            cmds.select(list(group.controls), add=True)
        else:
            cmds.select(list(group.controls), replace=True)

    def select_all(self) -> None:
        bmaya.maya.posetools.select_all_controls_interactive()

    def select_mirrors(self) -> None:
        bmaya.maya.posetools.select_mirror_controls_interactive()

    def zero(self) -> None:
        bmaya.maya.posetools.zero_pose(bmaya.maya.posetools.get_scope())

    def mirror(self, left_to_right: bool | None = None) -> None:
        bmaya.maya.posetools.mirror_pose(bmaya.maya.posetools.get_scope(), left_to_right)

    def flip(self) -> None:
        bmaya.maya.posetools.flip_pose(bmaya.maya.posetools.get_scope())

    def key_rig(self) -> None:
        bmaya.maya.posetools.key_all_controls_interactive()

    def key_modules(self) -> None:
        bmaya.maya.posetools.key_selected_modules_interactive()

    def _on_active_rig_changed(self, rig_root: str | None) -> None:
        self.refresh()

    def _on_selection_changed(self, *args) -> None:
        self.refresh_space()
        self.refresh_limb()
