"""The Rig Template Editor window, phase 1: a read-only graph of a rig template (RigModules `docs/templates.md`). A floating window,
not a dockable one.

Top to bottom: the menu bar (File, Edit, Add, View, Validate, Help), the header (asset, rig, Use Active Rig, the module filter),
the graph with its navigator in the bottom right corner, and the status line (modules, constraints, errors; the errors' list opens
from the icon). Modules are nodes, parent structure is edges, a constraint or solver is a pill on its target module. The template is
never written. What the editor keeps of its own (node positions, collapse modes, named groups) goes to `template.layout.json`
beside the template through File > Save Layout, and every change to it is one step of the undo stack.

The Add menu lists what the editor will add; its entries stay disabled until editing arrives.
"""

from __future__ import annotations

import json
import os

from PySide6 import QtCore, QtGui, QtWidgets

import bmaya.core.prompts
from bmaya.core.rigtemplate import graph as rig_graph
from bmaya.core.rigtemplate import layout
from bmaya.maya_ui import filtercombo, helpmenu, host, theme, widgets
from bmaya.maya_ui.graphview import minimap, scene as graph_scene, view as graph_view

OBJECT_NAME = "bmayaRigTemplateEditor"
DEFAULT_SIZE = (1400, 850)
TEMPLATE_FILTER = "Rig templates (*.json);;All files (*)"
ADD_MENU = {
    "Modules": rig_graph.MODULE_TYPES,
    "Constraints": rig_graph.CONSTRAINT_TYPES,
    "Solvers": ("Pose Solver",),
    "Collisions": ("Push Out",),
    "Remaps": ("Remap",),
}
EDITING_LATER = "Adding to the template arrives with the editing phase. This editor only reads the template for now."


class StateCommand(QtGui.QUndoCommand):
    """One change of the editor's own state (positions, modes, groups). The scene applies it, forward and back."""

    def __init__(self, scene: graph_scene.GraphScene, text: str, old: layout.LayoutState, new: layout.LayoutState) -> None:
        super().__init__(text)
        self.scene, self.old, self.new = scene, old, new

    def redo(self) -> None:
        self.scene.apply_state(self.new)

    def undo(self) -> None:
        self.scene.apply_state(self.old)


