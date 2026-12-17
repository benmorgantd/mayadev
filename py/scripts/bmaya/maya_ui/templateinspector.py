"""The Rig Template Editor's properties sidebar: the rig's fields when nothing is selected, a module's when one is. It holds no
template. It is shown a template entry and says what the user changed by emitting `edited(text, apply)`, where `apply(template)`
makes the change with a function of `bmaya.core.rigtemplate.edit`. The window applies it to a copy, so each edit is one undo step.
"""

from __future__ import annotations

import functools
import json

from PySide6 import QtCore, QtGui, QtWidgets

from bmaya.core.rigtemplate import edit, graph as rig_graph, schema
from bmaya.maya_ui import filtercombo, remapfields, templatefields, theme, widgets

RIG_FIELDS = (("rigName", "Rig name", "The rig's name."), ("rigTemplateName", "Template name", "The template's own name."),
              ("rigAuthor", "Author", "Who wrote the template."))
PARENT_TITLES = {"parentStructure": "DAG parents", "matrixParentStructure": "Matrix parents"}
PARENT_TIPS = {"parentStructure": "A child plug's control is parented under the socket in the DAG.",
               "matrixParentStructure": "A child plug takes its matrix from the socket without being parented under it."}


class _Page(QtWidgets.QWidget):
    """The scrolled page. It never shrinks below what its layout needs, so a window shorter than the page scrolls it and never squeezes
    (and clips) the fields."""

    def event(self, event: QtCore.QEvent) -> bool:
        result = super().event(event)
        if event.type() in (QtCore.QEvent.Type.LayoutRequest, QtCore.QEvent.Type.Show):
            self.settle()
        return result

    def settle(self) -> None:
        """Makes the page at least as tall as its layout needs, now: the scroll area gives a new page the height of its window first."""
        if self.layout() is not None:
            needed = self.layout().totalMinimumSize().height()
            self.setMinimumHeight(needed)
            if self.height() < needed:
                self.resize(self.width(), needed)


GRAIN_SIZE = 96      # the grain tile's side in pixels
GRAIN_DENSITY = 0.22  # the share of its pixels that are specks
GRAIN_OPACITY = (10, 16)  # a speck's alpha, light and dark


def _grain_tile() -> QtGui.QPixmap:
    """A tile of faint light and dark specks, the same every time, that repeats without a visible seam."""
    import random
    rng = random.Random(7)
    image = QtGui.QImage(GRAIN_SIZE, GRAIN_SIZE, QtGui.QImage.Format.Format_ARGB32)
    image.fill(0)
    light, dark = QtGui.QColor(theme.SIDEBAR_GRAIN_LIGHT), QtGui.QColor(theme.SIDEBAR_GRAIN_DARK)
    for y in range(GRAIN_SIZE):
        for x in range(GRAIN_SIZE):
            if rng.random() < GRAIN_DENSITY:
                speck = QtGui.QColor(light if rng.random() < 0.5 else dark)
                speck.setAlpha(GRAIN_OPACITY[0] if speck == light else GRAIN_OPACITY[1])
                image.setPixelColor(x, y, speck)
    return QtGui.QPixmap.fromImage(image)


