"""The Asset Editor's Guides tab (RigModules D93, design/skeleton-guides.md): the scene's guides as a tree, a properties
panel for the selected ones, a menu of tools, a Make menu (Make Skeleton with a preview first) and a Presets button with its popup.

Qt only, no Maya. Every menu entry is one call on the GuidesModel, run through the editor's run(), which sends an error to
the log and the status line. A scroll area holds everything, so a window shorter than the tab scrolls and never squeezes
a section. The Guides list and Properties are sections that fold (and stay folded between sessions).

The properties panel (bmaya.core.asset.guidefields says what it shows and which command an edit calls) follows the
selection, in the tree or in the viewport. It is a MixedFieldForm, so a setting the selected guides disagree on says Mixed,
and an edit changes it on every selected guide it applies to. An edit that moves joints (the placement) applies at once
and the status line gives the average error. The presets are behind the Presets button, a popup with the list and Load, Add, Rename and Remove.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6 import QtCore, QtGui, QtWidgets

import bmaya.core.asset.guidefields
import bmaya.core.asset.guidepresets
import bmaya.maya.guidesmodel
import bmaya.maya_ui.menuactions
from bmaya.maya_ui.assetwidgets import MixedFieldForm
from bmaya.maya_ui.widgets import CollapsibleSection, ListPopup, confirm_report   # confirm_report: Make Skeleton

SOURCE_LABELS = {bmaya.core.asset.guidepresets.SHIPPED: "shipped", bmaya.core.asset.guidepresets.USER: "user"}
TREE_COLUMNS = ("Guide", "Kind", "Side", "Joints", "Warnings")


def describe_report(report: dict) -> str:
    """The preview of Make Skeleton as text: what it creates, moves and changes, and what no guide makes."""
    lines = []
    for key, verb in (("created", "Create"), ("moved", "Move"), ("changed", "Change"), ("unguided", "Leave (no guide makes them)")):
        names = report.get(key) or []
        if names:
            lines.append(f"{verb} {len(names)}: " + ", ".join(names))
    return "\n".join(lines) or "Nothing would change."


KINDS = ("point", "chain", "limb", "aim", "marker")
SIDES = ("Center", "Left", "Right")
NO_PARENT = "(none: the set root)"
# A kind's fixed joint count, and the joint names a limb or an aim starts with (the author edits them).
FIXED_JOINT_COUNTS = {"point": 1, "limb": 3, "aim": 3, "marker": 1}
DEFAULT_JOINT_NAMES = {"limb": "upper, lower, end", "aim": "base, target, up"}
# A chain's shape: its label, and the (placement, curve fit) it passes to RigModules. A curve rides a few shape pins, so a long
# curved chain such as a tail is shaped with them; the cv fit makes them control vertices, which the curve does not touch.
CHAIN_SHAPES = {
    "Pin per joint": ("pins", None),
    "Curve through pins": ("curve", "through"),
    "Curve with CV pins": ("curve", "cv"),
}


class AddGuideDialog(QtWidgets.QDialog):
    """Asks for a new guide: its type, side and joint count in combo boxes, its name, and what it hangs from.

    The joint count is a chain's only choice: the other kinds show their fixed count, greyed. A limb and an aim take their
    joint names from a text field. values() is what GuidesModel.add_guide takes."""

    def __init__(self, parent: QtWidgets.QWidget, guides: list[dict], selected: list[str]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Guide")
        self.setMinimumWidth(380)
        form = QtWidgets.QFormLayout(self)
        self.kind_combo = QtWidgets.QComboBox()
        self.kind_combo.addItems(KINDS)
        self.kind_combo.setCurrentText("chain")
        self.side_combo = QtWidgets.QComboBox()
        self.side_combo.addItems(SIDES)
        self.count_combo = QtWidgets.QComboBox()
        self.count_combo.addItems([str(count) for count in range(2, 33)])
        self.count_combo.setCurrentText("5")
        self.shape_combo = QtWidgets.QComboBox()
        self.shape_combo.addItems(list(CHAIN_SHAPES))
        self.shape_combo.setToolTip("How a chain's joints are placed: a pin each, or along a curve that a few shape pins shape. "
                                    "With CV pins the curve starts and ends on the first and last pin and is pulled toward the rest.")
        self.name_edit = QtWidgets.QLineEdit()
        self.name_edit.setPlaceholderText("camelCase, no underscore (tail, arm)")
        self.joint_names_edit = QtWidgets.QLineEdit()
        self.joint_names_edit.setToolTip("The joint names, separated by commas")
        self.parent_combo = QtWidgets.QComboBox()
        self.parent_combo.setEditable(True)
        self.parent_combo.setToolTip("The guide joint it hangs from: <guide>.<joint number> or <guide>.end")
        self.parent_combo.addItem(NO_PARENT)
        for guide in guides:
            self.parent_combo.addItem(f"{guide['name']}.end")
        if selected and f"{selected[-1]}.end" in [self.parent_combo.itemText(i) for i in range(self.parent_combo.count())]:
            self.parent_combo.setCurrentText(f"{selected[-1]}.end")
        form.addRow("Type", self.kind_combo)
        form.addRow("Side", self.side_combo)
        form.addRow("Joint count", self.count_combo)
        form.addRow("Shape", self.shape_combo)
        form.addRow("Name", self.name_edit)
        form.addRow("Joint names", self.joint_names_edit)
        form.addRow("Parent", self.parent_combo)
        self.buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                                  | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self.kind_combo.currentTextChanged.connect(self._sync)
        self.name_edit.textChanged.connect(self._sync)
        self._sync()

    def kind(self) -> str:
        return self.kind_combo.currentText()

    def _sync(self) -> None:
        kind = self.kind()
        is_chain = kind == "chain"
        self.count_combo.setEnabled(is_chain)
        self.shape_combo.setEnabled(is_chain)
        if not is_chain:
            # The fixed count shows in the greyed box, so the author sees what the kind makes.
            fixed = str(FIXED_JOINT_COUNTS[kind])
            if self.count_combo.findText(fixed) < 0:
                self.count_combo.addItem(fixed)
            self.count_combo.setCurrentText(fixed)
        has_names = kind in DEFAULT_JOINT_NAMES
        self.joint_names_edit.setEnabled(has_names)
        if has_names:
            if not self.joint_names_edit.text() or self.joint_names_edit.text() in DEFAULT_JOINT_NAMES.values():
                self.joint_names_edit.setText(DEFAULT_JOINT_NAMES[kind])
        else:
            self.joint_names_edit.clear()
        self.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setEnabled(bool(self.name_edit.text().strip()))

    def values(self) -> dict:
        """The arguments of GuidesModel.add_guide."""
        kind = self.kind()
        parent = self.parent_combo.currentText().strip()
        names = [name.strip() for name in self.joint_names_edit.text().split(",") if name.strip()]
        placement, curve_fit = CHAIN_SHAPES[self.shape_combo.currentText()] if kind == "chain" else (None, None)
        return {"kind": kind, "placement": placement, "curve_fit": curve_fit,
                "name": self.name_edit.text().strip(), "side": self.side_combo.currentText(),
                "joint_count": int(self.count_combo.currentText()) if kind == "chain" else None,
                "joint_names": names if kind in DEFAULT_JOINT_NAMES else None,
                "parent": None if not parent or parent == NO_PARENT else parent}




class GuidesPanel(QtWidgets.QScrollArea):
    """The tab. status is called with a line for the editor's status label."""

    def __init__(self, model: bmaya.maya.guidesmodel.GuidesModel, run: Callable[[Callable[[], object]], None],
                 status: Callable[[str], None], settings: QtCore.QSettings | None = None,
                 parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = model
        self._run = run
        self._status = status
        self._picking = False   # a row of the tree is being picked: reload must not rebuild the tree under its own signal
        self.setWidgetResizable(True)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setMinimumWidth(0)
        # A scroll area paints its viewport in the lighter "base" colour, so the tab would not match the others: the theme
        # paints these three transparent by name, so the tab's own background shows through.
        self.setObjectName("transparentScroll")
        self.viewport().setObjectName("transparentScrollViewport")
        content = QtWidgets.QWidget()
        content.setObjectName("transparentScrollContents")
        layout = QtWidgets.QVBoxLayout(content)
        layout.addLayout(self._build_top_row())
        self.summary = QtWidgets.QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        # The sections stack, and the open guides section takes the spare height. A window shorter than their content scrolls.
        layout.addWidget(self._build_guides_section(), 1)
        layout.addWidget(self._build_properties_section())
        layout.addStretch(0)
        for section, key in ((self.guides_section, "guides/listOpen"), (self.properties_section, "guides/propertiesOpen")):
            section.remember(settings, key)
        self.setWidget(content)
        model.changed.connect(self.reload)
        self.reload()

    # ---- building --------------------------------------------------------------------------

    def _entry(self, menu: QtWidgets.QMenu, text: str, tip: str, command: Callable[[], object],
               checkable: bool = False) -> QtGui.QAction:
        """A menu entry that runs command through the editor's run() (an error goes to the log and the status line)."""
        return bmaya.maya_ui.menuactions.add_action(menu, text, lambda: self._run(command), tip, checkable)

    def _build_top_row(self) -> QtWidgets.QHBoxLayout:
        """The Tools and Make menus, the Presets button and the display size, which is how the guides look."""
        row = QtWidgets.QHBoxLayout()
        self.menu_bar = QtWidgets.QMenuBar()
        self.menu_bar.setObjectName("tabMenuBar")   # theme.py styles it by this name
        self.menu_bar.setNativeMenuBar(False)
        self.menu_bar.setSizePolicy(QtWidgets.QSizePolicy.Policy.Maximum, QtWidgets.QSizePolicy.Policy.Fixed)
        self.tools_menu = bmaya.maya_ui.menuactions.add_menu(self.menu_bar, "Tools")
        self.make_menu = bmaya.maya_ui.menuactions.add_menu(self.menu_bar, "Make")
        for menu in (self.tools_menu, self.make_menu):
            menu.setToolTipsVisible(True)
        self.add_action = self._entry(self.tools_menu, "Add Guide...", "Make a new guide: pick its type, side and joint count",
                                      self._add_guide)
        self.duplicate_action = self._entry(self.tools_menu, "Duplicate", "Duplicate each selected guide, with its children",
                                            self.model.duplicate_selected)
        self.rename_action = self._entry(self.tools_menu, "Rename...", "Rename the selected guide and its nodes. The guides under it "
                                         "stay under it", self._rename_guide)
        self.delete_action = self._entry(self.tools_menu, "Delete", "Delete each selected guide whole, with its Right guide and every "
                                         "guide hanging from it (they are deleted too, not re-parented). Maya's undo brings it back", self.model.delete_selected)
        self.tools_menu.addSeparator()
        self.mirror_on_action = self._entry(self.tools_menu, "Mirror On", "Make the Right side of each selected Left guide follow it "
                                            "live", lambda: self.model.set_mirror(True))
        self.mirror_off_action = self._entry(self.tools_menu, "Mirror Off", "Keep the Right side of each selected guide as it is, as "
                                             "its own guides", lambda: self.model.set_mirror(False))
        self.fit_action = self._entry(self.tools_menu, "Fit Lengths", "Set a selected curve chain's segment lengths to what its curve "
                                      "gives", self.model.fit_lengths)
        self.tools_menu.addSeparator()
        self.from_skeleton_action = self._entry(
            self.tools_menu, "Create Guides from Skeleton", "Make guides that rebuild the skeleton in the scene, and its markers. The "
            "rig's template says which joints are a limb or an aim. The skeleton is not changed.", self._make_guides_from_skeleton)
        self.make_skeleton_action = self._entry(self.make_menu, "Make Skeleton...", "Shows what the guides would create, move and "
                                                "change, then asks before making it", self._make_skeleton)
        self.make_markers_action = self._entry(self.make_menu, "Make Markers", "Make the markers the marker guides describe, on the "
                                               "skeleton", self.model.make_markers)
        self.make_menu.addSeparator()
        self.remove_unguided_action = bmaya.maya_ui.menuactions.add_action(
            self.make_menu, "Remove joints no guide makes", None, "Off by default: a joint made by hand is left alone.", checkable=True)
        row.addWidget(self.menu_bar)
        row.addWidget(self._build_presets_button())
        row.addStretch(1)
        row.addWidget(QtWidgets.QLabel("Display size"))
        self.size_spin = QtWidgets.QDoubleSpinBox()
        self.size_spin.setRange(0.01, 1000.0)
        self.size_spin.setDecimals(2)
        self.size_spin.setSingleStep(0.5)
        self.size_spin.setToolTip("The size of every guide's pin spheres, axes and joint frames. Raise it for a rig built in "
                                  "centimetres.")
        # The arrows change the value without an editingFinished, so they are read through valueChanged. With keyboard tracking off a
        # typed value is read on Enter or when the field loses focus, not per digit.
        self.size_spin.setKeyboardTracking(False)
        self.size_spin.valueChanged.connect(self._on_size_edited)
        self.size_spin.editingFinished.connect(self._on_size_edited)
        row.addWidget(self.size_spin)
        return row

    def _build_presets_button(self) -> QtWidgets.QPushButton:
        """The Presets button and the popup it opens: the list of presets and Load, Add, Rename and Remove. Only a user preset can be
        renamed or removed, and a shipped one can only be loaded."""
        self.presets_button = QtWidgets.QPushButton("Presets")
        self.presets_button.setToolTip("The guide presets: load one, save the selected guides as a new one, rename or remove yours")
        self.presets_popup = ListPopup(self)
        user = bmaya.core.asset.guidepresets.USER
        self.load_preset_button = self.presets_popup.add_button(
            "Load", lambda preset: self._run(lambda: self._load_preset(preset)),
            "Create the picked preset's guides, under a guide pin when you name one", lambda preset: preset is not None)
        self.add_preset_button = self.presets_popup.add_button(
            "Add...", lambda preset: self._run(self._create_preset), "Save the selected guides as a user preset in the project's presets "
            "folder. It writes one file and nothing else.", lambda preset: bool(self.model.selected) and self.model.project_root() is not None)
        self.rename_preset_button = self.presets_popup.add_button(
            "Rename...", lambda preset: self._run(lambda: self._rename_preset(preset)), "Rename the picked user preset",
            lambda preset: preset is not None and preset.source == user)
        self.remove_preset_button = self.presets_popup.add_button(
            "Remove", lambda preset: self._run(lambda: self._delete_preset(preset)), "Remove the picked user preset",
            lambda preset: preset is not None and preset.source == user)
        self.presets_popup.item_activated.connect(lambda preset: self._run(lambda: self._load_preset(preset)))
        self.presets_button.clicked.connect(lambda: self.presets_popup.show_below(self.presets_button))
        return self.presets_button

    def _build_guides_section(self) -> CollapsibleSection:
        self.guides_section = CollapsibleSection("Guides")
        layout = self.guides_section.content_layout
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setColumnCount(len(TREE_COLUMNS))
        self.tree.setHeaderLabels(TREE_COLUMNS)
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setMinimumHeight(160)
        self.tree.itemSelectionChanged.connect(self._on_rows_picked)
        layout.addWidget(self.tree)
        return self.guides_section

    def _build_properties_section(self) -> CollapsibleSection:
        """The settings of the selected guides: one form, each field its value over the selection or Mixed."""
        self.properties_section = CollapsibleSection("Properties")
        layout = self.properties_section.content_layout
        self.properties_hint = QtWidgets.QLabel("Select a guide in the list or in the viewport to edit it.")
        self.properties_hint.setProperty("muted", True)
        self.properties_note = QtWidgets.QLabel()
        self.properties_note.setProperty("muted", True)
        self.properties_note.setWordWrap(True)
        self.properties_warnings = QtWidgets.QLabel()
        self.properties_warnings.setProperty("warning", True)
        self.properties_warnings.setWordWrap(True)
        self.properties_form = MixedFieldForm(bmaya.core.asset.guidefields.FIELDS)
        self.properties_form.field_edited.connect(self._on_field_edited)
        self.properties_form.field_nudged.connect(self._on_field_nudged)
        self.properties_form.scrub_started.connect(self.model.begin_scrub)
        self.properties_form.scrub_finished.connect(self.model.end_scrub)
        for widget in (self.properties_hint, self.properties_note, self.properties_warnings, self.properties_form):
            layout.addWidget(widget)
        return self.properties_section

    # ---- reading the model -----------------------------------------------------------------

    def reload(self) -> None:
        model = self.model
        self.summary.setText(model.summary)
        self.size_spin.blockSignals(True)
        self.size_spin.setValue(model.display_size)
        self.size_spin.blockSignals(False)
        if not self._picking:
            self._fill_tree()
        self._fill_presets()
        has_guides = bool(model.guides)
        has_selection = bool(model.selected)
        for action in (self.duplicate_action, self.delete_action, self.mirror_on_action, self.mirror_off_action, self.fit_action):
            action.setEnabled(has_selection)
        self.rename_action.setEnabled(len(model.selected) == 1)
        self.from_skeleton_action.setEnabled(model.has_skeleton())
        self.make_skeleton_action.setEnabled(has_guides)
        self.make_markers_action.setEnabled(has_guides)
        self._show_properties()

    def _show_properties(self) -> None:
        """Fills the properties form from the selected guides. It sets, never edits: no command is called."""
        guides = self.model.selected_guides()
        views = bmaya.core.asset.guidefields.field_views(guides)
        form = self.properties_form
        form.set_states({name: view.state for name, view in views.items()})
        # The name box fits the longest guide name of the scene, so no name is cut off.
        name_box = form.editors["name"]
        widest = max((name_box.fontMetrics().horizontalAdvance(guide["name"]) for guide in self.model.guides), default=0)
        name_box.setMinimumWidth(max(widest + 40, name_box.minimumSizeHint().width()))   # 40: the drop-down arrow and padding
        for name, view in views.items():
            form.set_field_visible(name, view.visible)
            form.set_field_enabled(name, view.editable)
        note = bmaya.core.asset.guidefields.selection_note(guides)
        self.properties_hint.setVisible(not guides)
        self.properties_note.setText(note)
        self.properties_note.setVisible(bool(note))
        warnings = bmaya.core.asset.guidefields.warning_text(guides)
        self.properties_warnings.setText(warnings)
        self.properties_warnings.setVisible(bool(warnings))
        form.setVisible(bool(guides))

    def _fill_tree(self) -> None:
        """One row per guide, under its parent guide. A guide whose parent is not in the scene is a top row."""
        self.tree.blockSignals(True)
        self.tree.clear()
        by_name = {guide["name"]: guide for guide in self.model.guides}
        items: dict[str, QtWidgets.QTreeWidgetItem] = {}
        for guide in self.model.guides:
            warnings = guide["warnings"]
            item = QtWidgets.QTreeWidgetItem([guide["name"], guide["kind"], guide["side"], str(guide["jointCount"]),
                                              str(len(warnings)) if warnings else ""])
            item.setToolTip(4, "\n".join(warnings))
            items[guide["name"]] = item
        for guide in self.model.guides:
            parent = guide.get("parent")
            parent_name = parent[0] if parent else None
            if parent_name in by_name:
                items[parent_name].addChild(items[guide["name"]])
            else:
                self.tree.addTopLevelItem(items[guide["name"]])
        self.tree.expandAll()
        for name in self.model.selected:
            items[name].setSelected(True)
        for column in range(len(TREE_COLUMNS)):
            self.tree.resizeColumnToContents(column)
        self.tree.blockSignals(False)

    def _fill_presets(self) -> None:
        self.presets_popup.set_items([(f"{preset.name}  ({SOURCE_LABELS[preset.source]})", preset,
                                       "Built in: it can only be loaded" if preset.source == bmaya.core.asset.guidepresets.SHIPPED else "Yours")
                                      for preset in self.model.presets])

    # ---- commands --------------------------------------------------------------------------

    def _on_field_edited(self, name: str, value: object) -> None:
        self._run(lambda: self._edit_field(name, value))
        self._show_properties()   # shows what the scene holds: the edit may have been refused, cancelled or changed nothing

    def _on_field_nudged(self, name: str, amount: float) -> None:
        """A middle-button drag on a number field: the value, shifted by amount, goes through the same edit. A mixed field is not
        nudged (there is no one value to shift): the status line says so."""
        current = self.properties_form.values().get(name)
        if current is None:
            if self.properties_form.specs[name].label and self.properties_form.editors[name].isEnabled():
                self._status(f"{self.properties_form.specs[name].label} is Mixed: type a value to set it on every selected guide.")
            return
        self._on_field_edited(name, max(bmaya.core.asset.guidefields.MINIMUMS.get(name, 0), int(current + amount)))

    def _edit_field(self, name: str, value: object) -> None:
        """One edit of a property: its commands, one per selected guide it applies to. A change of placement applies at once (the joints move by
        the fit's error, which the status line gives afterwards), as one undo step."""
        calls = self.model.plan_edit(name, value)
        if not calls:
            return
        before = list(self.model.guides)
        results = self.model.apply_calls(calls)
        if name in bmaya.core.asset.guidefields.PLACEMENT_FIELDS:
            text = bmaya.core.asset.guidefields.placement_summary(results)
        else:
            text = f"Changed {len(calls)} guide(s)"
        clash = bmaya.core.asset.guidefields.new_clashes(before, self.model.guides)
        more = f" (and {len(clash) - 1} more)" if len(clash) > 1 else ""
        self._status(text + (f". Warning: {clash[0]}{more}" if clash else ""))

    def _on_size_edited(self, *_value: float) -> None:
        size = self.size_spin.value()
        if abs(size - self.model.display_size) > 1e-9:
            self._run(lambda: self.model.set_display_size(size))

    def _on_rows_picked(self) -> None:
        names = sorted(item.text(0) for item in self.tree.selectedItems())
        # The model reads the scene again after the selecting and tells the panel to reload. Clearing the tree inside its own
        # selection signal crashed a GUI Maya, and the rows already show what was picked.
        self._picking = True
        try:
            self._run(lambda: self.model.select(names))
        finally:
            self._picking = False

    def _add_guide(self) -> None:
        dialog = AddGuideDialog(self, self.model.guides, self.model.selected)
        if dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            pin = self.model.add_guide(**dialog.values())
            self._status(f"Added the guide {pin}")

    def _rename_guide(self) -> None:
        if len(self.model.selected) != 1:
            return
        old = self.model.selected[0]
        name, accepted = QtWidgets.QInputDialog.getText(self, "Rename Guide", "New name (<name>_##_<L|R|M>_GDE):", text=old)
        if accepted and name.strip() and name.strip() != old:
            renamed = self.model.rename_selected(name.strip())
            self._status(f"Renamed {old} to {renamed}")

    def _make_guides_from_skeleton(self) -> None:
        pins = self.model.make_guides_from_skeleton()
        self._status(f"Made guides from the skeleton: {len(pins)} top guide(s)")

    def _make_skeleton(self) -> None:
        remove = self.remove_unguided_action.isChecked()
        report = self.model.preview_skeleton(remove)
        if confirm_report(self, "Make Skeleton", describe_report(report), "Make Skeleton"):
            joints = self.model.make_skeleton(remove)
            self._status(f"Made the skeleton: {len(joints)} joint(s)")

    def _create_preset(self) -> None:
        name, accepted = QtWidgets.QInputDialog.getText(self, "Create Preset", "Preset name:")
        if accepted and name.strip():
            path = self.model.create_preset(name.strip())
            self._status(f"Saved the preset {path}")

    def _load_preset(self, preset: bmaya.core.asset.guidepresets.Preset) -> None:
        parent, accepted = QtWidgets.QInputDialog.getText(
            self, "Load Preset", "Hang it under a guide pin (such as arm_00_L_GDE.end), or leave empty:")
        if accepted:
            pins = self.model.load_preset(preset, parent.strip() or None)
            self._status(f"Loaded {preset.name}: {len(pins)} top guide(s)")

    def _rename_preset(self, preset: bmaya.core.asset.guidepresets.Preset) -> None:
        name, accepted = QtWidgets.QInputDialog.getText(self, "Rename Preset", "New name:", text=preset.name)
        if accepted and name.strip():
            self.model.rename_preset(preset, name.strip())

    def _delete_preset(self, preset: bmaya.core.asset.guidepresets.Preset) -> None:
        answer = QtWidgets.QMessageBox.question(self, "Delete Preset", f"Delete the user preset {preset.name!r}? This can't be undone.")
        if answer == QtWidgets.QMessageBox.StandardButton.Yes:
            self.model.delete_preset(preset)