class RigTemplateEditorWindow(QtWidgets.QWidget):
    def __init__(self, source, parent: QtWidgets.QWidget | None = None, prompter: bmaya.core.prompts.Prompter | None = None) -> None:
        super().__init__(parent)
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
        self.undo_stack = QtGui.QUndoStack(self)

        self.scene = graph_scene.GraphScene(self)
        self.view = graph_view.GraphView(self.scene)
        self.navigator = minimap.MiniMap(self.view)
        self.scene.userChanged.connect(self._on_user_changed)
        self.scene.selectionChanged.connect(self._update_selection_label)
        self.view.viewChanged.connect(self._update_zoom_label)
        self.undo_stack.cleanChanged.connect(lambda clean: self._update_title())

        layout_ = QtWidgets.QVBoxLayout(self)
        layout_.setContentsMargins(6, 6, 6, 6)
        self.menu_bar = QtWidgets.QMenuBar()
        layout_.addWidget(self.menu_bar)
        layout_.addLayout(self._build_header())
        layout_.addWidget(self.view, 1)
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
        for control in (QtWidgets.QLabel("Rig root"), self.asset_combo, self.rig_combo, self.use_active_button):
            row.addWidget(control, 1 if control is self.asset_combo else 0)
        row.addStretch(1)
        row.addWidget(self.filter_edit)
        self.asset_combo.committed.connect(self._on_asset_picked)
        self.asset_combo.activated.connect(lambda index: self._on_asset_picked(self.asset_combo.itemText(index)))
        self.rig_combo.activated.connect(lambda index: self._load_rig())
        self.use_active_button.clicked.connect(self.use_active_rig)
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
        file_menu = helpmenu.add_menu(bar, "File")
        helpmenu.add_action(file_menu, "Load Template...", self.load_dialog, "Open a template file.").setShortcut(QtGui.QKeySequence("Ctrl+O"))
        self.reload_action = helpmenu.add_action(file_menu, "Reload", self.reload, "Read the template file again. The layout stays as it is.")
        file_menu.addSeparator()
        self.save_layout_action = helpmenu.add_action(file_menu, "Save Layout", self.save_layout,
                                                      "Save node positions, collapse modes and groups beside the template (template.layout.json).")
        self.save_layout_action.setShortcut(QtGui.QKeySequence("Ctrl+S"))
        for text in ("Save Template", "Save Template As..."):
            helpmenu.add_action(file_menu, text, None, "Saving the template arrives with the editing phase.").setEnabled(False)

        edit_menu = helpmenu.add_menu(bar, "Edit")
        self.undo_action = self.undo_stack.createUndoAction(edit_menu, "Undo")
        self.redo_action = self.undo_stack.createRedoAction(edit_menu, "Redo")
        self.undo_action.setShortcut(QtGui.QKeySequence("Ctrl+Z"))
        self.redo_action.setShortcut(QtGui.QKeySequence("Ctrl+Shift+Z"))
        edit_menu.addAction(self.undo_action)
        edit_menu.addAction(self.redo_action)
        edit_menu.addSeparator()
        helpmenu.add_action(edit_menu, "Select All", self.select_all, "Select every node.").setShortcut(QtGui.QKeySequence("Ctrl+A"))
        helpmenu.add_action(edit_menu, "Group Selected...", self.group_selected, "Group the selected nodes under a name. Double-click a group to collapse it.").setShortcut(QtGui.QKeySequence("Ctrl+G"))
        helpmenu.add_action(edit_menu, "Ungroup", self.ungroup, "Dissolve the selected group, or the group of the selected nodes.").setShortcut(QtGui.QKeySequence("Ctrl+Shift+G"))
        helpmenu.add_action(edit_menu, "Rename Group...", self.rename_group, "Give the selected group another name.")
        edit_menu.addSeparator()
        delete_action = helpmenu.add_action(edit_menu, "Delete", None, "Deleting a module or constraint arrives with the editing phase: it has to fix every "
                                            "parent, constraint and mirror that names it.")
        delete_action.setShortcut(QtGui.QKeySequence("Delete"))
        delete_action.setEnabled(False)

        add_menu = helpmenu.add_menu(bar, "Add")
        for title, names in ADD_MENU.items():
            sub = QtWidgets.QMenu(title, add_menu)
            add_menu.addMenu(sub)
            for name in names:
                helpmenu.add_action(sub, name, None, EDITING_LATER).setEnabled(False)

        view_menu = helpmenu.add_menu(bar, "View")
        helpmenu.add_action(view_menu, "Frame Selected or All (F)", lambda: self.view.frame(True), "Frame the selection, or everything when nothing is selected.")
        view_menu.addSeparator()
        helpmenu.add_action(view_menu, "Auto Layout", self.scene.auto_layout, "Place every node by parent depth, left to right.")
        mode_menu = QtWidgets.QMenu("Collapse", view_menu)
        view_menu.addMenu(mode_menu)
        for mode in layout.MODES:
            helpmenu.add_action(mode_menu, f"{mode.capitalize()}: selected", lambda mode=mode: self.set_mode_selected(mode),
                                {"minimal": "Title bar only.", "partial": "The plugs and sockets the template connects.", "full": "Those and the module's arguments."}[mode])
        mode_menu.addSeparator()
        for mode in layout.MODES:
            helpmenu.add_action(mode_menu, f"{mode.capitalize()}: all", lambda mode=mode: self.scene.set_default_mode(mode), f"Every node {mode}.")
        view_menu.addSeparator()
        self.implicit_action = helpmenu.add_action(view_menu, "Show Implicit Parents", lambda: self.scene.set_edge_options(show_implicit=self.implicit_action.isChecked()),
                                                   "Draw the default parent: a plug the template does not list attaches to layout_00_M_MOD.end.", checkable=True)
        self.constraint_edges_action = helpmenu.add_action(view_menu, "Show All Constraint Edges", lambda: self.scene.set_edge_options(
            show_constraint_edges=self.constraint_edges_action.isChecked()), "Draw every driver edge. Otherwise only those of the selected constraint or module.", checkable=True)
        self.navigator_action = helpmenu.add_action(view_menu, "Show Navigator", lambda: self.navigator.setVisible(self.navigator_action.isChecked()),
                                                    "The overview in the bottom right corner.", checkable=True)
        self.navigator_action.setChecked(True)

        validate_menu = helpmenu.add_menu(bar, "Validate")
        helpmenu.add_action(validate_menu, "Check Template", self.check_template, "Check the names, references and parent loops that can be found from the file alone.")
        helpmenu.add_action(validate_menu, "Check With RigModules", None, "Runs RigModules' own validation. Arrives with the schema command.").setEnabled(False)

        help_menu = helpmenu.add_help_menu(bar, [helpmenu.HelpLink("Rig Templates", helpmenu.rigmodules_doc("templates.md")),
                                                 helpmenu.HelpLink("Modules", helpmenu.rigmodules_doc("modules.md"))])
        help_menu.addSeparator()
        helpmenu.add_action(help_menu, "Navigation Controls", lambda: widgets.show_text_dialog(self, "Navigation Controls", graph_view.NAVIGATION_HELP),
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

    # ---- files -----------------------------------------------------------------------------

    def load_dialog(self) -> None:
        path = self.prompter().ask_file("Load Rig Template", TEMPLATE_FILTER, False, os.path.dirname(self.path))
        if path:
            self.load_path(path)

    def reload(self) -> None:
        if self.path:
            self.load_path(self.path, keep_layout=True)

    def load_path(self, path: str, keep_layout: bool = False) -> bool:
        """Shows the template at `path` with its saved layout (or an automatic one). False, with the reason on the status line, when the
        file cannot be read as a template."""
        try:
            with open(path, encoding="utf-8") as stream:
                template = json.load(stream)
        except (OSError, ValueError) as error:
            self._say(f"Could not read {path}: {error}")
            return False
        if not isinstance(template, dict):
            self._say(f"{path} is not a rig template.")
            return False
        state = self.scene.current_state() if keep_layout and self.path == path else layout.load_state(path)
        self.path, self.template = path, template
        graph = rig_graph.build_graph(template)
        self.scene.load(graph, state)
        self.undo_stack.clear()
        self.undo_stack.setClean()
        self.filter_edit.clear()
        self._say("")
        self._refresh_status()
        self.view.frame(False)
        self._frame_on_show = not self.isVisible()
        return True

    def save_layout(self) -> None:
        if not self.path:
            self._say("Load a template first.")
            return
        saved = layout.save_state(self.path, self.scene.current_state())
        self.undo_stack.setClean()
        self._say(f"Saved {os.path.basename(saved)}")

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

    def group_selected(self) -> None:
        if len(self.scene.selected_node_ids()) < 2:
            self._say("Select two or more nodes to group.")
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
            names = [group.name for group in self.scene.state.groups if set(group.members) & set(self.scene.selected_node_ids())]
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
            QtCore.QTimer.singleShot(0, lambda: self.view.frame(False))


def show_window() -> QtWidgets.QWidget:
    """Opens the Rig Template Editor as a floating window over Maya's (it is not dockable: the graph is large and wide), on the active
    rig's template when there is one."""
    import bmaya.maya.rigtemplate   # here, so the window's tests need no Maya

    window = RigTemplateEditorWindow(bmaya.maya.rigtemplate.make_source(), parent=host.parent_window())
    shown = host.show(window, object_name=OBJECT_NAME, dock=False)
    if window.source.active_rig() is not None:
        window.use_active_rig()
    return shown
