"""The Asset Editor's Shapes tab view-model: the shape of the selected rig controls, edited across all of them
(RigModules design/asset-editor.md, D61, D104).

No Qt. A view connects to changed and reads summary, fields and enum_names. A rig control is a transform with one
native curve shape for each part of its shape (RigModules D104). Its `shapeType` attribute names the library shape the
curves started from, and its `shapeState` attribute holds the matrix that took that library shape to the curves
(translate, rotate and scale are read from it). The model changes the shape type with setRigControlShape, which places
the new library shape through that same matrix. Translate, rotate and scale edits compute a new matrix and give it to
setRigControlShape, which rebuilds the curves from the library shape about the control's origin. The plugin locks the
curves' control points, so a hand edit in the viewport cannot leave the matrix out of date. Alpha is `overrideColorA`
on the curves, and Xray is their `alwaysDrawOnTop`. An edit is either "set" (every selected control gets the value)
or "adjust" (each control's own value changes by it: translate, rotate and alpha add, scale multiplies), and is one
undo step.

The model reads the scene only while it is active, which the window sets for the tab that is showing.
"""

from __future__ import annotations

import json

import maya.cmds as cmds
import rigmodules.query

import bmaya.core.observable
import bmaya.maya.posetools
from bmaya.core import shapemath
from bmaya.core.fieldset import FieldSpec, FieldState, combine

SET, ADJUST = "set", "adjust"
AXES = ("X", "Y", "Z")
MAX_CONTROLS = 2000   # a bigger selection is not read
ALPHA_ATTR = "overrideColorA"
XRAY_ATTR = "alwaysDrawOnTop"
STATE_ATTR = "shapeState"


def _transform_fields() -> tuple[FieldSpec, ...]:
    specs = [FieldSpec("scale", "Scale", "float", tip="All three axes at once")]
    for group, label in (("scale", "Scale"), ("translate", "Translate"), ("rotate", "Rotate")):
        specs.extend(FieldSpec(f"{group}{axis}", f"{label} {axis}", "float") for axis in AXES)
    return tuple(specs)


SHAPE_TYPE_FIELD = FieldSpec("shapeType", "Shape", "choice",
                             tip="Its choices are the plugin's shape list. Choosing one replaces the control's curves")
APPEARANCE_FIELDS = (
    SHAPE_TYPE_FIELD,
    FieldSpec("xray", "Xray", "bool", tip="Let the shape draw in front of geometry"),
    FieldSpec("wireframeAlpha", "Alpha", "float", tip="0 to 1"),
)
TRANSFORM_FIELDS = _transform_fields()
_COMPONENTS = {f"{group}{axis}": (group, index) for group in ("translate", "rotate", "scale")
               for index, axis in enumerate(AXES)}


def get_curve_shapes(control: str) -> list[str]:
    """The curve shapes of a rig control, as full paths."""
    return cmds.listRelatives(control, shapes=True, type="nurbsCurve", fullPath=True) or []


def get_shape_transform(control: str) -> tuple[float, ...]:
    """The matrix that took the control's library shape to its curves, from its shapeState. The identity for a control
    with none (a rig built before the attribute) or one that is not readable."""
    if cmds.attributeQuery(STATE_ATTR, node=control, exists=True):
        try:
            matrix = json.loads(cmds.getAttr(f"{control}.{STATE_ATTR}") or "")["transform"]
            if len(matrix) == 16:
                return tuple(float(value) for value in matrix)
        except (ValueError, KeyError, TypeError):
            pass
    return shapemath.IDENTITY


