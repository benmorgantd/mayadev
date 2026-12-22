"""The Rig Template Editor window (RigModules `docs/templates.md`). A floating window, not a dockable one.

Top to bottom: the menu bar (File, Edit, Add, View, Validate, Help), the header (asset, rig, Use Active Rig, Build Rig, the module filter),
the graph (about two thirds) beside the properties sidebar, the graph's navigator in its bottom right corner, and the status line
(modules, constraints, errors; the errors' list opens from the icon). Modules are nodes, parent structure is edges, a constraint or
solver is a pill on its target module.

Phase 2: the sidebar edits a module's name, side, mirror, shape, arguments and parents, and File > Save Template writes the template.
Each edit is made on a copy of the template with a function of `core.rigtemplate.edit` and is one step of the undo stack. What the editor
keeps of its own (node positions, collapse modes, named groups) goes to `template.layout.json` beside the template, in the same undo stack.

Every Add entry makes its entry with the fewest keys the user must then fill in, and selects it for the sidebar.
"""

from __future__ import annotations

import copy
import functools
import json
import os

import shiboken6
from PySide6 import QtCore, QtGui, QtWidgets

import bmaya.core.asset
import bmaya.core.log
import bmaya.core.prompts
from bmaya.core import usage
from bmaya.core.rigtemplate import edit, jsonfmt, layout, schema
from bmaya.core.rigtemplate import graph as rig_graph
from bmaya.maya_ui import addsearch, filtercombo, helpmenu, host, menuactions, templateinspector, theme, widgets
from bmaya.maya_ui.graphview import items as graph_items, legend, minimap, scene as graph_scene, view as graph_view

OBJECT_NAME = "bmayaRigTemplateEditor"
DEFAULT_SIZE = (1400, 850)
SETTING_IMPLICIT = "showImplicitParents"
SETTING_CONSTRAINT_EDGES = "showConstraintEdges"
SETTING_LEGEND = "showPortLegend"
SETTING_FORCE_NEW_SCENE = "forceNewSceneOnBuild"
OPEN_FRAME_MS = 400  # after a load or opening, every resize re-frames everything until the window has been still this long
TEMPLATE_FILTER = "Rig templates (*.json);;All files (*)"
ORGANIZATION = "bmaya"
APPLICATION = "RigTemplateEditor"
RECENT_MAX = 10
RESULT = object()   # apply_edit's `selection`: select the name the edit returned


def template_name_of(path: str) -> str:
    """The `rigTemplateName` of the template file at `path`, or "" when the file cannot be read or has none."""
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, ValueError):
        return ""
    name = data.get("rigTemplateName") if isinstance(data, dict) else ""
    return name.strip() if isinstance(name, str) else ""


def recent_labels(paths: list[str]) -> list[str]:
    """What the Open Recent menu shows for each path: the template's own name. A template without one, or whose name another entry
    shares, shows the end of its path instead, with as many folders as it takes to tell it from the others (`default/template.json`,
    then `rigs/default/template.json`, then `viking/rigs/default/template.json`)."""
    names = [template_name_of(path) for path in paths]
    parts = [os.path.normpath(path).replace("\\", "/").split("/") for path in paths]
    depth = [min(2, len(p)) for p in parts]   # the folder and the file
    tail = lambda index: "/".join(parts[index][-depth[index]:])   # noqa: E731
    labels = [name or tail(index) for index, name in enumerate(names)]
    for _ in range(max((len(p) for p in parts), default=0)):
        clashing = [index for index, label in enumerate(labels) if labels.count(label) > 1]
        if not clashing:
            break
        for index in clashing:
            if names[index]:
                names[index] = ""   # a shared name does not tell the entries apart: use the path
            elif depth[index] < len(parts[index]):
                depth[index] += 1
            labels[index] = tail(index)
    return labels


class StateCommand(QtGui.QUndoCommand):
    """One change of the editor's own state (positions, modes, groups). The scene applies it, forward and back."""

    def __init__(self, scene: graph_scene.GraphScene, text: str, old: layout.LayoutState, new: layout.LayoutState) -> None:
        super().__init__(text)
        self.scene, self.old, self.new = scene, old, new

    def redo(self) -> None:
        self.scene.apply_state(self.new)

    def undo(self) -> None:
        self.scene.apply_state(self.old)


class TemplateCommand(QtGui.QUndoCommand):
    """One edit of the template, with the editor state that followed a rename. Undo and redo show the template as it was or became."""

    def __init__(self, window: "RigTemplateEditorWindow", text: str, old: tuple[dict, layout.LayoutState, str], new: tuple[dict, layout.LayoutState, str]) -> None:
        super().__init__(text)
        self.window, self.old, self.new = window, old, new

    def redo(self) -> None:
        self.window.show_template(*self.new)

    def undo(self) -> None:
        self.window.show_template(*self.old)


