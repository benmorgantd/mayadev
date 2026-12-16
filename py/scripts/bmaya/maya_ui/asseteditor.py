"""The Asset Editor window: the asset you work on, and tabs for its files, markup and shapes (RigModules
design/asset-editor.md, D61).

A docked window like the active rig panel and the library browser. A header holds the asset picker, the skeleton, rig
and look, and a New menu. Below it a tab per job. Every button is one call on the AssetEditorSession, which holds the
state and does the work; a failure goes to the log, where every tool's errors go, and to the status line. Closing the
window closes the session, which removes its callbacks and clears the asset. Qt only, no Maya (host.py docks it).
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6 import QtCore, QtGui, QtWidgets

import bmaya.core.log
import bmaya.core.usage
import bmaya.maya.asseteditor
import bmaya.maya.markupmodel
import bmaya.maya.shapemodel
import bmaya.maya_ui.filetiles
import bmaya.maya_ui.guidespanel
import bmaya.maya_ui.posesolvers
import bmaya.maya_ui.publishedload
import bmaya.maya_ui.rigtemplateeditor
from bmaya.core.fieldset import FieldState
from bmaya.maya_ui import host, theme
from bmaya.maya_ui.assetwidgets import ICON_SIZE, AssetPicker, FileStatusTable, MixedFieldForm, OwnerCombo
from bmaya.maya_ui.widgets import FlowBox, IssueIndicators, ListModel, menu_action, scroll_page

OBJECT_NAME = "bmayaAssetEditor"
SETTINGS_ORGANIZATION = "bmaya"
SETTINGS_APPLICATION = "AssetEditor"
FILES_LAYOUT_SETTING = "filesLayout"
FILES_TAB = "Files"
MARKUP_TAB = "Markup"
SHAPES_TAB = "Shapes"
NAMING_TAB = "Naming"
GUIDES_TAB = "Guides"
CONTROL_COLUMNS = ("Control", "Module", "Side", "Usage", "Mirror")
LOOK_COLUMNS = ("Mesh", "Result", "Why")


class AssetEditor(QtWidgets.QWidget):
    """The window. Reads the session's asset_ids, context, files and header text whenever its changed event emits."""

    def __init__(self, session: bmaya.maya.asseteditor.AssetEditorSession,
                 parent: QtWidgets.QWidget | None = None, settings: QtCore.QSettings | None = None) -> None:
        """`settings` keeps the Files tab's table or tiles choice. A window with none (a test) does not keep it."""
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Asset Editor")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.session = session
        # A docked window is destroyed with its workspace control, often without a closeEvent. Its session then
        # removes its callbacks, or the next scene change would call a deleted widget.
        self.destroyed.connect(session.close)
        self.new_actions: dict[str, QtGui.QAction] = {}
        self.errors: list[str] = []   # the lines of the last failed command, for the error indicator
        # The Poses row's menu opens the editor that authors them: the model has no Qt, so the window says how.
        session.files.pose_solvers_opener = bmaya.maya_ui.posesolvers.show_window
        session.files.template_opener = bmaya.maya_ui.rigtemplateeditor.show_path   # Load on the Template row

        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(self._build_header())
        self.mismatch_bar = QtWidgets.QFrame()
        mismatch_layout = QtWidgets.QHBoxLayout(self.mismatch_bar)
        mismatch_layout.setContentsMargins(4, 2, 4, 2)
        self.mismatch_label = QtWidgets.QLabel()
        self.mismatch_label.setWordWrap(True)
        self.switch_button = QtWidgets.QPushButton("Switch")
        self.switch_button.setToolTip("Work on the active rig's asset")
        self.switch_button.clicked.connect(lambda: self.run(self.session.use_active_rig, "asset_editor.use_active_rig"))
        mismatch_layout.addWidget(self.mismatch_label, 1)
        mismatch_layout.addWidget(self.switch_button)
        layout.addWidget(self.mismatch_bar)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self._build_files_tab(), FILES_TAB)
        # Each page scrolls, so a dock shorter or narrower than a page keeps every field at its size hint.
        self.markup_tab = scroll_page(self._build_markup_tab())
        self.tabs.addTab(self.markup_tab, MARKUP_TAB)
        self.shapes_tab = scroll_page(self._build_shapes_tab())
        self.tabs.addTab(self.shapes_tab, SHAPES_TAB)
        self.naming_tab = scroll_page(self._build_naming_tab())
        self.tabs.addTab(self.naming_tab, NAMING_TAB)
        self.guides_tab = bmaya.maya_ui.guidespanel.GuidesPanel(self.session.guides, self.run, self.status_label_text)
        self.tabs.addTab(self.guides_tab, GUIDES_TAB)
        self.tabs.currentChanged.connect(lambda index: self._sync_active())
        layout.addWidget(self.tabs, 1)
        self.status_label = QtWidgets.QLabel()
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.session.changed.connect(self.reload)
        self.session.markup.changed.connect(self.reload_markup)
        self.session.shapes.changed.connect(self.reload_shapes)
        self.session.naming.changed.connect(self.reload_naming)
        self.reload()
        self.reload_markup()
        self.reload_shapes()
        self.reload_naming()
        if settings is not None:
            self.set_files_layout(str(settings.value(FILES_LAYOUT_SETTING, "table")))
        host.delete_at_maya_exit(self, self.session.close)   # before Maya tears its Qt windows down (see host.delete_at_maya_exit)

    # ---- building --------------------------------------------------------------------------

    def _build_header(self) -> QtWidgets.QLayout:
        header = QtWidgets.QVBoxLayout()
        self.picker = AssetPicker()
        self.picker.asset_picked.connect(
            lambda asset_id: self.run(lambda: self.session.set_asset(asset_id), "asset_editor.pick_asset"))
        header.addWidget(self.picker)
        top = FlowBox()
        self.use_rig_button = QtWidgets.QPushButton("Use Active Rig")
        self.use_rig_button.setToolTip("Work on the asset of the active rig")
        self.use_rig_button.clicked.connect(lambda: self.run(self.session.use_active_rig, "asset_editor.use_active_rig"))
        top.addWidget(self.use_rig_button)
        self.new_button = QtWidgets.QToolButton()
        self.new_button.setText("New")
        self.new_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.new_menu = QtWidgets.QMenu(self.new_button)
        for key, text, command in (("project", "Project...", self.session.create_project),
                                   ("asset", "Asset...", self.session.create_asset),
                                   ("rig", "Rig...", self.session.create_rig),
                                   ("look", "Look...", self.session.create_look)):
            action = menu_action(self.new_menu, text)
            action.triggered.connect(
                lambda checked=False, command=command, key=key: self.run(command, f"asset_editor.new.{key}"))
            self.new_actions[key] = action
        self.new_button.setMenu(self.new_menu)
        top.addWidget(self.new_button)
        self.refresh_button = QtWidgets.QPushButton("Refresh")
        self.refresh_button.setToolTip("Read the asset list, the files and the scene again")
        self.refresh_button.clicked.connect(lambda: self.run(self.session.refresh, "asset_editor.refresh"))
        top.addWidget(self.refresh_button)
        self.issues = IssueIndicators()   # the warnings and the last command's errors, counted; a click lists them
        top.addWidget(self.issues)
        header.addWidget(top)

        # A label and its combo travel together, so a narrow window wraps them instead of squeezing the combos.
        owners = FlowBox()
        self.skeleton_combo, self.rig_combo, self.look_combo = OwnerCombo(), OwnerCombo(), OwnerCombo()
        for label, combo, set_owner in (("Skeleton", self.skeleton_combo, self.session.context.set_skeleton),
                                        ("Rig", self.rig_combo, self.session.context.set_rig),
                                        ("Look", self.look_combo, self.session.context.set_look)):
            pair = QtWidgets.QWidget()
            pair_layout = QtWidgets.QHBoxLayout(pair)
            pair_layout.setContentsMargins(0, 0, 0, 0)
            pair_layout.addWidget(QtWidgets.QLabel(label))
            pair_layout.addWidget(combo)
            owners.addWidget(pair)
            combo.owner_picked.connect(lambda name, set_owner=set_owner, label=label: self.run(
                lambda: set_owner(name), f"asset_editor.pick_owner.{label.lower()}"))
        header.addWidget(owners)
        return header

    def _build_files_tab(self) -> QtWidgets.QWidget:
        # The file table on top and everything else below, in a scroll area, with a handle between them: a long warning
        # or a small window can't squeeze the table to nothing, and the table and the rest both scroll.
        tab = QtWidgets.QWidget()
        tab_layout = QtWidgets.QVBoxLayout(tab)
        self.files_splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        self.files_splitter.setChildrenCollapsible(False)
        tab_layout.addWidget(self.files_splitter)
        self.files_table = FileStatusTable()
        self.files_table.save_requested.connect(
            lambda key: self.run(lambda: self._save(key), f"asset_editor.save.{key}"))
        self.files_table.load_requested.connect(
            lambda key: self.run(lambda: self.session.files.load(key), f"asset_editor.load.{key}"))
        self.files_table.import_requested.connect(
            lambda key: self.run(lambda: self._import(key), f"asset_editor.import.{key}"))
        self.files_table.open_requested.connect(
            lambda key: self.run(lambda: self.session.files.open_folder(key), f"asset_editor.open_folder.{key}"))
        self.files_table.reveal_requested.connect(
            lambda key: self.run(lambda: self.session.files.reveal(key), f"asset_editor.reveal.{key}"))
        self.files_table.restore_requested.connect(
            lambda key: self.run(lambda: self._restore(key), f"asset_editor.restore.{key}"))
        self.files_table.load_by_name_requested.connect(
            lambda key: self.run(lambda: self.session.files.load_by_name(key), f"asset_editor.load_by_name.{key}"))
        self.files_table.tool_requested.connect(
            lambda key, name: self.run(lambda: self.session.files.run_tool(key, name), f"asset_editor.file_tool.{key}"))
        # The files are shown as the table or as tiles (filetiles.py): a stack, with the switch above it.
        self.tiles_view = bmaya.maya_ui.filetiles.FileTilesView()
        self.tiles_view.tile_menu_requested.connect(self._tile_menu)
        self.tiles_view.tile_activated.connect(self._tile_activated)
        self.files_stack = QtWidgets.QStackedWidget()
        self.files_stack.addWidget(self.files_table)
        self.files_stack.addWidget(self.tiles_view)
        files_page = QtWidgets.QWidget()
        files_layout = QtWidgets.QVBoxLayout(files_page)
        files_layout.setContentsMargins(0, 0, 0, 0)
        switch = QtWidgets.QHBoxLayout()
        switch.addStretch(1)
        self.files_layout_buttons: dict[str, QtWidgets.QPushButton] = {}
        group = QtWidgets.QButtonGroup(files_page)
        group.setExclusive(True)
        for index, (key, text, tip) in enumerate((("table", "Table", "The files as a table, a row for the owner you work on"),
                                                  ("tiles", "Tiles", "The files as tiles, one for every owner of each file type"))):
            button = QtWidgets.QPushButton(text)
            button.setCheckable(True)
            button.setToolTip(tip)
            button.setChecked(index == 0)
            button.clicked.connect(lambda checked=False, key=key: self.set_files_layout(key))
            group.addButton(button)
            switch.addWidget(button)
            self.files_layout_buttons[key] = button
        files_layout.addLayout(switch)
        files_layout.addWidget(self.files_stack, 1)
        self.files_splitter.addWidget(files_page)
        lower = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(lower)
        layout.setContentsMargins(0, 0, 0, 0)
        scroll = scroll_page(lower)   # paints transparent (theme.py), so the area keeps the window's colour like the other tabs
        self.files_splitter.addWidget(scroll)
        self.files_splitter.setStretchFactor(0, 2)
        self.files_splitter.setStretchFactor(1, 1)
        self._files_splitter_placed = False
        self.files_message = QtWidgets.QLabel()
        self.files_message.setWordWrap(True)
        layout.addWidget(self.files_message)
        layout.addWidget(self._build_look_status())
        row = QtWidgets.QHBoxLayout()
        self.build_button = QtWidgets.QPushButton("Build Rig")
        self.build_button.setToolTip("Build the chosen rig in the scene, wearing the chosen look")
        self.build_button.clicked.connect(lambda: self.run(self.session.files.build_rig, "asset_editor.build_rig"))
        row.addWidget(self.build_button)
        row.addStretch(1)
        self.publish_rig_button = QtWidgets.QPushButton("Publish Rig")
        self.publish_rig_button.setToolTip("Publish the chosen rig. A skeleton that breaks the last publish asks first.")
        self.publish_rig_button.clicked.connect(lambda: self.run(self._publish_rig, "asset_editor.publish_rig"))
        self.publish_look_button = QtWidgets.QPushButton("Publish Look")
        self.publish_look_button.setToolTip("Publish the chosen look from the rig in the scene. A mesh that was folded, "
                                            "bound rigid or is stale blocks it.")
        self.publish_look_button.clicked.connect(lambda: self.run(self._publish_look, "asset_editor.publish_look"))
        row.addWidget(self.publish_rig_button)
        row.addWidget(self.publish_look_button)
        layout.addLayout(row)
        published = QtWidgets.QGroupBox("Load a published rig")
        published_layout = QtWidgets.QVBoxLayout(published)
        self.published_loader = bmaya.maya_ui.publishedload.PublishedLoader(self.session.published)
        self.published_loader.loaded.connect(lambda rig_root: self.status_label.setText(f"Built {rig_root}"))
        published_layout.addWidget(self.published_loader)
        layout.addWidget(published)
        layout.addStretch(1)
        return tab

    def _build_look_status(self) -> QtWidgets.QGroupBox:
        """What the last look did with each mesh (RigModules D70): loaded as saved, folded into a parent joint, or bound
        rigid. A rigid mesh exports skinned to the root, so the table is how that shows."""
        box = QtWidgets.QGroupBox("Look status")
        layout = QtWidgets.QVBoxLayout(box)
        self.look_summary = QtWidgets.QLabel()
        self.look_summary.setWordWrap(True)
        layout.addWidget(self.look_summary)
        self.look_table = QtWidgets.QTableView()
        self.look_model = ListModel(
            {}, columns=[(LOOK_COLUMNS[0], lambda mesh: mesh.mesh_name), (LOOK_COLUMNS[1], lambda mesh: mesh.result),
                         (LOOK_COLUMNS[2], lambda mesh: mesh.text)], parent=self.look_table)
        self.look_table.setModel(self.look_model)
        self.look_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.look_table.verticalHeader().setVisible(False)
        self.look_table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.look_table.setMaximumHeight(140)
        layout.addWidget(self.look_table)
        self.resave_button = QtWidgets.QPushButton("Save Weights As They Are")
        self.resave_button.setToolTip("Write the skin weights of the meshes in the rig as they are now: the files get the rig's "
                                      "skeleton hash and structure, and the meshes read as loaded")
        self.resave_button.clicked.connect(lambda: self.run(lambda: self._save("weights"), "asset_editor.save.weights"))
        layout.addWidget(self.resave_button)
        box.setVisible(False)
        self.look_box = box
        return box

    def _build_markup_tab(self) -> QtWidgets.QWidget:
        """The selected joints' markup, edited across all of them, and the selected controls' markup, shown."""
        markup = bmaya.maya.markupmodel
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)
        self.markup_summary = QtWidgets.QLabel()
        layout.addWidget(self.markup_summary)

        self.markup_form = MixedFieldForm(markup.JOINT_FIELDS)
        self.markup_form.field_edited.connect(
            lambda name, value: self.run(lambda: self.session.markup.set_field(name, value),
                                         f"asset_editor.markup_set.{name}"))
        layout.addWidget(self.markup_form)

        v_expander = QtWidgets.QSpacerItem(0, 1, QtWidgets.QSizePolicy.Minimum, QtWidgets.QSizePolicy.Expanding)
        layout.addItem(v_expander)

        row = FlowBox()
        self.remove_markup_button = QtWidgets.QPushButton("Remove Markup")
        self.remove_markup_button.setToolTip("Remove the markup of the selected joints")
        self.remove_markup_button.clicked.connect(lambda: self.run(self.session.markup.remove, "asset_editor.remove_markup"))
        self.mirror_joints_button = QtWidgets.QPushButton("Mirror Joints")
        self.mirror_joints_button.setToolTip("Mirror the selected _L_JNT joints onto _R_JNT joints")
        self.mirror_joints_button.clicked.connect(
            lambda: self.run(self.session.markup.mirror_joints, "asset_editor.mirror_joints"))
        self.twist_button = QtWidgets.QPushButton("Add Twist Joints...")
        self.twist_button.setToolTip("Select the start joint, then the end joint")
        self.twist_button.clicked.connect(
            lambda: self.run(self.session.markup.add_twist_joints, "asset_editor.add_twist_joints"))
        for button in (self.remove_markup_button, self.mirror_joints_button, self.twist_button):
            row.addWidget(button)
        layout.addWidget(row)

        self.add_box = QtWidgets.QGroupBox("Joints without markup")
        add_layout = QtWidgets.QVBoxLayout(self.add_box)
        self.add_form = MixedFieldForm(markup.JOINT_FIELDS)
        self.add_form.set_states({"usage": FieldState("", False, 1), "side": FieldState("Center", False, 1),
                                  "export": FieldState(True, False, 1), "skin": FieldState(True, False, 1)})
        add_layout.addWidget(self.add_form)
        self.number_check = QtWidgets.QCheckBox("Number them")
        self.number_check.setChecked(True)
        self.number_check.setToolTip("Name the usages usage_00, usage_01 and so on, in selection order. "
                                     "Two joints may not share a side and usage.")
        add_layout.addWidget(self.number_check)
        self.add_markup_button = QtWidgets.QPushButton("Add Markup")
        self.add_markup_button.clicked.connect(lambda: self.run(self._add_markup, "asset_editor.add_markup"))
        add_layout.addWidget(self.add_markup_button)
        layout.addWidget(self.add_box)

        self.controls_table = QtWidgets.QTableView()
        self.controls_model = ListModel(
            {}, columns=[(CONTROL_COLUMNS[0], lambda control: control.node.rsplit("|", 1)[-1]),
                         (CONTROL_COLUMNS[1], lambda control: control.module.rsplit("|", 1)[-1]),
                         (CONTROL_COLUMNS[2], lambda control: control.side),
                         (CONTROL_COLUMNS[3], lambda control: control.usage),
                         (CONTROL_COLUMNS[4], lambda control: (control.mirror or "").rsplit("|", 1)[-1])],
            parent=self.controls_table)
        self.controls_table.setModel(self.controls_model)
        self.controls_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.controls_table.verticalHeader().setVisible(False)
        self.controls_table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.controls_table.setMinimumHeight(140)   # the page scrolls, so the table keeps a few rows
        layout.addWidget(self.controls_table, 1)
        return tab

    def _build_shapes_tab(self) -> QtWidgets.QWidget:
        """The selected controls' shapes, edited across all of them."""
        shapes = bmaya.maya.shapemodel
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)
        self.shapes_summary = QtWidgets.QLabel()
        layout.addWidget(self.shapes_summary)

        mode_row = QtWidgets.QHBoxLayout()
        mode_row.addWidget(QtWidgets.QLabel("Edit"))
        self.shape_mode_combo = QtWidgets.QComboBox()
        self.shape_mode_combo.addItem("Set", shapes.SET)
        self.shape_mode_combo.addItem("Adjust", shapes.ADJUST)
        self.shape_mode_combo.setToolTip("Set: every selected control gets the value. Adjust: each control's own value "
                                         "changes by it. Translate, rotate and alpha add it, and scale multiplies by it.")
        mode_row.addWidget(self.shape_mode_combo, 1)
        layout.addLayout(mode_row)

        self.appearance_form = MixedFieldForm(shapes.APPEARANCE_FIELDS)
        self.transform_form = MixedFieldForm(shapes.TRANSFORM_FIELDS)
        for form in (self.appearance_form, self.transform_form):
            form.field_edited.connect(self._edit_shape)
            layout.addWidget(form)

        row = FlowBox()
        self.mirror_buttons: dict[str, QtWidgets.QPushButton] = {}
        for key, text, left_to_right in (("left_to_right", "Mirror L>R", True), ("right_to_left", "Mirror R>L", False)):
            button = QtWidgets.QPushButton(text)
            button.setIcon(theme.icon("mirror"))
            button.setToolTip("Copy the shapes of one side of the rig onto the other, in world space")
            button.clicked.connect(lambda checked=False, left_to_right=left_to_right, key=key: self.run(
                lambda: self.session.shapes.mirror(left_to_right, self.session.files.rig_root),
                f"asset_editor.mirror_shapes.{key}"))
            row.addWidget(button)
            self.mirror_buttons[key] = button
        self.save_shapes_button = QtWidgets.QPushButton()
        self.save_shapes_button.setIcon(theme.sized_icon("save", ICON_SIZE))
        self.save_shapes_button.setIconSize(QtCore.QSize(ICON_SIZE, ICON_SIZE))
        self.save_shapes_button.setAccessibleName("Save Shapes")
        self.save_shapes_button.setToolTip("Save the rig's control shapes to the asset")
        self.save_shapes_button.clicked.connect(lambda: self.run(lambda: self._save("shapes"), "asset_editor.save.shapes"))
        self.load_shapes_button = QtWidgets.QPushButton()
        self.load_shapes_button.setIcon(theme.sized_icon("load", ICON_SIZE))
        self.load_shapes_button.setIconSize(QtCore.QSize(ICON_SIZE, ICON_SIZE))
        self.load_shapes_button.setAccessibleName("Load Shapes")
        self.load_shapes_button.setToolTip("Load the rig's control shapes from the asset")
        self.load_shapes_button.clicked.connect(
            lambda: self.run(lambda: self.session.files.load("shapes"), "asset_editor.load.shapes"))
        self.select_module_button = QtWidgets.QPushButton("Select Module Controls")
        self.select_module_button.setIcon(theme.icon("module"))
        self.select_module_button.setToolTip("Select every control of the modules of the selected controls")
        self.select_module_button.clicked.connect(
            lambda: self.run(self.session.shapes.select_module_controls, "asset_editor.select_module_controls"))
        row.addWidget(self.select_module_button)
        row.addWidget(self.save_shapes_button)
        row.addWidget(self.load_shapes_button)
        layout.addWidget(row)
        layout.addStretch(1)
        return tab

    def _build_naming_tab(self) -> QtWidgets.QWidget:
        """Renames the selection into the naming convention: a name root, a side and the number to start from."""
        naming = bmaya.maya.namingmodel
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)
        self.naming_summary = QtWidgets.QLabel()
        layout.addWidget(self.naming_summary)

        form = QtWidgets.QFormLayout()
        form.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)
        self.naming_base_edit = QtWidgets.QLineEdit()
        self.naming_base_edit.setPlaceholderText("upperArm")
        self.naming_base_edit.setToolTip("The name root: a lowercase letter, then letters and digits (upperArm, spine1).")
        self.naming_side_combo = QtWidgets.QComboBox()
        for side in naming.SIDES:
            self.naming_side_combo.addItem(side, side)
        self.naming_start_spin = QtWidgets.QSpinBox()
        self.naming_start_spin.setRange(0, 999)
        self.naming_start_spin.setValue(0)
        self.naming_start_spin.setToolTip("The number of the first node. Each node after it gets one more, in selection order.")
        form.addRow("Name", self.naming_base_edit)
        form.addRow("Side", self.naming_side_combo)
        form.addRow("Start at", self.naming_start_spin)
        layout.addLayout(form)

        row = FlowBox()
        self.rename_button = QtWidgets.QPushButton("Rename")
        self.rename_button.setToolTip("Rename the selected joints, controls, modules, constraints and meshes, in selection order")
        self.rename_button.clicked.connect(lambda: self.run(self._rename, "asset_editor.rename_nodes"))
        self.naming_mirror_button = QtWidgets.QPushButton("Mirror Names")
        self.naming_mirror_button.setIcon(theme.icon("mirror"))
        self.naming_mirror_button.setToolTip("Swap Left and Right in each selected name, keeping its root and number")
        self.naming_mirror_button.clicked.connect(lambda: self.run(self.session.naming.mirror, "asset_editor.mirror_names"))
        row.addWidget(self.rename_button)
        row.addWidget(self.naming_mirror_button)
        layout.addWidget(row)
        layout.addStretch(1)
        return tab

    # ---- the Files tab's layout ------------------------------------------------------------

    def set_files_layout(self, key: str) -> None:
        """Shows the files as the "table" or as "tiles". Only the Files tab changes: the other tabs stay as they are. The choice
        is kept in the settings when the window has them."""
        key = key if key in self.files_layout_buttons else "table"
        self.files_layout_buttons[key].setChecked(True)
        self.files_stack.setCurrentIndex(1 if key == "tiles" else 0)
        if self.settings is not None:
            self.settings.setValue(FILES_LAYOUT_SETTING, key)
        self.reload_tiles()

    def reload_tiles(self) -> None:
        """Fills the tiles from the files model, when they are showing."""
        if self.files_stack.currentIndex() == 1:
            self.tiles_view.set_sections(self.session.files.tile_sections())

    def _owner_setters(self) -> dict[str, Callable[[str | None], None]]:
        context = self.session.context
        return {"skeleton": context.set_skeleton, "rig": context.set_rig, "look": context.set_look}

    def _make_current(self, tile) -> None:
        self._owner_setters()[tile.owner_kind](tile.owner)

    def _tile_menu(self, tile, position: QtCore.QPoint) -> None:
        menu = self.tile_menu_for(tile)
        if menu is not None:
            menu.exec(position)

    def tile_menu_for(self, tile) -> QtWidgets.QMenu | None:
        """A tile's right-click menu. The owner you work on has its row's menu (the table's). Any other owner's tile can be made
        the one you work on, or shown in Explorer: its buttons need the scene to be about it."""
        if tile.current:
            menu = self.files_table.row_menu(tile.key)
        else:
            menu = QtWidgets.QMenu(self.tiles_view)
            make = menu_action(menu, f"Make {tile.owner_kind.capitalize()} Current")
            make.setEnabled(tile.owner is not None)
            make.setToolTip(f"Work on {tile.owner}: the files, build and publish buttons then use it")
            make.triggered.connect(lambda checked=False: self.run(lambda: self._make_current(tile), f"asset_editor.tile_make_current.{tile.key}"))
            menu.addSeparator()
            reveal = menu_action(menu, "Open in Explorer")
            reveal.setEnabled(bool(tile.path))
            reveal.triggered.connect(lambda checked=False: self.run(lambda: self.session.files.reveal_path(tile.path), f"asset_editor.reveal.{tile.key}"))
        return menu

    def _tile_activated(self, tile) -> None:
        """A double click: Load for the owner you work on when its file type has Load, else make the owner current."""
        row = tile.row
        if tile.current and row is not None and row.loads:
            self.run(lambda: self.session.files.load(tile.key), f"asset_editor.load.{tile.key}")
        elif not tile.current and tile.owner is not None:
            self.run(lambda: self._make_current(tile), f"asset_editor.tile_make_current.{tile.key}")

    def _rename(self) -> None:
        names = self.session.naming.rename(self.naming_base_edit.text(), self.naming_side_combo.currentData(),
                                           self.naming_start_spin.value())
        self.status_label.setText(f"Renamed {len(names)} node(s)")

    def _edit_shape(self, name: str, value: object) -> None:
        mode = self.shape_mode_combo.currentData()
        self.run(lambda: self.session.shapes.set_field(name, value, mode), f"asset_editor.shape_set.{name}")

    def _add_markup(self) -> None:
        values = self.add_form.values()
        self.session.markup.add_markup(values["usage"] or "", values["side"] or "Center", bool(values["export"]),
                                       bool(values["skin"]), numbered=self.number_check.isChecked())

    # ---- reading the session ---------------------------------------------------------------

    def status_label_text(self, text: str) -> None:
        """Says a line on the status label, for a tab that is built apart from this window."""
        self.status_label.setText(text)

    def run(self, command: Callable[[], object], action: str = "") -> None:
        """Runs a session command, recorded as the usage action (bmaya.core.usage; none for a run that is not a
        person's). An error goes to the log and the status line, and never reaches Qt."""
        self.status_label.setText("")
        self.errors = []
        try:
            bmaya.core.usage.call(action, command)
        except (RuntimeError, ValueError, OSError) as error:   # AssetError, PromptError and AssetIdError are among them
            bmaya.core.log.error(str(error))
            self.errors = [line for line in str(error).splitlines() if line.strip()] or [str(error)]
            # The status line says the first line only, so a build that fails with twenty problems cannot take the window.
            more = f" (+{len(self.errors) - 1} more: the red indicator lists them)" if len(self.errors) > 1 else ""
            self.status_label.setText(self.errors[0] + more)
        self.show_issues()

    def show_issues(self) -> None:
        """Counts the warnings (what the saved skeleton breaks of the last publish, and the markup's) and the errors of the last
        command on the indicators. The lines are in the popup of each."""
        warnings = [f"The saved skeleton breaks the last publish of {rig}: " + "; ".join(changes) + ". Publishing the rig asks you to accept it."
                    for rig, changes in self.session.files.breaking.items()]
        warnings += self.session.markup.warnings
        self.issues.set_issues(warnings, self.errors)

    def _save(self, key: str) -> None:
        path = self.session.files.save(key)
        if path:
            self.status_label.setText(f"Saved {path}")

    def _publish_rig(self) -> None:
        folder = self.session.files.publish_rig()
        if folder:
            self.session.published.refresh()   # the new publish is the newest in the loader
            self.status_label.setText(f"Published {folder}")

    def _publish_look(self) -> None:
        folder = self.session.files.publish_look()
        self.session.published.refresh()
        self.status_label.setText(f"Published {folder}")

    def _import(self, key: str) -> None:
        path = self.session.files.import_textures(key)
        if path:
            self.status_label.setText(f"Imported textures into {path}")

    def _restore(self, key: str) -> None:
        path = self.session.files.restore(key)
        if path:
            self.status_label.setText(f"Restored {path}")

    def reload(self) -> None:
        """Shows the session's asset, owners, mismatch strip and files."""
        session, context = self.session, self.session.context
        self.picker.set_ids(session.asset_ids, context.asset_id)
        self.skeleton_combo.set_names(context.skeletons(), context.skeleton, "none saved")
        self.rig_combo.set_names(context.rigs(), context.rig, "none")
        self.look_combo.set_names(context.looks(), context.look, "none")
        mismatch = session.rig_mismatch()
        self.mismatch_bar.setVisible(bool(mismatch))
        self.mismatch_label.setText(mismatch)
        self.use_rig_button.setEnabled(session.active_rig() is not None)
        files = session.files
        self.files_table.set_rows(files.rows)
        self.reload_tiles()
        self.files_message.setText(files.message)
        self.files_message.setVisible(bool(files.message))
        self.build_button.setEnabled(bool(files.rows) and context.rig is not None)
        self.show_issues()
        self.publish_rig_button.setEnabled(bool(files.rows) and context.rig is not None)
        self.publish_look_button.setEnabled(bool(files.rows) and context.look is not None)
        session.published.set_target(context.asset_id, context.rig, context.look)
        self.reload_look_status()
        self.reload_shapes()   # Save Shapes and Load Shapes follow the files
        if session.guides.active:
            session.guides.refresh()   # the asset's project decides where user presets are

    def reload_look_status(self) -> None:
        """Shows what the rig's last look did with each mesh. Hidden until a look was applied in this session."""
        files = self.session.files
        status = files.look_status
        self.look_box.setVisible(status is not None and bool(status.meshes))
        if status is None:
            self.look_model.set_items([])
            return
        self.look_summary.setText(status.summary + (". The look's skeleton file is not the rig's." if status.skeleton_stale else ""))
        self.look_model.set_items(status.meshes)
        save_blocked = next((row.save_blocked for row in files.rows if row.key == "weights"), "The weights row is missing.")
        self.resave_button.setEnabled(status.needs_save and not save_blocked)
        self.resave_button.setToolTip(save_blocked or "Write the skin weights of the meshes in the rig as they are now: "
                                      "the files get the rig's skeleton hash and structure, and the meshes read as loaded")

    def reload_markup(self) -> None:
        """Shows the markup model: the selected joints' fields, the add box, the warnings and the controls."""
        markup = self.session.markup
        self.markup_summary.setText(markup.summary)
        self.markup_form.set_options("usage", markup.usages)
        self.add_form.set_options("usage", markup.usages)
        self.markup_form.set_states(markup.fields)
        self.markup_form.setEnabled(bool(markup.marked))
        self.remove_markup_button.setEnabled(bool(markup.marked))
        self.mirror_joints_button.setEnabled(bool(markup.joints))
        self.add_box.setVisible(bool(markup.unmarked))
        self.add_markup_button.setText(f"Add Markup to {len(markup.unmarked)} Joint(s)")
        can_number = len(markup.unmarked) > 1
        if can_number != self.number_check.isEnabled():
            # Off for one joint, and ticked again when several are selected: numbering is the usual wish. A choice
            # made while several stay selected is kept.
            self.number_check.setChecked(can_number)
        self.number_check.setEnabled(can_number)
        self.show_issues()
        self.controls_model.set_items(markup.controls)
        self.controls_table.setVisible(bool(markup.controls))

    def reload_shapes(self) -> None:
        """Shows the shape model: the selected controls' fields."""
        shapes = self.session.shapes
        self.shapes_summary.setText(shapes.summary)
        self.appearance_form.set_options("shapeType", shapes.enum_names)
        self.appearance_form.set_states(shapes.fields)
        self.transform_form.set_states(shapes.fields)
        has_controls = bool(shapes.controls)
        self.appearance_form.setEnabled(has_controls)
        self.transform_form.setEnabled(has_controls)
        self.select_module_button.setEnabled(has_controls)
        row = next((row for row in self.session.files.rows if row.key == "shapes"), None)
        for button, blocked, default in ((self.save_shapes_button, row.save_blocked if row else "No asset.",
                                          "Save the rig's control shapes to the asset"),
                                         (self.load_shapes_button, row.load_blocked if row else "No asset.",
                                          "Load the rig's control shapes from the asset")):
            button.setEnabled(not blocked)
            button.setToolTip(blocked or default)

    def reload_naming(self) -> None:
        """Shows the naming model: the summary, and the root, side and start number it filled from the selection."""
        naming = self.session.naming
        self.naming_summary.setText(naming.summary)
        self.naming_base_edit.setText(naming.base)
        self.naming_side_combo.setCurrentIndex(max(0, self.naming_side_combo.findData(naming.side)))
        self.naming_start_spin.setValue(naming.start_index)
        has_nodes = bool(naming.nodes)
        self.rename_button.setEnabled(has_nodes)
        self.naming_mirror_button.setEnabled(has_nodes)

    def _sync_active(self) -> None:
        """The markup, shape and naming models read the scene only while their tab is showing."""
        showing = self.isVisible()
        self.session.markup.set_active(showing and self.tabs.currentWidget() is self.markup_tab)
        self.session.shapes.set_active(showing and self.tabs.currentWidget() is self.shapes_tab)
        self.session.naming.set_active(showing and self.tabs.currentWidget() is self.naming_tab)
        self.session.guides.set_active(showing and self.tabs.currentWidget() is self.guides_tab)

    # ---- window events ---------------------------------------------------------------------

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        """The session reads the selection only while the window is showing, and the files are read again on show,
        since the scene may have changed while it was hidden."""
        super().showEvent(event)
        self.session.watch_selection(True)
        self.session.files.refresh()
        self._sync_active()
        if not self._files_splitter_placed:
            QtCore.QTimer.singleShot(0, self.place_files_splitter)   # after the first layout, when the splitter has its height

    def place_files_splitter(self) -> None:
        """Puts the handle between the file table and the Build Rig area so the lower area gets the bottom third. Done once, on
        the first show: after that the handle stays where the user drags it, and a resize keeps the 2 : 1 split."""
        height = sum(self.files_splitter.sizes())
        if height <= 0:
            return
        self._files_splitter_placed = True
        self.files_splitter.setSizes([height - height // 3, height // 3])

    def hideEvent(self, event: QtGui.QHideEvent) -> None:
        super().hideEvent(event)
        self.session.watch_selection(False)
        self.session.markup.set_active(False)
        self.session.shapes.set_active(False)
        self.session.naming.set_active(False)
        self.session.guides.set_active(False)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        """Closing the window ends the session: its callbacks go and the asset is cleared."""
        self.session.close()
        super().closeEvent(event)


def show_window() -> QtWidgets.QWidget:
    """Opens the Asset Editor, docked beside the Attribute Editor in a GUI Maya."""
    settings = QtCore.QSettings(SETTINGS_ORGANIZATION, SETTINGS_APPLICATION)
    return host.show(AssetEditor(bmaya.maya.asseteditor.AssetEditorSession(), parent=host.parent_window(), settings=settings),
                     object_name=OBJECT_NAME, dock=True)