class ShapeModel:
    """The shapes of the selected rig controls. changed emits with no arguments after a read."""

    def __init__(self, selection_changed: bmaya.core.observable.Event) -> None:
        self.changed = bmaya.core.observable.Event()
        self.active = False
        self.controls: list[str] = []
        self.fields: dict[str, FieldState] = {}
        self.enum_names: list[str] = []          # the shape types, in the library's order
        self.summary = ""
        self._scrubbing = False                  # a begin_scrub chunk is open
        self.clipboard: dict = {}               # the shape copy_shape took, for paste_shape
        selection_changed.connect(self._on_selection_changed)

    # ---- reading ---------------------------------------------------------------------------

    def set_active(self, active: bool) -> None:
        """A view calls it with True while the tab shows (and reads the selection then), False when it hides."""
        self.active = active
        if active:
            self.refresh()

    def refresh(self) -> None:
        """Reads the selected rig controls' shapes again."""
        selected = cmds.ls(selection=True, long=True) or []
        self.controls, self.fields = [], {}
        if len(selected) > MAX_CONTROLS:
            self.summary = f"{len(selected)} objects are selected. Select fewer to see their shapes."
            self.changed.emit()
            return
        self.controls = bmaya.maya.posetools.get_controls(selected, long=True)
        if self.controls:
            self.enum_names = list(cmds.getRigControlShapeTypes())
            self.fields = self._read_fields()
            self.summary = f"{len(self.controls)} rig control(s)"
        else:
            self.summary = "Select rig controls."
        self.changed.emit()

    def _read_fields(self) -> dict[str, FieldState]:
        values: dict[str, list] = {"shapeType": [], "xray": [], "wireframeAlpha": [], "scale": []}
        for name in _COMPONENTS:
            values[name] = []
        for control in self.controls:
            values["shapeType"].append(cmds.getAttr(control + ".shapeType"))
            curves = get_curve_shapes(control)
            values["xray"].append(bool(cmds.getAttr(curves[0] + "." + XRAY_ATTR)) if curves else True)
            values["wireframeAlpha"].append(float(cmds.getAttr(curves[0] + "." + ALPHA_ATTR)) if curves else 1.0)
            translate, rotate, scale = shapemath.decompose(get_shape_transform(control))
            parts = {"translate": translate, "rotate": rotate, "scale": scale}
            for name, (group, index) in _COMPONENTS.items():
                values[name].append(parts[group][index])
            values["scale"].append(scale[0] if abs(scale[0] - scale[1]) < 1e-6 and abs(scale[0] - scale[2]) < 1e-6 else None)
        return {name: combine(found) if None not in found else FieldState(None, True, len(found))
                for name, found in values.items()}

    # ---- editing ---------------------------------------------------------------------------

    def set_field(self, name: str, value: object, mode: str = SET) -> list[str]:
        """Sets one field on every selected control. mode is SET (the value replaces the field) or ADJUST (translate,
        rotate and alpha add the value to each control's own, scale multiplies it, and a shape type or a check box is
        set as in SET). Raises RuntimeError for no rig control selected, an unknown field or mode, or a value that is
        not valid, and changes nothing. Returns the controls changed."""
        if mode not in (SET, ADJUST):
            raise RuntimeError(f"The mode must be {SET!r} or {ADJUST!r}, not {mode!r}.")
        self.refresh()   # the scene may have changed since the last selection
        if not self.controls:
            raise RuntimeError("Select rig controls.")
        controls = list(self.controls)
        cmds.undoInfo(openChunk=True, chunkName="Set Control Shapes")
        try:
            if name == "shapeType":
                if value not in self.enum_names:
                    raise RuntimeError(f"{value!r} is not a shape. The shapes are: {', '.join(self.enum_names)}.")
                cmds.setRigControlShape(*controls, shapeType=value)
            else:
                edit = self._make_edit(name, value, mode)
                for control in controls:
                    edit(control)
        finally:
            cmds.undoInfo(closeChunk=True)
        self.refresh()
        return controls

    def _make_edit(self, name: str, value: object, mode: str):
        """A function of a control that applies the edit. Every check is done here, before any control is touched."""
        if name == "xray":
            flag = bool(value)

            def xray(control):
                for curve in get_curve_shapes(control):
                    cmds.setAttr(curve + "." + XRAY_ATTR, flag)
            return xray
        if name != "wireframeAlpha" and name != "scale" and name not in _COMPONENTS:
            raise RuntimeError(f"{name!r} is not a shape field.")
        number = self._number(name, value)
        if name == "wireframeAlpha":
            def alpha(control):
                for curve in get_curve_shapes(control):
                    current = cmds.getAttr(curve + "." + ALPHA_ATTR)
                    new = current + number if mode == ADJUST else number
                    cmds.setAttr(curve + "." + ALPHA_ATTR, min(1.0, max(0.0, new)))
            return alpha

        group, indexes = ("scale", (0, 1, 2)) if name == "scale" else (_COMPONENTS[name][0], (_COMPONENTS[name][1],))
        if group == "scale" and number == 0.0:
            raise RuntimeError("A scale of 0 flattens the shape. Use a small number.")

        def transform(control):
            old = get_shape_transform(control)
            translate, rotate, scale = (list(part) for part in shapemath.decompose(old))
            target = {"translate": translate, "rotate": rotate, "scale": scale}[group]
            for index in indexes:
                if mode == SET:
                    target[index] = number
                elif group == "scale":
                    target[index] *= number
                else:
                    target[index] += number
            # The plugin rebuilds the curves from the library shape through the matrix and records it in shapeState. The
            # curves' control points are locked, so the plugin is the only way to change them.
            cmds.setRigControlShape(control, shapeTransform=list(shapemath.compose(translate, rotate, scale)))
        return transform

    def begin_scrub(self) -> None:
        """Opens one undo chunk that the nudges of a drag then share, so one undo takes the whole drag back. The chunk
        the edits open inside it are folded into it by Maya. Does nothing when a drag is already open."""
        if not self._scrubbing:
            cmds.undoInfo(openChunk=True, chunkName="Scrub Control Shapes")
            self._scrubbing = True

    def end_scrub(self) -> None:
        """Closes the chunk begin_scrub opened. Does nothing when none is open."""
        if self._scrubbing:
            self._scrubbing = False
            cmds.undoInfo(closeChunk=True)

    def nudge_field(self, name: str, amount: float, mode: str = SET) -> list[str]:
        """Moves one number field by amount, as a drag on it does. In SET mode with every control agreeing on the value
        the field becomes value + amount. In ADJUST mode, or when the controls disagree, each control's own value
        changes by it (scale multiplies by 1 + amount, so a nudge never reaches 0). Returns the controls changed."""
        if name not in _COMPONENTS and name not in ("scale", "wireframeAlpha"):
            raise RuntimeError(f"{name!r} is not a number field.")
        state = self.fields.get(name)
        if mode == SET and state is not None and not state.mixed and state.value is not None:
            return self.set_field(name, float(state.value) + amount, SET)
        is_scale = name.startswith("scale")
        if is_scale and 1.0 + amount <= 0.0:
            raise RuntimeError("That would scale the shape to 0 or below.")
        return self.set_field(name, 1.0 + amount if is_scale else amount, ADJUST)

    def copy_shape(self) -> dict:
        """Remembers the shape of the active control (the last one selected): its type, the matrix that places it, xray
        and alpha. Returns the copy. Raises RuntimeError with no rig control selected."""
        self.refresh()
        if not self.controls:
            raise RuntimeError("Select the rig control to copy the shape from.")
        control = self.controls[-1]
        curves = get_curve_shapes(control)
        self.clipboard = {
            "control": control,
            "shapeType": cmds.getAttr(control + ".shapeType"),
            "transform": list(get_shape_transform(control)),
            "xray": bool(cmds.getAttr(curves[0] + "." + XRAY_ATTR)) if curves else True,
            "alpha": float(cmds.getAttr(curves[0] + "." + ALPHA_ATTR)) if curves else 1.0,
        }
        return self.clipboard

    def paste_shape(self) -> list[str]:
        """Gives every selected rig control the copied shape: type, placement, xray and alpha, as one undo step. Raises
        RuntimeError when nothing is copied or no rig control is selected. Returns the controls changed."""
        if not self.clipboard:
            raise RuntimeError("Copy a shape first.")
        self.refresh()
        if not self.controls:
            raise RuntimeError("Select the rig controls to paste the shape onto.")
        controls, copied = list(self.controls), self.clipboard
        cmds.undoInfo(openChunk=True, chunkName="Paste Control Shape")
        try:
            cmds.setRigControlShape(*controls, shapeType=copied["shapeType"], shapeTransform=copied["transform"])
            for control in controls:
                for curve in get_curve_shapes(control):
                    cmds.setAttr(curve + "." + XRAY_ATTR, copied["xray"])
                    cmds.setAttr(curve + "." + ALPHA_ATTR, copied["alpha"])
        finally:
            cmds.undoInfo(closeChunk=True)
        self.refresh()
        return controls

    @staticmethod
    def _number(name: str, value: object) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            raise RuntimeError(f"{name} needs a number, not {value!r}.") from None

    def mirror(self, left_to_right: bool, fallback_rig_root: str | None = None) -> list[str]:
        """Mirrors the control shapes of every rig the selected controls belong to, or of fallback_rig_root when
        none is selected: Left onto Right, or Right onto Left (mirrorRigControlShapes). Returns the controls changed."""
        roots: list[str] = []
        for control in self.controls:
            info = rigmodules.query.find_rig_info(control)
            if info is not None and info.rig_root not in roots:
                roots.append(info.rig_root)
        if not roots and fallback_rig_root:
            roots.append(fallback_rig_root)
        if not roots:
            raise RuntimeError("Select rig controls, or choose a rig that is in the scene.")
        changed: list[str] = []
        cmds.undoInfo(openChunk=True, chunkName="Mirror Control Shapes")
        try:
            for root in roots:
                changed.extend(cmds.mirrorRigControlShapes(root, leftToRight=left_to_right) or [])
        finally:
            cmds.undoInfo(closeChunk=True)
        self.refresh()
        return changed

    def select_module_controls(self) -> list[str]:
        """Selects every control of the modules of the selected controls. Returns the controls selected."""
        return bmaya.maya.posetools.select_module_controls(self.controls)

    def _on_selection_changed(self) -> None:
        if self.active:
            self.refresh()
