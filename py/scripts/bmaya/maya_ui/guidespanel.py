"""The Asset Editor's Guides tab (RigModules D93, design/skeleton-guides.md): the scene's guides as a tree, the actions on
the selected ones, Make Skeleton with a preview first, and guide presets.

Qt only, no Maya. Every button is one call on the GuidesModel, run through the editor's run(), which sends an error to
the log and the status line. A scroll area holds everything, so a window shorter than the tab never squeezes it, and a
splitter gives the guides list the spare height: drag its handle to make the list taller or shorter.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6 import QtCore, QtWidgets

import bmaya.core.asset.guidepresets
import bmaya.maya.guidesmodel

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


def build_report_dialog(parent: QtWidgets.QWidget, title: str, text: str, accept_text: str) -> QtWidgets.QDialog:
    """A confirm that shows a long report in a scrolling, resizable box, so its buttons are always reachable."""
    dialog = QtWidgets.QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setSizeGripEnabled(True)
    dialog.resize(560, 420)
    layout = QtWidgets.QVBoxLayout(dialog)
    report = QtWidgets.QPlainTextEdit(text)
    report.setReadOnly(True)
    layout.addWidget(report)
    buttons = QtWidgets.QDialogButtonBox()
    buttons.addButton(accept_text, QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
    buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return dialog


def confirm_report(parent: QtWidgets.QWidget, title: str, text: str, accept_text: str) -> bool:
    """Asks with the report in view. True to go ahead."""
    return build_report_dialog(parent, title, text, accept_text).exec() == QtWidgets.QDialog.DialogCode.Accepted


class GuidesPanel(QtWidgets.QScrollArea):
    """The tab. status is called with a line for the editor's status label."""

    def __init__(self, model: bmaya.maya.guidesmodel.GuidesModel, run: Callable[[Callable[[], object]], None],
                 status: Callable[[str], None], parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = model
        self._run = run
        self._status = status
        self.setWidgetResizable(True)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        # A scroll area paints its viewport in the lighter "base" colour, so the tab would not match the others: the theme
        # paints these three transparent by name, so the tab's own background shows through.
        self.setObjectName("transparentScroll")
        self.viewport().setObjectName("transparentScrollViewport")
        content = QtWidgets.QWidget()
        content.setObjectName("transparentScrollContents")
        layout = QtWidgets.QVBoxLayout(content)
        self.summary = QtWidgets.QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self._build_guides_box())
        lower = QtWidgets.QWidget()
        lower_layout = QtWidgets.QVBoxLayout(lower)
        lower_layout.setContentsMargins(0, 0, 0, 0)
        lower_layout.addWidget(self._build_make_box())
        lower_layout.addWidget(self._build_presets_box())
        self.splitter.addWidget(lower)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        layout.addWidget(self.splitter, 1)
        self.setWidget(content)
        model.changed.connect(self.reload)
        self.reload()

    # ---- building --------------------------------------------------------------------------

    def _button(self, text: str, tip: str, command: Callable[[], object]) -> QtWidgets.QPushButton:
        button = QtWidgets.QPushButton(text)
        button.setToolTip(tip)
        button.clicked.connect(lambda checked=False: self._run(command))
        return button

    def _build_guides_box(self) -> QtWidgets.QGroupBox:
        box = QtWidgets.QGroupBox("Guides")
        layout = QtWidgets.QVBoxLayout(box)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setColumnCount(len(TREE_COLUMNS))
        self.tree.setHeaderLabels(TREE_COLUMNS)
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setMinimumHeight(160)
        self.tree.itemSelectionChanged.connect(self._on_rows_picked)
        layout.addWidget(self.tree)
        row = QtWidgets.QHBoxLayout()
        self.duplicate_button = self._button("Duplicate", "Duplicate each selected guide, with its children",
                                             self.model.duplicate_selected)
        self.mirror_on_button = self._button("Mirror On", "Make the Right side of each selected Left guide follow it live",
                                             lambda: self.model.set_mirror(True))
        self.mirror_off_button = self._button("Mirror Off", "Keep the Right side of each selected guide as it is, as its own guides",
                                              lambda: self.model.set_mirror(False))
        self.fit_button = self._button("Fit Lengths", "Set a selected curve chain's segment lengths to what its curve gives",
                                       self.model.fit_lengths)
        for button in (self.duplicate_button, self.mirror_on_button, self.mirror_off_button, self.fit_button):
            row.addWidget(button)
        layout.addLayout(row)
        size_row = QtWidgets.QHBoxLayout()
        size_row.addWidget(QtWidgets.QLabel("Display size"))
        self.size_spin = QtWidgets.QDoubleSpinBox()
        self.size_spin.setRange(0.01, 1000.0)
        self.size_spin.setDecimals(2)
        self.size_spin.setSingleStep(0.5)
        self.size_spin.setToolTip("The size of every guide's pin spheres, axes and joint frames. Raise it for a rig built in "
                                  "centimetres.")
        self.size_spin.editingFinished.connect(self._on_size_edited)
        size_row.addWidget(self.size_spin)
        size_row.addStretch(1)
        layout.addLayout(size_row)
        return box

    def _build_make_box(self) -> QtWidgets.QGroupBox:
        box = QtWidgets.QGroupBox("Make")
        layout = QtWidgets.QVBoxLayout(box)
        self.remove_unguided_check = QtWidgets.QCheckBox("Remove joints no guide makes")
        self.remove_unguided_check.setChecked(False)
        self.remove_unguided_check.setToolTip("Off by default: a joint made by hand is left alone.")
        layout.addWidget(self.remove_unguided_check)
        row = QtWidgets.QHBoxLayout()
        self.make_skeleton_button = self._button("Make Skeleton...", "Shows what the guides would create, move and change, then "
                                                 "asks before making it", self._make_skeleton)
        self.make_markers_button = self._button("Make Markers", "Make the markers the marker guides describe, on the skeleton",
                                                self.model.make_markers)
        row.addWidget(self.make_skeleton_button)
        row.addWidget(self.make_markers_button)
        layout.addLayout(row)
        return box

    def _build_presets_box(self) -> QtWidgets.QGroupBox:
        box = QtWidgets.QGroupBox("Presets")
        layout = QtWidgets.QVBoxLayout(box)
        self.presets_list = QtWidgets.QListWidget()
        self.presets_list.setMinimumHeight(100)
        self.presets_list.itemSelectionChanged.connect(self._sync_preset_buttons)
        layout.addWidget(self.presets_list)
        row = QtWidgets.QHBoxLayout()
        self.create_preset_button = self._button("Create from Selection...", "Save the selected guides as a user preset in the "
                                                 "project's presets folder. It writes one file and nothing else.",
                                                 self._create_preset)
        self.load_preset_button = self._button("Load...", "Create the preset's guides, under a guide pin when you name one",
                                               self._load_preset)
        self.rename_preset_button = self._button("Rename...", "Rename a user preset", self._rename_preset)
        self.delete_preset_button = self._button("Delete", "Delete a user preset", self._delete_preset)
        for button in (self.create_preset_button, self.load_preset_button, self.rename_preset_button, self.delete_preset_button):
            row.addWidget(button)
        layout.addLayout(row)
        return box

    # ---- reading the model -----------------------------------------------------------------

    def reload(self) -> None:
        model = self.model
        self.summary.setText(model.summary)
        self.size_spin.blockSignals(True)
        self.size_spin.setValue(model.display_size)
        self.size_spin.blockSignals(False)
        self._fill_tree()
        self._fill_presets()
        has_guides = bool(model.guides)
        has_selection = bool(model.selected)
        for button in (self.duplicate_button, self.mirror_on_button, self.mirror_off_button, self.fit_button):
            button.setEnabled(has_selection)
        self.make_skeleton_button.setEnabled(has_guides)
        self.make_markers_button.setEnabled(has_guides)
        self.create_preset_button.setEnabled(has_selection and model.project_root() is not None)
        self._sync_preset_buttons()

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
        picked = self._picked_preset()
        self.presets_list.clear()
        for preset in self.model.presets:
            item = QtWidgets.QListWidgetItem(f"{preset.name}  ({SOURCE_LABELS[preset.source]})")
            item.setData(QtCore.Qt.ItemDataRole.UserRole, preset)
            self.presets_list.addItem(item)
            if picked is not None and picked.path == preset.path:
                item.setSelected(True)

    def _picked_preset(self) -> bmaya.core.asset.guidepresets.Preset | None:
        items = self.presets_list.selectedItems()
        return items[0].data(QtCore.Qt.ItemDataRole.UserRole) if items else None

    def _sync_preset_buttons(self) -> None:
        preset = self._picked_preset()
        is_user = preset is not None and preset.source == bmaya.core.asset.guidepresets.USER
        self.load_preset_button.setEnabled(preset is not None)
        self.rename_preset_button.setEnabled(is_user)
        self.delete_preset_button.setEnabled(is_user)
        self.rename_preset_button.setToolTip("Rename a user preset" if is_user else "A shipped preset is read-only")
        self.delete_preset_button.setToolTip("Delete a user preset" if is_user else "A shipped preset is read-only")

    # ---- commands --------------------------------------------------------------------------

    def _on_size_edited(self) -> None:
        size = self.size_spin.value()
        if abs(size - self.model.display_size) > 1e-9:
            self._run(lambda: self.model.set_display_size(size))

    def _on_rows_picked(self) -> None:
        names = sorted(item.text(0) for item in self.tree.selectedItems())
        self._run(lambda: self.model.select(names))

    def _make_skeleton(self) -> None:
        remove = self.remove_unguided_check.isChecked()
        report = self.model.preview_skeleton(remove)
        if confirm_report(self, "Make Skeleton", describe_report(report), "Make Skeleton"):
            joints = self.model.make_skeleton(remove)
            self._status(f"Made the skeleton: {len(joints)} joint(s)")

    def _create_preset(self) -> None:
        name, accepted = QtWidgets.QInputDialog.getText(self, "Create Preset", "Preset name:")
        if accepted and name.strip():
            path = self.model.create_preset(name.strip())
            self._status(f"Saved the preset {path}")

    def _load_preset(self) -> None:
        preset = self._picked_preset()
        if preset is None:
            return
        parent, accepted = QtWidgets.QInputDialog.getText(
            self, "Load Preset", "Hang it under a guide pin (such as arm_00_L_GDE.end), or leave empty:")
        if accepted:
            pins = self.model.load_preset(preset, parent.strip() or None)
            self._status(f"Loaded {preset.name}: {len(pins)} top guide(s)")

    def _rename_preset(self) -> None:
        preset = self._picked_preset()
        if preset is None:
            return
        name, accepted = QtWidgets.QInputDialog.getText(self, "Rename Preset", "New name:", text=preset.name)
        if accepted and name.strip():
            self.model.rename_preset(preset, name.strip())

    def _delete_preset(self) -> None:
        preset = self._picked_preset()
        if preset is None:
            return
        answer = QtWidgets.QMessageBox.question(self, "Delete Preset", f"Delete the user preset {preset.name!r}? This can't be undone.")
        if answer == QtWidgets.QMessageBox.StandardButton.Yes:
            self.model.delete_preset(preset)