class RigTemplateEditorWindow(QtWidgets.QWidget):
    def __init__(self, source, parent: QtWidgets.QWidget | None = None, prompter: bmaya.core.prompts.Prompter | None = None,
                 settings: QtCore.QSettings | None = None) -> None:
        """`settings` keeps the recent files; a test passes its own QSettings to keep it off the registry."""
        super().__init__(parent)
        self.settings = settings if settings is not None else QtCore.QSettings(ORGANIZATION, APPLICATION)
        self.setWindowTitle("Rig Template Editor")
        self.setWindowFlag(QtCore.Qt.WindowType.Window, True)   # a floating window that stays over Maya's, never docked: the graph is too wide for a dock
        self.resize(*DEFAULT_SIZE)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.source = source
        self._prompter = prompter
        self.path = ""
        self.template: dict = {}
        self._loading = False
        self._frame_on_show = False
        self._framing_open = False
        self._framing_timer = QtCore.QTimer(self)
        self._framing_timer.setSingleShot(True)
        self._framing_timer.timeout.connect(self._stop_framing_open)
        self.undo_stack = QtGui.QUndoStack(self)

        self.scene = graph_scene.GraphScene(self)
        self.view = graph_view.GraphView(self.scene)
        self.view.modeRequested.connect(lambda *args: usage.call(
            "rig_template_editor.collapse_selected.key", lambda: self.set_mode_selected(*args), usage.KIND_HOTKEY))
        self.view.autoLayoutRequested.connect(lambda *args: usage.call(
            "rig_template_editor.auto_layout.key", lambda: self.scene.auto_layout(*args), usage.KIND_HOTKEY))
        self.view.addMenuRequested.connect(lambda *args: usage.call(
            "rig_template_editor.add_menu.canvas", lambda: self.show_add_menu(*args)))
        self.navigator = minimap.MiniMap(self.view)
        self.legend = legend.PortLegend(self.view)
        self.scene.userChanged.connect(lambda *args: usage.call(
            "rig_template_editor.layout_change", lambda: self._on_user_changed(*args)))
        self.scene.connectRequested.connect(lambda *args: usage.call(
            "rig_template_editor.connect_nodes", lambda: self._on_connect(*args)))
        self.scene.connectRefused.connect(lambda reason: self._say(reason))
        self.scene.commentEditRequested.connect(self.edit_comment_text)
        self.scene.selectionChanged.connect(self._update_selection_label)
        self.scene.selectionChanged.connect(self._on_selection)
        self.view.viewChanged.connect(self._update_zoom_label)
        self.undo_stack.cleanChanged.connect(lambda clean: self._update_title())
        self.inspector = templateinspector.Inspector()
        self.inspector.edited.connect(lambda *args: usage.call(
            "rig_template_editor.inspector_edit", lambda: self.apply_edit(*args)))
        self._newline = "\n"   # the file's own line ending, kept on save
        self._keep_fields = False
        self._showing = False   # while a template is being shown, selection changes are not the user's
        self._place_at: QtCore.QPointF | None = None   # where the Add menu was asked for with Tab: a new node lands there, not at the view's centre

        layout_ = QtWidgets.QVBoxLayout(self)
        layout_.setContentsMargins(6, 6, 6, 6)
        self.menu_bar = QtWidgets.QMenuBar()
        layout_.addWidget(self.menu_bar)
        layout_.addLayout(self._build_header())
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.view)
        self.splitter.addWidget(self.inspector)
        self.splitter.setStretchFactor(0, 2)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([DEFAULT_SIZE[0] * 2 // 3, DEFAULT_SIZE[0] // 3])
        self.splitter.setChildrenCollapsible(False)
        layout_.addWidget(self.splitter, 1)
        layout_.addLayout(self._build_status_row())
        self._build_menus()
        self.refresh_assets()
        host.delete_at_maya_exit(self)

    # ---- building the window ---------------------------------------------------------------

    def _build_header(self) -> QtWidgets.QHBoxLayout:
        row = QtWidgets.QHBoxLayout()
        self.asset_combo = filtercombo.FilterCombo(allow_free_text=False)
        self.asset_combo.setToolTip("The asset whose rig template is shown.")
        self.rig_combo = QtWidgets.QComboBox()
        self.rig_combo.setToolTip("The rig of the asset (rigs/<rig>/template.json).")
        self.use_active_button = QtWidgets.QPushButton("Use Active Rig")
        self.use_active_button.setToolTip("Show the template of the active rig.")
        self.filter_edit = QtWidgets.QLineEdit()
        self.filter_edit.setPlaceholderText("Filter modules")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setToolTip("Dims every node whose name or type does not match. Enter selects and frames the matches.")
        self.filter_edit.setMaximumWidth(220)
        self.build_button = QtWidgets.QPushButton("Build Rig")
        self.build_button.setToolTip("Build the rig of this asset from its saved files in the open scene (the template, skeleton, shapes and "
                                     "default look). Unsaved changes to the template are saved first.")
        self.force_new_scene_check = QtWidgets.QCheckBox("Force New Scene")
        self.force_new_scene_check.setToolTip("Open a new, empty scene before building, discarding the open scene without asking.")
        self.force_new_scene_check.setChecked(self.settings.value(SETTING_FORCE_NEW_SCENE, False, type=bool))
        self.force_new_scene_check.toggled.connect(lambda checked: self.settings.setValue(SETTING_FORCE_NEW_SCENE, checked))
        for control in (QtWidgets.QLabel("Rig root"), self.asset_combo, self.rig_combo, self.use_active_button, self.build_button,
                        self.force_new_scene_check):
            row.addWidget(control, 1 if control is self.asset_combo else 0)
        row.addStretch(1)
        row.addWidget(self.filter_edit)
        self.asset_combo.committed.connect(lambda asset_id: usage.call(
            "rig_template_editor.pick_asset", lambda: self._on_asset_picked(asset_id)))
        self.asset_combo.activated.connect(lambda index: usage.call(
            "rig_template_editor.pick_asset", lambda: self._on_asset_picked(self.asset_combo.itemText(index))))
        self.rig_combo.activated.connect(lambda index: usage.call("rig_template_editor.pick_rig", self._load_rig))
        self.use_active_button.clicked.connect(lambda *args: usage.call("rig_template_editor.use_active_rig",
                                                                         self.use_active_rig))
        self.build_button.clicked.connect(lambda *args: usage.call("rig_template_editor.build_rig", self.build_rig))
        self.filter_edit.textChanged.connect(self.scene.set_filter)
        self.filter_edit.returnPressed.connect(self._select_filtered)
        return row

    def _build_status_row(self) -> QtWidgets.QHBoxLayout:
        row = QtWidgets.QHBoxLayout()
        self.counts_label = QtWidgets.QLabel("No template loaded.")
        self.errors_notice = widgets.NoticeBar("Template problems", kind="warning")
        self.message_label = QtWidgets.QLabel()
        self.message_label.setProperty("muted", True)
        self.selection_label = QtWidgets.QLabel()
        self.selection_label.setProperty("muted", True)
        self.zoom_label = QtWidgets.QLabel("100%")
        self.zoom_label.setProperty("muted", True)
        row.addWidget(self.counts_label)
        row.addWidget(self.errors_notice, 1)
        row.addWidget(self.message_label)
        row.addWidget(self.selection_label)
        row.addWidget(self.zoom_label)
        return row

    def _build_menus(self) -> None:
        bar = self.menu_bar
        file_menu = menuactions.add_menu(bar, "File")
        menuactions.add_action(file_menu, "Load Template...", self.load_dialog, "Open a template file.", usage_id="rig_template_editor.load_template").setShortcut(QtGui.QKeySequence("Ctrl+O"))
        self.recent_menu = QtWidgets.QMenu("Open Recent", file_menu)
        file_menu.addMenu(self.recent_menu)
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        self.reload_action = menuactions.add_action(file_menu, "Reload", self.reload, "Read the template file again. The layout stays as it is.",
                                                usage_id="rig_template_editor.reload")
        file_menu.addSeparator()
        self.save_template_action = menuactions.add_action(file_menu, "Save Template", self.save_template,
                                                        "Write the template to its file, and the layout (node positions, groups, comments) beside it. The first save of a hand-written file reformats it once.",
                                                        usage_id="rig_template_editor.save_template")
        self.save_template_action.setShortcut(QtGui.QKeySequence("Ctrl+S"))
        save_as = menuactions.add_action(file_menu, "Save Template As...", self.save_template_as, "Write the template and its layout to another file.",
                                      usage_id="rig_template_editor.save_template_as")
        save_as.setShortcut(QtGui.QKeySequence("Ctrl+Shift+S"))

        edit_menu = menuactions.add_menu(bar, "Edit")
        self.undo_action = self.undo_stack.createUndoAction(edit_menu, "Undo")
        self.redo_action = self.undo_stack.createRedoAction(edit_menu, "Redo")
        self.undo_action.setShortcut(QtGui.QKeySequence("Ctrl+Z"))
        self.redo_action.setShortcut(QtGui.QKeySequence("Ctrl+Shift+Z"))
        edit_menu.addAction(self.undo_action)
        edit_menu.addAction(self.redo_action)
        edit_menu.addSeparator()
        menuactions.add_action(edit_menu, "Select All", self.select_all, "Select every node.", usage_id="rig_template_editor.select_all").setShortcut(QtGui.QKeySequence("Ctrl+A"))
        menuactions.add_action(edit_menu, "Group Selected...", self.group_selected, "Group the selected nodes under a name. Double-click a group to collapse it.", usage_id="rig_template_editor.group_selected").setShortcut(QtGui.QKeySequence("Ctrl+G"))
        menuactions.add_action(edit_menu, "Ungroup", self.ungroup, "Dissolve the selected group, or the group of the selected nodes.", usage_id="rig_template_editor.ungroup").setShortcut(QtGui.QKeySequence("Ctrl+Shift+G"))
        menuactions.add_action(edit_menu, "Rename Group...", self.rename_group, "Give the selected group another name.",
                            usage_id="rig_template_editor.rename_group")
        edit_menu.addSeparator()
        delete_action = menuactions.add_action(edit_menu, "Delete", self.delete_selected, "Remove only the selected modules, constraints or connections. What named a "
                                            "deleted module stays and is marked as a problem; no node moves. Undo brings it all back.",
                                            usage_id="rig_template_editor.delete")
        delete_action.setShortcut(QtGui.QKeySequence("Delete"))
        self.delete_action = delete_action

        add_menu = self.add_menu = menuactions.add_menu(bar, "Add")
        # The module and constraint types are the plugin's: with none loaded those two menus are empty.
        for title, names in {"Modules": schema.module_types(), "Constraints": schema.constraint_types(), "Solvers": ("Pose Solver",),
                             "Remaps": ("Remap",)}.items():
            sub = QtWidgets.QMenu(title, add_menu)
            add_menu.addMenu(sub)
            for name in names:
                if title == "Modules":
                    menuactions.add_action(sub, name, lambda module_type=name: self.add_module(module_type),
                                        f"Add an empty {name} module at the centre of the view (Tab in the graph: at the cursor). Its type cannot change afterwards.",
                                        usage_id=f"rig_template_editor.add_module.{name}")
                elif title == "Constraints":
                    menuactions.add_action(sub, name, lambda constraint_type=name: self.add_constraint(constraint_type),
                                        f"Add a {name} constraint with no target. Pick its target and drivers in the sidebar; until then it sits on the layout.",
                                        usage_id=f"rig_template_editor.add_constraint.{name}")
                elif title == "Solvers":
                    menuactions.add_action(sub, name, lambda: self.add_solver(),
                                        "Add a pose solver with no targets and no drivers. Pick them in the sidebar; until a target is set it sits on the layout.",
                                        usage_id="rig_template_editor.add_solver")
                else:
                    menuactions.add_action(sub, name, lambda: self.add_remap(),
                                        "Add a remap at the centre of the view (Tab in the graph: at the cursor), with one channel. Set its source, ranges and curve in the sidebar.",
                                        usage_id="rig_template_editor.add_remap")

        add_menu.addSeparator()
        menuactions.add_action(add_menu, "Comment", lambda: self.add_comment(False),
                            "Add a note at the centre of the view (Tab in the graph: at the cursor). Double-click it to edit the text. It is kept beside the template, never in it.",
                            usage_id="rig_template_editor.add_comment")
        menuactions.add_action(add_menu, "Comment Frame", lambda: self.add_comment(True),
                            "Add a tinted frame behind the nodes it covers, with a title. It holds nothing: select it with nodes and Group to hold them.",
                            usage_id="rig_template_editor.add_comment_frame")
        comment_menu = QtWidgets.QMenu("Comment", edit_menu)
        edit_menu.insertMenu(delete_action, comment_menu)
        menuactions.add_action(comment_menu, "Edit Text...", lambda: [self.edit_comment_text(comment_id) for comment_id in self.scene.selected_comment_ids()[:1]],
                            "Change the text of the selected comment.", usage_id="rig_template_editor.edit_comment_text")
        menuactions.add_action(comment_menu, "Frame or Note", self.toggle_comment_frame, "Switch the selected comments between a note and a frame behind the nodes.",
                            usage_id="rig_template_editor.toggle_comment_frame")
        for color in layout.COMMENT_COLORS:
            menuactions.add_action(comment_menu, color.capitalize(), lambda color=color: self.set_comment_color(color), f"Tint the selected comments {color}.",
                                usage_id=f"rig_template_editor.comment_color.{color}")

        view_menu = menuactions.add_menu(bar, "View")
        menuactions.add_action(view_menu, "Frame Selected or All (F)", lambda: self.view.frame(True), "Frame the selection, or everything when nothing is selected.",
                            usage_id="rig_template_editor.frame")
        view_menu.addSeparator()
        menuactions.add_action(view_menu, "Auto Layout (L)", self.scene.auto_layout, "Place every node by parent depth, left to right, with room between the columns. A limb comes before its foot or ribbon.",
                            usage_id="rig_template_editor.auto_layout.menu")
        mode_menu = QtWidgets.QMenu("Collapse", view_menu)
        view_menu.addMenu(mode_menu)
        for number, mode in enumerate(layout.MODES, 1):
            menuactions.add_action(mode_menu, f"{mode.capitalize()}: selected ({number})", lambda mode=mode: self.set_mode_selected(mode),
                                {"minimal": "Title bar only.", "partial": "The plugs and sockets the template connects.", "full": "Those and the module's arguments."}[mode],
                                usage_id=f"rig_template_editor.collapse_selected.{mode}")
        mode_menu.addSeparator()
        for mode in layout.MODES:
            menuactions.add_action(mode_menu, f"{mode.capitalize()}: all", lambda mode=mode: self.scene.set_default_mode(mode), f"Every node {mode}.",
                                usage_id=f"rig_template_editor.collapse_all.{mode}")
        view_menu.addSeparator()
        self.implicit_action = menuactions.add_action(view_menu, "Show Implicit Parents", self._edge_options_changed,
                                                   "Draw the default parent: a plug the template does not list attaches to layout_00_M_MOD.end.", checkable=True,
                                                   usage_id="rig_template_editor.toggle_implicit_parents")
        self.constraint_edges_action = menuactions.add_action(view_menu, "Show All Constraint Edges", self._edge_options_changed,
                                                           "Draw every driver edge. Otherwise only those of the selected constraint or module.", checkable=True,
                                                           usage_id="rig_template_editor.toggle_constraint_edges")
        # Both are on by default, and the choice is remembered between sessions
        self.implicit_action.setChecked(self.settings.value(SETTING_IMPLICIT, True, type=bool))
        self.constraint_edges_action.setChecked(self.settings.value(SETTING_CONSTRAINT_EDGES, True, type=bool))
        self.scene.set_edge_options(show_implicit=self.implicit_action.isChecked(), show_constraint_edges=self.constraint_edges_action.isChecked())
        self.navigator_action = menuactions.add_action(view_menu, "Show Navigator", lambda: self.navigator.setVisible(self.navigator_action.isChecked()),
                                                    "The overview in the bottom right corner.", checkable=True,
                                                    usage_id="rig_template_editor.toggle_navigator")
        self.navigator_action.setChecked(True)
        self.legend_action = menuactions.add_action(view_menu, "Show Port Legend", self._legend_changed,
                                                 "What the marks beside a port's name mean: a DAG or matrix parent, a constraint driver or target.", checkable=True,
                                                 usage_id="rig_template_editor.toggle_port_legend")
        self.legend_action.setChecked(self.settings.value(SETTING_LEGEND, True, type=bool))
        self.legend.setVisible(self.legend_action.isChecked())

        validate_menu = menuactions.add_menu(bar, "Validate")
        menuactions.add_action(validate_menu, "Check Template", self.check_template, "Check the names, references and parent loops that can be found from the file alone.",
                            usage_id="rig_template_editor.check_template")
        menuactions.add_action(validate_menu, "Check With RigModules", self.check_with_rigmodules, "Runs RigModules' own read phase checks on the template: "
                            "keys, arguments, names, module types and parent structure. It does not resolve joints, so a clean result is not a build.",
                            usage_id="rig_template_editor.check_with_rigmodules")

        help_menu = helpmenu.add_help_menu(bar, [helpmenu.HelpLink("Rig Templates", helpmenu.rigmodules_doc("templates.md")),
                                                 helpmenu.HelpLink("Modules", helpmenu.rigmodules_doc("modules.md"))])
        help_menu.addSeparator()
        menuactions.add_action(help_menu, "Navigation Controls", lambda: widgets.show_text_dialog(self, "Navigation Controls", graph_view.NAVIGATION_HELP),
                            "Mouse and key controls of the graph.")

    # ---- the rig root ----------------------------------------------------------------------

    def prompter(self) -> bmaya.core.prompts.Prompter:
        return self._prompter or bmaya.core.prompts.current()

    def refresh_assets(self) -> None:
        self.asset_combo.set_items(self.source.asset_ids())

    def _on_asset_picked(self, asset_id: str) -> None:
        if self._loading or asset_id not in self.asset_combo.items():
            return
        self._loading = True
        try:
            self.rig_combo.clear()
            self.rig_combo.addItems(self.source.rigs(asset_id))
        finally:
            self._loading = False
        self._load_rig()

    def _load_rig(self) -> None:
        asset_id, rig = self.asset_combo.value(), self.rig_combo.currentText()
        if self._loading or not asset_id or not rig:
            return
        path = self.source.template_path(asset_id, rig)
        if os.path.isfile(path):
            self.load_path(path)
        else:
            self._say(f"{asset_id} rig {rig} has no template at {path}.")

    def build_rig(self) -> bool:
        """Builds the rig of the chosen asset in the open scene, from its saved files. The open template must be that rig's own file, and
        unsaved changes are saved first (asked), because the build reads the file. True when the rig was built; the reason is on the
        status line when it was not."""
        asset_id, rig = self.asset_combo.value(), self.rig_combo.currentText()
        if not self.template or not asset_id or not rig or not self.source.can_build():
            self._say("Choose an asset and rig with a template to build." if self.source.can_build() else "Building needs Maya.")
            return False
        if os.path.normcase(os.path.normpath(self.source.template_path(asset_id, rig))) != os.path.normcase(os.path.normpath(self.path)):
            self._say(f"The open template is not the template of {asset_id} rig {rig}. Choose that rig above to build it.")
            return False
        if not self.undo_stack.isClean():
            if not self.prompter().confirm("Build Rig", "The build reads the saved template. Save your changes and build?", "Save and Build"):
                return False
            if not self.save_template():
                return False
        self._say(f"Building {rig}...")
        QtWidgets.QApplication.processEvents()
        cleared = False
        try:
            if self.force_new_scene_check.isChecked():
                self.source.new_scene()
                cleared = True
            rig_root = self.source.build_rig(asset_id, rig)
        except Exception as error:   # the build raises asset, plugin and Maya errors; each says what is wrong
            bmaya.core.log.error(f"Build Rig of {asset_id} rig {rig} failed: {error}")
            self._say(f"The build failed: {error}" + (" The scene was cleared first." if cleared else ""))
            return False
        self._say(f"Built {rig}: {rig_root}")
        return True

    def use_active_rig(self) -> None:
        active = self.source.active_rig()
        if active is None:
            self._say("There is no active rig.")
            return
        asset_id, rig = active
        if asset_id not in self.asset_combo.items():
            self.refresh_assets()
        self.asset_combo.set_value(asset_id)
        self._loading = True
        try:
            self.rig_combo.clear()
            self.rig_combo.addItems(self.source.rigs(asset_id))
            self.rig_combo.setCurrentText(rig)
        finally:
            self._loading = False
        self._load_rig()

    def follow_path(self, path: str) -> bool:
        """Sets the asset and rig combos to the asset and rig whose template is the file at `path`, without loading anything. A file that
        is no asset's template (a loose file, a copy elsewhere) leaves them as they are. True when they now name that rig."""
        key = os.path.normcase(os.path.normpath(path))
        found = None
        for asset_id in self.asset_combo.items():
            for rig in self.source.rigs(asset_id):
                try:
                    candidate = self.source.template_path(asset_id, rig)
                except (bmaya.core.asset.AssetError, bmaya.core.asset.ProjectError, bmaya.core.asset.AssetIdError):
                    continue
                if candidate and os.path.normcase(os.path.normpath(candidate)) == key:
                    found = (asset_id, rig)
                    break
            if found:
                break
        if found is None:
            return False
        asset_id, rig = found
        self._loading = True   # the combos change without the picks that would load the rig again
        try:
            if self.asset_combo.value() != asset_id or not self.rig_combo.count():
                self.asset_combo.set_value(asset_id)
                self.rig_combo.clear()
                self.rig_combo.addItems(self.source.rigs(asset_id))
            self.rig_combo.setCurrentText(rig)
        finally:
            self._loading = False
        return True

    # ---- files -----------------------------------------------------------------------------

    def load_dialog(self) -> None:
        path = self.prompter().ask_file("Load Rig Template", TEMPLATE_FILTER, False, os.path.dirname(self.path))
        if path:
            self.load_path(path)

    def recent_paths(self) -> list[str]:
        """The files opened or saved lately, newest first. A single path comes back from QSettings as a string."""
        value = self.settings.value("recent", [])
        paths = [value] if isinstance(value, str) else list(value or [])
        return [path for path in paths if path]

    def _remember(self, path: str) -> None:
        path = os.path.normpath(path)
        paths = [path] + [other for other in self.recent_paths() if os.path.normcase(other) != os.path.normcase(path)]
        self.settings.setValue("recent", paths[:RECENT_MAX])

    def _fill_recent_menu(self) -> None:
        """Lists the recent files that still exist, newest first, by template name, with the full path as the tip. Called as the menu opens."""
        menu = self.recent_menu
        menu.clear()
        paths = [path for path in self.recent_paths() if os.path.isfile(path)]
        for path, label in zip(paths, recent_labels(paths)):
            menuactions.add_action(menu, label.replace("&", "&&"), functools.partial(self.load_path, path), path)
        if not paths:
            menuactions.add_action(menu, "(none)", lambda: None, "No template has been opened yet.").setEnabled(False)
            return
        menu.addSeparator()
        menuactions.add_action(menu, "Clear Recent", self.clear_recent, "Forget the list of recent files.")

    def clear_recent(self) -> None:
        self.settings.setValue("recent", [])

    def reload(self) -> None:
        if self.path:
            self.load_path(self.path, keep_layout=True)

    def load_path(self, path: str, keep_layout: bool = False) -> bool:
        """Shows the template at `path` with its saved layout (or an automatic one). False, with the reason on the status line, when the
        file cannot be read as a template."""
        try:
            with open(path, encoding="utf-8", newline="") as stream:
                raw = stream.read()
            template = json.loads(raw)
        except (OSError, ValueError) as error:
            self._say(f"Could not read {path}: {error}")
            return False
        if not isinstance(template, dict):
            self._say(f"{path} is not a rig template.")
            return False
        self._newline = "\r\n" if "\r\n" in raw else "\n"
        migrated = edit.migrate_legacy_keys(template)
        if keep_layout and self.path == path:
            state, warning = self.scene.current_state(), ""
        else:
            state, warning = layout.read_state(path)
        self.path, self.template = path, template
        self.follow_path(path)   # the header names the asset and rig this file belongs to, however it was opened
        self._remember(path)
        self._showing = True
        try:
            self.scene.load(rig_graph.build_graph(template), state)
        finally:
            self._showing = False
        self.undo_stack.clear()
        self.undo_stack.setClean()
        if migrated:
            self.undo_stack.resetClean()   # the file still has the old key: the title shows the template as unsaved until it is written
            warning = f"Renamed the old `socket` key to `driver` on {migrated} constraint drivers. Save Template writes it to the file."
        self.filter_edit.clear()
        self._say(warning)
        self._refresh_status()
        self._show_selection()
        if self.isVisible():
            self._frame_all_when_settled()
        else:
            self._frame_on_show = True   # showEvent frames it, once the window has its size
        return True

    def save_template(self, path: str = "") -> bool:
        """Writes the template to `path` (default: the file it was loaded from), and the layout beside it, in `jsonfmt`'s format and the
        file's own line ending."""
        path = path or self.path
        if not path or not self.template:
            self._say("Load a template first.")
            return False
        try:
            with open(path, "w", encoding="utf-8", newline="") as stream:
                stream.write(jsonfmt.dumps(self.template).replace("\n", self._newline))
        except OSError as error:
            self._say(f"Could not write {path}: {error}")
            return False
        kept = not layout.save_state(path, self.scene.current_state())
        self.path = path
        self._remember(path)
        self.undo_stack.setClean()
        self._update_title()
        self._say(f"Saved {os.path.basename(path)}" + (f", but {os.path.basename(layout.sidecar_path(path))} was written by a newer version and was left alone." if kept else ""))
        return True

    def save_template_as(self) -> None:
        path = self.prompter().ask_file("Save Rig Template As", TEMPLATE_FILTER, True, os.path.dirname(self.path))
        if path:
            self.save_template(path)

    # ---- editing the template --------------------------------------------------------------

    def apply_edit(self, text: str, apply, selection: object = None, place: bool = False) -> None:
        """Makes an edit of the template with `apply(template)` on a copy, as one undo step. An edit that cannot be made says why on the
        status line and leaves the template as it is. `selection` is what is selected after it: None keeps the sidebar's page and follows
        a rename, a node id or "" (the rig) selects that, and RESULT selects the name `apply` returns. `place` puts that new node at the
        centre of the view, or where Tab asked for the Add menu."""
        if not self.template:
            return
        new = copy.deepcopy(self.template)
        try:
            result = apply(new)
        except edit.EditError as error:
            self._say(str(error))
            self._show_selection()   # puts the fields back to what the template says
            return
        if new == self.template:
            return
        state = self.scene.current_state()
        renames = edit.name_changes(self.template, new)
        new_state = state.copy()
        new_state.rename(renames)
        gone = edit.entry_names(self.template) - edit.entry_names(new)
        if gone:
            new_state.forget(gone)   # a delete: only its node's entries go, no other node moves
        shown = self.inspector.shown_id
        chosen = result if selection is RESULT else (renames.get(shown, shown) if selection is None else selection)
        if place and isinstance(chosen, str):
            centre = self._place_at or self.view.mapToScene(self.view.viewport().rect().center())
            new_state.positions[chosen] = (centre.x(), centre.y())
        self._keep_fields = selection is None   # an edit typed in a field: the fields already say it
        try:
            self.undo_stack.push(TemplateCommand(self, text, (self.template, state, shown), (new, new_state, chosen)))
        finally:
            self._keep_fields = False

    def show_add_menu(self, scene_point: QtCore.QPointF, global_point: QtCore.QPoint) -> None:
        """Tab in the graph: the search popup over the entries of the Add menu, at the cursor. What is added there lands at `scene_point`."""
        self._place_at = scene_point
        try:
            action = self._run_search(global_point)
            if action is not None:
                action.trigger()
        finally:
            self._place_at = None

    def _run_search(self, global_point: QtCore.QPoint) -> QtGui.QAction | None:
        """Blocks on the search popup (tests replace this) and returns the Add action the user took, or None."""
        popup = addsearch.AddSearch(addsearch.entries_of(self.add_menu), self)
        popup.show_at(global_point)
        return popup.chosen

    def add_module(self, module_type: str) -> None:
        self.apply_edit(f"Add {module_type}", functools.partial(edit.add_module, module_type=module_type), selection=RESULT, place=True)
        self._say(f"Added a {module_type} module. Set its side and arguments in the sidebar, then connect its plugs.")

    def selected_module(self) -> str:
        """The module a new constraint belongs to: the selected module, or the module the selected constraint sits on. "" when there is none."""
        for node_id in self.scene.selected_node_ids():
            node = self.scene.graph.nodes.get(node_id)
            if node is not None and node.kind == rig_graph.MODULE:
                return node_id
        for pill_id in self.scene.selected_pill_ids():
            host = self.scene.pill_for[pill_id].parentItem().node
            if host.kind == rig_graph.MODULE:
                return host.id
        return ""

    def add_constraint(self, constraint_type: str) -> None:
        """Adds a constraint. With a module selected it targets that module's first free child plug, so it sits on the module at once and the
        user changes the plug (or the driver) in the sidebar; with nothing selected it has no target and sits on the layout."""
        module = self.selected_module()
        target = rig_graph.default_target(self.template, module) if module else ""
        self.apply_edit(f"Add {constraint_type} constraint", functools.partial(edit.add_constraint, constraint_type=constraint_type, target=target),
                        selection=RESULT)
        self._say(f"Added a {constraint_type} constraint on {target}. Add its drivers in the sidebar, and change its target if it should sit on another plug."
                  if target else
                  f"Added a {constraint_type} constraint. It sits on the layout until you pick its target in the sidebar.")

    def add_solver(self) -> None:
        self.apply_edit("Add pose solver", edit.add_solver, selection=RESULT)
        self._say("Added a pose solver. It sits on the layout until you pick its targets in the sidebar.")

    def add_remap(self) -> None:
        self.apply_edit("Add remap", edit.add_remap, selection=RESULT, place=True)
        self._say("Added a remap with one channel. Set its source, ranges and curve in the sidebar.")

    def delete_selected(self) -> None:
        """Removes the selected modules, constraints, solvers and remaps, and disconnects the selected edges. Only the selected
        items go: what referred to a deleted module stays as written and the graph marks it as a problem, and no node moves. Undo
        brings back the template and the positions as they were."""
        edges = self.scene.selected_edges()
        ids = [node_id for node_id in self.scene.selected_node_ids() + self.scene.selected_pill_ids()
               if node_id in self.scene.graph.nodes and node_id != rig_graph.LAYOUT_ID]
        notes = self.scene.selected_comment_ids()
        if notes and not ids and not edges:   # comments are the editor's own: no template edit, no dirty template
            self.scene.delete_comments(notes)
            return
        if notes:
            self.undo_stack.beginMacro("Delete")
            self.scene.delete_comments(notes)
            try:
                self._delete_template_items(edges, ids)
            finally:
                self.undo_stack.endMacro()
            return
        if not ids and not edges:
            self._say("Select a module, constraint, comment or connection to delete.")
            return
        self._delete_template_items(edges, ids)

    def _delete_template_items(self, edges: list, ids: list[str]) -> None:
        dangling = sum(edit.references_to(self.template, node_id) for node_id in ids
                       if self.scene.graph.nodes[node_id].kind == rig_graph.MODULE and any(entry.get("name") == node_id for entry in self.template.get("rigModules", [])))

        def apply(template: dict) -> None:
            for edge in edges:
                edit.disconnect(template, edge.target, edge.target_port)
            for node_id in ids:
                kind = self.scene.graph.nodes[node_id].kind
                if kind == rig_graph.MODULE:
                    if any(entry.get("name") == node_id for entry in template.get("rigModules", [])):
                        edit.remove_module(template, node_id)
                else:
                    edit.remove_entry(template, node_id)

        self.apply_edit("Delete " + (", ".join(ids) if ids else "connection"), apply, selection="")
        self._say(f"Deleted {', '.join(ids) if ids else 'the connection'}."
                  + (f" {dangling} reference(s) to it now point at nothing: they are marked as problems." if dangling else ""))

    def _on_connect(self, source: str, socket: str, target: str, plug: str, matrix: bool) -> None:
        """A drag from a socket to a child plug: parents the plug under the socket, unless that would make a module its own ancestor."""
        nodes = self.scene.graph.nodes
        # A port the module has only with a bool argument on (an fkStyle ribbon's endFollow): connecting to it turns the argument on first.
        locks = [(module, argument) for module, outgoing, port in ((source, True, socket), (target, False, plug))
                 if module in nodes and (argument := nodes[module].locked.get((outgoing, port)))]

        def connect(template: dict) -> None:
            for module, argument in locks:
                edit.set_arg(template, module, argument, True)
            edit.connect(template, target, plug, source, socket, matrix)

        trial = copy.deepcopy(self.template)
        try:
            connect(trial)
        except edit.EditError as error:
            self._say(str(error))
            return
        loops = lambda template: sum("own DAG parent" in problem.message for problem in rig_graph.build_graph(template).problems)   # noqa: E731
        if loops(trial) > loops(self.template):
            self._say(f"Not connected: {source} is below {target}, so {target} would become its own parent.")
            return
        self.apply_edit(f"Connect {source}.{socket} to {target}.{plug}", connect, selection=target)
        if locks:
            self._say("Turned on " + ", ".join(f"{argument} of {module}" for module, argument in locks) + " for the connection.")

    def show_template(self, template: dict, state: layout.LayoutState, select: str) -> None:
        """Shows `template` with `state`, selecting `select` (a node id, or "" for the rig). The fields of the page already shown are
        kept while the same node stays selected, so an edit never takes the focus from the field being typed in."""
        self.template = template
        self._showing = True
        try:
            self.scene.load(rig_graph.build_graph(template), state)
            item = self.scene.nodes.get(select) or self.scene.pill_for.get(select)
            if item is not None:
                item.setSelected(True)
        finally:
            self._showing = False
        self._refresh_status()
        node = self.scene.graph.nodes.get(select)
        if self._keep_fields and node is not None and node.id == self.inspector.shown_id:
            self.inspector.update_problems(node)
        else:
            self._show_selection()

    def _on_selection(self) -> None:
        if not self._showing:
            self._show_selection()

    def _show_selection(self) -> None:
        ids = [node_id for node_id in self.scene.selected_node_ids() if node_id in self.scene.graph.nodes]
        pills = [item.node.id for item in self.scene.selectedItems() if isinstance(item, graph_items.PillItem)]
        chosen = ids[0] if len(ids) == 1 and not pills else (pills[0] if len(pills) == 1 and not ids else "")
        node = self.scene.graph.nodes.get(chosen)
        if node is None or node.kind == rig_graph.LAYOUT:
            self.inspector.show_rig(self.template)
        elif node.kind == rig_graph.MODULE:
            self.inspector.show_module(self.template, node)
        else:
            self.inspector.show_entry(self.template, node)

    # ---- editing the editor's own state ----------------------------------------------------

    def _on_user_changed(self, text: str, old: layout.LayoutState, new: layout.LayoutState) -> None:
        self.undo_stack.push(StateCommand(self.scene, text, old, new))

    def select_all(self) -> None:
        for item in self.scene.nodes.values():
            if item.isVisible():
                item.setSelected(True)

    def _select_filtered(self) -> None:
        matches = self.scene.set_filter(self.filter_edit.text())
        self.scene.clearSelection()
        for node_id in matches:
            self.scene.nodes[node_id].setSelected(True)
        if matches:
            self.view.frame(True)

    def set_mode_selected(self, mode: str) -> None:
        ids = self.scene.selected_node_ids()
        if ids:
            self.scene.set_mode(ids, mode)
        else:
            self.scene.set_default_mode(mode)

    def add_comment(self, framed: bool) -> None:
        """A comment at the centre of the view, or where Tab asked for the Add menu. It is the editor's own state, so the template is not
        touched. A new one is asked for its text straight away."""
        at = self._place_at or self.view.mapToScene(self.view.viewport().rect().center())
        comment_id = self.scene.add_comment(at, framed)
        self.scene.clearSelection()
        item = self.scene.comments.get(comment_id)
        if item is not None:
            item.setSelected(True)
        self.edit_comment_text(comment_id)

    def edit_comment_text(self, comment_id: str) -> None:
        comment = self.scene.state.comment(comment_id)
        if comment is None:
            return
        text = self.prompter().ask_text("Comment", "Text", comment.text)
        if text is not None and text != comment.text:
            self.scene.edit_comment(comment_id, text=text)

    def set_comment_color(self, color: str) -> None:
        for comment_id in self.scene.selected_comment_ids():
            self.scene.edit_comment(comment_id, color=color)

    def toggle_comment_frame(self) -> None:
        for comment_id in self.scene.selected_comment_ids():
            comment = self.scene.state.comment(comment_id)
            if comment is not None:
                self.scene.edit_comment(comment_id, framed=not comment.framed)

    def group_selected(self) -> None:
        if len(self.scene.selected_member_ids()) < 2:
            self._say("Select two or more nodes or comments to group.")
            return
        taken = {group.name for group in self.scene.state.groups}
        number = 1
        while f"Group {number}" in taken:
            number += 1
        name = self.prompter().ask_text("Group", "Name for the group", f"Group {number}")
        if name and not self.scene.group_selected(name.strip()):
            self._say(f"Could not group: the name {name!r} is taken, or fewer than two of the nodes are free to group.")

    def ungroup(self) -> None:
        names = self.scene.selected_group_names()
        if not names:
            names = [group.name for group in self.scene.state.groups if set(group.members) & set(self.scene.selected_member_ids())]
        for name in names:
            self.scene.ungroup(name)

    def rename_group(self) -> None:
        for name in self.scene.selected_group_names():
            new_name = self.prompter().ask_text("Rename Group", "New name", name)
            if new_name and not self.scene.rename_group(name, new_name.strip()):
                self._say(f"The name {new_name!r} is empty or taken.")

    # ---- reading the result ----------------------------------------------------------------

    def check_template(self) -> None:
        """Builds the graph from the template again and shows what it finds."""
        if not self.template:
            self._say("Load a template first.")
            return
        graph = rig_graph.build_graph(self.template)
        self.scene.load(graph, self.scene.current_state())
        self._refresh_status()
        self._say("No problems found." if not graph.problems else f"{len(graph.problems)} problems found.")

    def check_with_rigmodules(self) -> None:
        """Sends the template's text to RigModules' validation and lists what it reports."""
        if not self.template:
            self._say("Load a template first.")
            return
        problems = schema.validate(json.dumps(self.template))
        if problems is None:
            self._say("The RigModules plugin is not loaded, so there is nothing to check against.")
        elif not problems:
            self._say("RigModules found no problems.")
        else:
            self._say(f"RigModules found {len(problems)} problems.")
            widgets.show_text_dialog(self, "Check With RigModules", "\n".join(f"{problem.where}: {problem.message}" for problem in problems))

    def _refresh_status(self) -> None:
        graph = self.scene.graph
        modules = len(graph.of_kind(rig_graph.MODULE))
        pills = len(graph.of_kind(rig_graph.CONSTRAINT, rig_graph.SOLVER))
        errors = graph.problem_count()
        colour = theme.GRAPH_ERROR if errors else theme.GRAPH_OK
        self.counts_label.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.counts_label.setText(f"{modules} modules · {pills} constraints · <span style='color:{colour}'>{errors} errors</span>")
        details = "\n".join(f"{problem.node_id}: {problem.message}" for problem in graph.problems)
        self.errors_notice.set_notice(f"{errors} problems. The nodes that have one are marked.", details)
        self._update_title()

    def _update_title(self) -> None:
        if not (shiboken6.isValid(self) and shiboken6.isValid(self.undo_stack)):   # a closing window reports its last change after it is gone
            return
        name = self.scene.graph.rig_name or os.path.basename(os.path.dirname(self.path)) or "no template"
        dirty = "" if self.undo_stack.isClean() else " *"
        self.setWindowTitle(f"Rig Template Editor: {name}{dirty}")

    def _update_selection_label(self) -> None:
        self.selection_label.setText(self.scene.selected_description())

    def _update_zoom_label(self) -> None:
        self.zoom_label.setText(f"{round(self.view.zoom() * 100)}%")

    def _say(self, text: str) -> None:
        self.message_label.setText(text)

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        if self._frame_on_show:
            self._frame_on_show = False
            self._frame_all_when_settled()

    def _legend_changed(self) -> None:
        self.legend.setVisible(self.legend_action.isChecked())
        self.settings.setValue(SETTING_LEGEND, self.legend_action.isChecked())

    def _edge_options_changed(self) -> None:
        implicit, constraint_edges = self.implicit_action.isChecked(), self.constraint_edges_action.isChecked()
        self.scene.set_edge_options(show_implicit=implicit, show_constraint_edges=constraint_edges)
        self.settings.setValue(SETTING_IMPLICIT, implicit)
        self.settings.setValue(SETTING_CONSTRAINT_EDGES, constraint_edges)

    def _frame_all_when_settled(self) -> None:
        """Frames everything now, and again after each resize until the window has been still for OPEN_FRAME_MS. A window that opens
        maximized is sized by the system after it is shown, and the graph builds before that: a frame at the first size fits nothing."""
        self._framing_open = True
        self._framing_timer.start(OPEN_FRAME_MS)
        self.view.frame(False)
        QtCore.QTimer.singleShot(0, lambda: self.view.frame(False))

    def _stop_framing_open(self) -> None:
        self._framing_open = False

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._framing_open:
            self._framing_timer.start(OPEN_FRAME_MS)   # still settling
            QtCore.QTimer.singleShot(0, lambda: self.view.frame(False))


def show_window() -> QtWidgets.QWidget:
    """Opens the Rig Template Editor maximized, as a floating window over Maya's (it is not dockable: the graph is large and
    wide), on the active rig's template when there is one."""
    import bmaya.maya.rigtemplate   # here, so the window's tests need no Maya

    window = RigTemplateEditorWindow(bmaya.maya.rigtemplate.make_source(), parent=host.parent_window())
    window.setWindowState(QtCore.Qt.WindowState.WindowMaximized)
    shown = host.show(window, object_name=OBJECT_NAME, dock=False)
    if window.source.active_rig() is not None:
        window.use_active_rig()
    return shown


def show_path(path: str) -> QtWidgets.QWidget:
    """Opens the Rig Template Editor on the template file at `path` (the Asset Editor's Template row). An open editor
    that keeps its unsaved edits is raised and left as it is, so the file is not loaded over them."""
    import bmaya.maya.rigtemplate   # here, so the window's tests need no Maya

    window = RigTemplateEditorWindow(bmaya.maya.rigtemplate.make_source(), parent=host.parent_window())
    window.setWindowState(QtCore.Qt.WindowState.WindowMaximized)
    shown = host.show(window, object_name=OBJECT_NAME, dock=False)
    if shown is window:
        window.load_path(path)
    return shown