class Inspector(QtWidgets.QScrollArea):
    edited = QtCore.Signal(str, object)   # text for the undo stack, apply(template)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._grain = _grain_tile()
        self.setWidgetResizable(True)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setObjectName("transparentScroll")   # theme.py paints the page transparent, so the viewport's grain shows through
        self.shown_id = ""
        self._fields: dict[str, QtWidgets.QWidget] = {}
        self._problems_box: QtWidgets.QVBoxLayout | None = None
        self.show_nothing()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        """The sidebar's background: its own colour with a grain over it. A scroll area gets its viewport's paint events, and the page on top
        is transparent."""
        painter = QtGui.QPainter(self.viewport())
        painter.fillRect(event.rect(), QtGui.QColor(theme.SIDEBAR_BACKGROUND))
        painter.drawTiledPixmap(self.viewport().rect(), self._grain)

    # ---- what is shown ---------------------------------------------------------------------

    def show_rig(self, template: dict) -> None:
        page, form = self._new_page("Rig")
        for key, label, tip in RIG_FIELDS:
            field = templatefields.NameEdit()
            field.set_value(template.get(key, ""))
            field.setToolTip(tip)
            field.changed.connect(lambda value, key=key: self._emit(f"Set {key}", functools.partial(edit.set_rig_field, key=key, value=value)))
            form.addRow(label, field)
        self.shown_id = ""

    def show_nothing(self) -> None:
        self._new_page("Rig")
        self.shown_id = ""

    def show_module(self, template: dict, node: rig_graph.Node) -> None:
        try:
            entry = edit.find_module(template, node.id)
        except edit.EditError:
            self.show_entry(template, node)
            return
        page, form = self._new_page(f"{node.type} module")
        layout = page.layout()
        name = templatefields.NameEdit()
        name.set_value(node.id)
        name.setToolTip("The module's name: <camelCaseName>_##_<L|R|M>_MOD. Renaming rewrites every reference to it.")
        name.changed.connect(lambda value, old=node.id: self._rename(old, value))
        form.addRow("Name", name)
        type_label = QtWidgets.QLabel(node.type)
        type_label.setToolTip("A module's type is fixed. Remove the module and add another to change it.")
        form.addRow("Type", type_label)
        side = templatefields.SideRadio()
        side.set_value(str(entry.get("side", "Center")))
        side.changed.connect(lambda value, old=node.id: self._emit(f"Set side of {old}", functools.partial(edit.set_side, module=old, side=value)))
        form.addRow("Side", side)
        mirror = QtWidgets.QCheckBox("Mirror to the other side")
        mirror.setChecked(bool(entry.get("mirror", False)))
        mirror.setEnabled(str(entry.get("side", "Center")) in ("Left", "Right"))
        mirror.setToolTip("Builds the other side's copy of this module. Only a Left or Right module can mirror.")
        mirror.toggled.connect(lambda checked, old=node.id: self._emit(f"Set mirror of {old}", functools.partial(
            edit.set_field, module=old, key="mirror", value=True if checked else None)))
        form.addRow("", mirror)
        shape = filtercombo.FilterCombo(allow_free_text=False)   # the shape library is long: filter as you type
        current = str(entry.get("shapeType") or schema.SHAPE_DEFAULT)
        shapes = schema.control_shapes()
        shape.set_items(shapes if current in shapes else (current,) + shapes)   # a shape the plugin lacks stays
        shape.setCurrentText(current)
        shape.setToolTip(f"The shape of the module's controls. {schema.SHAPE_DEFAULT} is the default and is left out of the template.")
        shape.committed.connect(lambda text, old=node.id: self._emit(f"Set shape of {old}", functools.partial(
            edit.set_field, module=old, key="shapeType", value=None if text == schema.SHAPE_DEFAULT else text)))
        form.addRow("Shape", shape)

        arguments = widgets.CollapsibleSection("Arguments")
        args_form = QtWidgets.QFormLayout()
        args_form.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
        arguments.content_layout.addLayout(args_form)
        layout.addWidget(arguments)
        args = entry.get("moduleArgs") or {}
        known = schema.spec_for(node.type)
        for spec in known:
            args_form.addRow(self._label(spec), self._arg_widget(node.id, spec, args.get(spec.key)))
        for key in args:
            if key not in {spec.key for spec in known}:
                args_form.addRow(key, self._arg_widget(node.id, schema.ArgSpec(key, schema.JSON, tip="Not in RigModules' schema: edited as JSON." if schema.available() else "RigModules is not loaded: edited as JSON."), args[key]))

        for structure in edit.PARENT_KEYS:
            layout.addWidget(self._parents_section(node.id, structure, entry.get(structure) or {}))
        layout.addStretch(1)
        self._problems_box = QtWidgets.QVBoxLayout()
        layout.insertLayout(1, self._problems_box)
        self.update_problems(node)
        page.settle()
        self.shown_id = node.id

    def show_entry(self, template: dict, node: rig_graph.Node) -> None:
        """A constraint, solver or remap: the form of its kind, or the read only page for a kind that has none yet."""
        if node.kind == rig_graph.CONSTRAINT:
            self.show_constraint(template, node)
        elif node.kind == rig_graph.SOLVER:
            self.show_solver(template, node)
        elif node.kind == rig_graph.REMAP:
            self.show_remap(template, node)
        else:
            self.show_other(node)

    def show_constraint(self, template: dict, node: rig_graph.Node) -> None:
        try:
            entry = edit.find_entry(template, "constraints", node.id)
        except edit.EditError:
            self.show_other(node)
            return
        name_of = node.id
        page, form = self._new_page(f"{node.type} constraint")
        layout = page.layout()
        name = templatefields.NameEdit()
        name.set_value(node.id)
        name.setToolTip("The constraint's name: <camelCaseName>_##_<L|R|M>_CON. Unique among constraints, solvers and remaps.")
        name.changed.connect(lambda value: self._rename_entry("constraints", name_of, value))
        form.addRow("Name", name)

        kind = QtWidgets.QComboBox()
        types = schema.constraint_types()   # the first is the default, which the entry leaves out
        default_type = types[0] if types else ""
        kind.addItems(types if str(entry.get("type") or default_type) in types else (str(entry.get("type")),) + types)
        kind.setCurrentText(str(entry.get("type") or default_type))
        kind.setToolTip("What the active driver gives the control: Parent all of it, Orient its rotation, Point its position, Swing its swing "
                        "without the twist, Twist only its twist about the control's X.")
        kind.activated.connect(lambda _index: self._emit(f"Set type of {name_of}", functools.partial(
            edit.set_entry_field, key="constraints", name=name_of, field="type",
            value=None if kind.currentText() == default_type else kind.currentText())))
        form.addRow("Type", kind)

        control = templatefields.ControlField(rig_graph.control_choices(template), "module · control")
        control.set_value(str(entry.get("target") or ""), entry.get("targetControl"))
        control.setToolTip("The control that gets the spaces, from every control of the template's modules. plug: a control on a child plug of its "
                           "own, which takes one constraint. slot: a control with no child plug, such as an FkChain control after the first. owned: "
                           "a control that keeps its module's own space (a TwoBoneIk's pole and settings) and takes your drivers on top. "
                           "A control that is not listed can be typed as module.childPlug or as side, usage.")
        control.changed.connect(lambda value: self._emit(f"Set target of {name_of}", functools.partial(
            edit.set_constraint_target, name=name_of, target=value)))
        form.addRow("Control", control)
        note = self._owned_note(template, node)
        if note is not None:
            form.addRow("", note)
        mirror = QtWidgets.QCheckBox("Mirror to the other side")
        mirror.setChecked(bool(entry.get("mirror", False)))
        mirror.setToolTip("Builds the same constraint on the other side. The target must be on a Left or Right module.")
        mirror.toggled.connect(lambda checked: self._emit(f"Set mirror of {name_of}", functools.partial(
            edit.set_entry_field, key="constraints", name=name_of, field="mirror", value=True if checked else None)))
        form.addRow("", mirror)

        drivers = widgets.CollapsibleSection("Drivers")
        driver_list = templatefields.DriverList(rig_graph.driver_choices(template))
        driver_list.set_value(entry.get("drivers") or [])
        driver_list.changed.connect(lambda rows: self._emit(f"Set drivers of {name_of}", functools.partial(
            edit.set_constraint_drivers, name=name_of, drivers=rows)))
        weights = QtWidgets.QLabel()
        weights.setWordWrap(True)
        weights.setObjectName("weightsNote")

        def show_weights(*_args) -> None:
            """Says where the weights live for the control's kind and the rows now in the list: the kind comes from the template as it is, the rows
            from the list, so the line follows a driver being added before the edit is applied."""
            chosen = control.value()
            picked = {"target": chosen if isinstance(chosen, str) else "", "targetControl": chosen if isinstance(chosen, list) else None}
            weights.setText(rig_graph.weights_note(rig_graph.control_kind(template, picked), driver_list.value()))

        show_weights()
        driver_list.changed.connect(show_weights)
        control.changed.connect(show_weights)
        drivers.content_layout.addWidget(weights)
        drivers.content_layout.addWidget(driver_list)
        drivers.setToolTip("The spaces the control can follow. With one driver its weight is rig data; with several, each is a keyable space_<label> channel.")
        layout.addWidget(drivers)
        layout.addStretch(1)
        self._problems_box = QtWidgets.QVBoxLayout()
        layout.insertLayout(1, self._problems_box)
        self.update_problems(node)
        page.settle()
        self.shown_id = node.id

    def _owned_note(self, template: dict, node: rig_graph.Node) -> QtWidgets.QLabel | None:
        """What a module-owned control is, when the constraint's module has one (a TwoBoneIk's pole or settings control): it keeps its own
        space and takes your drivers on top, and is chosen with Target control, never as a Target plug."""
        module = rig_graph.split_ref(node.targets[0])[0] if node.targets else ""
        try:
            owned = rig_graph.owned_plugs(edit.find_entry(template, "rigModules", module)) if module else {}
        except edit.EditError:
            return None
        if not owned:
            return None
        lines = [f"{plug}: has its module's own space, which your drivers sit on top of. An own-module driver is refused ({reason})." for plug, reason in owned.items()]
        label = QtWidgets.QLabel("This module has controls with their own space.\n" + "\n".join(lines))
        label.setWordWrap(True)
        label.setToolTip("Such a control is written as a side and usage, never as a child plug. The weights of your drivers are space_<label> channels beside the module's own space channel. A control with locked channels is not held when a weight changes.")
        return label

    def show_solver(self, template: dict, node: rig_graph.Node) -> None:
        """A pose solver: the plugs it corrects, what drives it and how its poses are blended. The poses themselves are in the pose file."""
        try:
            entry = edit.find_entry(template, "poseSolvers", node.id)
        except edit.EditError:
            self.show_other(node)
            return
        name_of = node.id
        page, form = self._new_page("PoseSolver")
        layout = page.layout()
        plug_refs, socket_refs = rig_graph.ref_choices(template)
        modes, kernels, metrics = (schema.solver_values(key) for key in ("modes", "kernels", "metrics"))   # the first of each is its default
        mode = str(entry.get("mode") or (modes[0] if modes else "matrix"))
        name = templatefields.NameEdit()
        name.set_value(node.id)
        name.setToolTip("The solver's name: <camelCaseName>_##_<L|R|M>_CON. Unique among constraints, solvers and remaps.")
        name.changed.connect(lambda value: self._rename_entry("poseSolvers", name_of, value))
        form.addRow("Name", name)

        targets = templatefields.RefList(plug_refs, "module.childPlug", "Add Target", "Add a plug to correct. It gets one fixup.", "Remove this target.")
        targets.set_value(entry.get("targets") or [])
        targets.setToolTip("The child plugs that get a fixup. A plug is the target of one solver at most, and needs a control.")
        targets.changed.connect(lambda rows: self._emit(f"Set targets of {name_of}", functools.partial(edit.set_solver_targets, name=name_of, targets=rows)))
        form.addRow("Targets *", targets)

        drivers = templatefields.SolverDriverList(socket_refs, mode)
        drivers.set_value(entry.get("drivers") or [])
        drivers.changed.connect(lambda rows: self._emit(f"Set drivers of {name_of}", functools.partial(edit.set_solver_drivers, name=name_of, drivers=rows)))
        mode_box = self._choice("poseSolvers", name_of, "mode", modes, mode,
                                "matrix: the drivers are socket or control matrices. float: the drivers are control channels.")
        mode_box.currentTextChanged.connect(drivers.set_mode)
        form.addRow("mode", mode_box)
        form.addRow("kernel", self._choice("poseSolvers", name_of, "kernel", kernels, str(entry.get("kernel") or (kernels[0] if kernels else "")),
                                           "How a pose's weight falls off with distance."))
        form.addRow("metric", self._choice("poseSolvers", name_of, "metric", metrics, str(entry.get("metric") or (metrics[0] if metrics else "")),
                                           "How a matrix distance is measured: rotation, translation, or both (full)."))
        radius = templatefields.NumberField(0.0, 1e6, default=0.0, unset_tip="auto: the mean nearest-pose distance times 1.5.")
        radius.spin.setSpecialValueText("auto")   # the unset value shows as auto; a 0 typed in reads as a number and is reported
        radius.set_value(entry["radius"] if isinstance(entry.get("radius"), (int, float)) else None)
        radius.setToolTip("How far a pose reaches, above 0. Auto is the mean nearest-pose distance times 1.5.")
        radius.changed.connect(lambda value: self._emit(f"Set radius of {name_of}", functools.partial(
            edit.set_entry_field, key="poseSolvers", name=name_of, field="radius", value=value)))
        form.addRow("radius", radius)
        scale = templatefields.NumberField(0.001, 1e6, default=1.0)
        scale.set_value(entry.get("translationScale"))
        scale.setToolTip("Weighs translation against rotation in the full metric. Above 0.")
        scale.changed.connect(lambda value: self._emit(f"Set translationScale of {name_of}", functools.partial(
            edit.set_entry_field, key="poseSolvers", name=name_of, field="translationScale", value=value)))
        form.addRow("translationScale", scale)
        pose_file = templatefields.NameEdit("none: the rig builds with no poses")
        pose_file.set_value(str(entry.get("poseFile") or ""))
        pose_file.setToolTip("A *.rigposes.json file. A relative path resolves from the asset folder, beside rigs/. A named file that is missing is a build error.")
        pose_file.changed.connect(lambda value: self._emit(f"Set poseFile of {name_of}", functools.partial(
            edit.set_entry_field, key="poseSolvers", name=name_of, field="poseFile", value=value or None)))
        form.addRow("poseFile", pose_file)
        mirror = QtWidgets.QCheckBox("Mirror to the other side")
        mirror.setChecked(bool(entry.get("mirror", False)))
        mirror.setToolTip("Copies the solver to the other side, with its drivers and targets swapped. One pose file serves both sides.")
        mirror.toggled.connect(lambda checked: self._emit(f"Set mirror of {name_of}", functools.partial(
            edit.set_entry_field, key="poseSolvers", name=name_of, field="mirror", value=True if checked else None)))
        form.addRow("", mirror)

        section = widgets.CollapsibleSection("Drivers")
        section.content_layout.addWidget(drivers)
        section.setToolTip("What the poses are measured from. A pose is a place in the drivers' space; the weights come from the pose file.")
        layout.addWidget(section)
        note = QtWidgets.QLabel("The poses and their fixups are in the pose file, not the template.")
        note.setWordWrap(True)
        note.setProperty("muted", True)
        layout.addWidget(note)
        layout.addStretch(1)
        self._problems_box = QtWidgets.QVBoxLayout()
        layout.insertLayout(1, self._problems_box)
        self.update_problems(node)
        page.settle()
        self.shown_id = node.id

    def show_remap(self, template: dict, node: rig_graph.Node) -> None:
        """A remap: its channels, each a range mapping and a curve. Channels are kept in order, because `outputs[i]` is the channel in place i."""
        try:
            entry = edit.find_entry(template, "remaps", node.id)
        except edit.EditError:
            self.show_other(node)
            return
        name_of = node.id
        page, form = self._new_page("Remap")
        layout = page.layout()
        name = templatefields.NameEdit()
        name.set_value(node.id)
        name.setToolTip("The remap's name: <camelCaseName>_##_<L|R|M>_CON. Unique among constraints, solvers and remaps.")
        name.changed.connect(lambda value: self._rename_entry("remaps", name_of, value))
        form.addRow("Name", name)
        channels = remapfields.ChannelList()
        channels.set_value(entry.get("channels") or [])
        channels.changed.connect(lambda rows: self._emit(f"Set channels of {name_of}", functools.partial(
            edit.set_remap_channels, name=name_of, channels=rows)))
        section = widgets.CollapsibleSection("Channels")
        section.content_layout.addWidget(channels)
        section.setToolTip("Each channel reads a control channel, maps its range onto a curve and scales the result. Add new channels at the end.")
        layout.addWidget(section)
        layout.addStretch(1)
        self._problems_box = QtWidgets.QVBoxLayout()
        layout.insertLayout(1, self._problems_box)
        self.update_problems(node)
        page.settle()
        self.shown_id = node.id

    def _choice(self, key: str, name_of: str, field: str, items: tuple[str, ...], current: str, tip: str) -> QtWidgets.QComboBox:
        """A combo of the allowed values of an entry's field. The first item is the default, and choosing it leaves the field out."""
        combo = QtWidgets.QComboBox()
        default = items[0] if items else ""
        combo.addItems(items if current in items else (current,) + items)
        combo.setCurrentText(current)
        combo.setToolTip(f"{tip} {default} is the default and is left out of the template." if default else tip)
        combo.activated.connect(lambda _index: self._emit(f"Set {field} of {name_of}", functools.partial(
            edit.set_entry_field, key=key, name=name_of, field=field, value=None if combo.currentText() == default else combo.currentText())))
        return combo

    def _rename_entry(self, key: str, old: str, new: str) -> None:
        if new and new != old:
            self._emit(f"Rename {old}", functools.partial(edit.rename_entry, key=key, old=old, new=new))

    def show_other(self, node: rig_graph.Node) -> None:
        """A constraint, solver or remap: shown read only until their forms arrive."""
        page, form = self._new_page(f"{node.type} {node.kind}")
        form.addRow("Name", QtWidgets.QLabel(node.id))
        if node.targets:
            form.addRow("Targets", QtWidgets.QLabel("\n".join(node.targets)))
        if node.drivers:
            form.addRow("Drivers", QtWidgets.QLabel("\n".join(driver.ref for driver in node.drivers)))
        for line in node.summary:
            form.addRow("", QtWidgets.QLabel(line))
        note = QtWidgets.QLabel("Read only: editing this kind arrives with its form.")
        note.setProperty("muted", True)
        page.layout().addWidget(note)
        page.layout().addStretch(1)
        self._problems_box = QtWidgets.QVBoxLayout()
        page.layout().insertLayout(1, self._problems_box)
        self.update_problems(node)
        self.shown_id = node.id

    def update_problems(self, node: rig_graph.Node) -> None:
        """Shows what is wrong with the node, without rebuilding the fields the user may be typing in."""
        box = self._problems_box
        if box is None:
            return
        while box.count():
            item = box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for message in node.errors:
            label = QtWidgets.QLabel(message)
            label.setWordWrap(True)
            label.setProperty("error", True)
            box.addWidget(label)

    # ---- building the page -----------------------------------------------------------------

    def _new_page(self, title: str) -> tuple[QtWidgets.QWidget, QtWidgets.QFormLayout]:
        page = _Page()
        page.setObjectName("transparentScrollContents")
        outer = QtWidgets.QVBoxLayout(page)
        outer.setContentsMargins(8, 8, 8, 8)
        heading = QtWidgets.QLabel(title)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        outer.addWidget(heading)
        form = QtWidgets.QFormLayout()
        form.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
        outer.addLayout(form)
        old = self.takeWidget()   # not replaced in place: this may run inside a signal of one of the old page's own fields
        if old is not None:
            old.hide()
            old.deleteLater()
        self.setWidget(page)
        self._problems_box = None
        return page, form

    def _label(self, spec: schema.ArgSpec) -> QtWidgets.QLabel:
        label = QtWidgets.QLabel(spec.key + (" *" if spec.required else ""))
        label.setToolTip(spec.tip + ("\nRequired." if spec.required else ""))
        return label

    def _emit(self, text: str, apply) -> None:
        self.edited.emit(text, apply)

    def _set_arg(self, module: str, key: str, value: object) -> None:
        self._emit(f"Set {key} of {module}", functools.partial(edit.set_arg, module=module, key=key, value=value))

    def _arg_widget(self, module: str, spec: schema.ArgSpec, value: object) -> QtWidgets.QWidget:
        kind = spec.kind
        change = functools.partial(self._set_arg, module, spec.key)
        field: QtWidgets.QWidget
        if kind == schema.JOINTS:
            field = templatefields.JointList(minimum=spec.min_count if spec.required else 0, maximum=spec.max_count)
            field.set_value(value if isinstance(value, list) else [])
            field.changed.connect(lambda selectors: change([selector for selector in selectors if selector[1]] or None))
        elif kind == schema.JOINT:
            field = templatefields.JointSelector()
            field.set_value(value if isinstance(value, list) else [])
            field.changed.connect(lambda selector: change(selector if selector[1] else None))
        elif kind == schema.BOOL:
            field = QtWidgets.QCheckBox()
            field.setChecked(bool(value if value is not None else spec.default))
            field.toggled.connect(lambda checked: change(None if checked == bool(spec.default) else checked))
        elif kind in (schema.INT, schema.FLOAT):
            field = templatefields.NumberField(spec.minimum if spec.minimum is not None else -1e6, spec.maximum if spec.maximum is not None else 1e6,
                                               default=spec.default if spec.default is not None else (spec.minimum or 0), integer=kind == schema.INT)
            field.set_value(value)
            field.changed.connect(change)
        elif kind == schema.CHOICE:
            field = QtWidgets.QComboBox()
            field.addItems(spec.choices)
            field.setCurrentText(str(value if value is not None else spec.default))
            field.activated.connect(lambda _index, combo=field: change(None if combo.currentText() == spec.default else combo.currentText()))
        elif kind == schema.VECTOR3:
            field = templatefields.VectorField()
            field.set_value(value)
            field.changed.connect(change)
        elif kind == schema.NAMES:
            field = templatefields.NameList()
            field.set_value(value if isinstance(value, list) else [])
            field.changed.connect(lambda names: change([name for name in names if name] or None))
        elif kind == schema.NAME:
            field = templatefields.NameEdit()
            field.set_value(value if isinstance(value, str) else "")
            field.changed.connect(lambda text: change(text or None))
        else:
            field = self._json_field(value, change)
        field.setToolTip(spec.tip)
        self._fields[spec.key] = field
        return templatefields.padded(field) if kind in (schema.NAME, schema.CHOICE, schema.JSON, schema.JOINT) else field

    def _json_field(self, value: object, change) -> QtWidgets.QLineEdit:
        field = QtWidgets.QLineEdit("" if value is None else json.dumps(value))
        field.setPlaceholderText("JSON")

        def finished() -> None:
            text = field.text().strip()
            try:
                parsed = json.loads(text) if text else None
            except ValueError:
                theme.set_flag(field, "error", True)
                field.setToolTip("This is not valid JSON, so it was not applied.")
                return
            theme.set_flag(field, "error", False)
            change(parsed)
        field.editingFinished.connect(finished)
        return field

    def _parents_section(self, module: str, structure: str, parents: dict) -> QtWidgets.QWidget:
        section = widgets.CollapsibleSection(PARENT_TITLES[structure])
        section.setToolTip(PARENT_TIPS[structure])
        grid = QtWidgets.QFormLayout()
        section.content_layout.addLayout(grid)
        for plug, ref in parents.items():
            row = QtWidgets.QHBoxLayout()
            field = templatefields.NameEdit("module.socket")
            field.set_value(ref if isinstance(ref, str) else json.dumps(ref))
            field.changed.connect(lambda value, plug=plug: self._emit(f"Set parent of {module}.{plug}", functools.partial(
                edit.set_parent, module=module, structure=structure, plug=plug, ref=value or None)))
            remove = templatefields.icon_button("close", "Remove this parent. The plug then attaches to layout_00_M_MOD.end.")
            remove.clicked.connect(lambda _checked=False, plug=plug: self._emit(f"Remove parent of {module}.{plug}", functools.partial(
                edit.set_parent, module=module, structure=structure, plug=plug, ref=None)))
            row.addWidget(field, 1)
            row.addWidget(remove)
            grid.addRow(plug, row)
        add_row = QtWidgets.QHBoxLayout()
        plug_edit, ref_edit = templatefields.NameEdit("plug"), templatefields.NameEdit("module.socket")
        add = templatefields.icon_button("plus", "Add this parent.")

        def add_clicked() -> None:
            if plug_edit.value() and ref_edit.value():
                self._emit(f"Add parent of {module}.{plug_edit.value()}", functools.partial(
                    edit.set_parent, module=module, structure=structure, plug=plug_edit.value(), ref=ref_edit.value()))
        add.clicked.connect(add_clicked)
        plug_edit.returnPressed.connect(add_clicked)   # Enter in either field adds, as the plus does
        ref_edit.returnPressed.connect(add_clicked)
        add_row.addWidget(plug_edit, 1)
        add_row.addWidget(ref_edit, 2)
        add_row.addWidget(add)
        grid.addRow(add_row)
        return section

    def _rename(self, old: str, new: str) -> None:
        if new and new != old:
            self._emit(f"Rename {old}", functools.partial(edit.rename_module, old=old, new=new))
