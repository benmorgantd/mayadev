"""The Add Driver picker: a dialog that lists the drivers a rig control may be given, one section per rig and one tree per side
(Right, Center, Left) inside it, with one search row for all of them (RigModules
design/control-constraints-mayadev-proposal.md, second pass).

Qt only. What the entries are and which ones match is bmaya.core.driver_catalog's, what a add does is the session's
(driver_catalog and add_drivers). The dialog holds the control it was opened for: the viewport selection moves while it is open.
Every rebuild of the trees runs from a zero-delay or debounce timer, never inside a widget's own signal (the slider-release crash).
"""

from __future__ import annotations

import dataclasses

from PySide6 import QtCore, QtGui, QtWidgets

import bmaya.core.driver_catalog
import bmaya.core.log
import bmaya.core.nodenames
import bmaya.maya.rigpanel
from bmaya.maya_ui import theme
from bmaya.maya_ui.widgets import CollapsibleSection

SIDE_COLORS = {"Right": "#c0504d", "Center": "#c9a227", "Left": "#3b78c4"}   # a side with no coloured control shows its usual colour
ID_ROLE = QtCore.Qt.ItemDataRole.UserRole
MODULE_ROLE = QtCore.Qt.ItemDataRole.UserRole + 1
SEARCH_DELAY_MS = 120
SWATCH_SIZE = 12
RECENTS_LIMIT = 12
DEFAULT_SIZE = (780, 540)
MIN_ROW_HEIGHT = 20
ORGANIZATION = "bmaya"
APPLICATION = "DriverPicker"
SEARCH_HINT = "Search: arm L wrist, ribbon spine, socket..."


def _as_list(value: object) -> list[str]:
    """A QSettings list value: a list, a single string (one-item lists are stored as a string), or nothing."""
    if isinstance(value, str):
        return [value] if value else []
    return [str(item) for item in value] if isinstance(value, (list, tuple)) else []


def _swatch(color: tuple[float, float, float] | str, faded: bool = False) -> QtGui.QIcon:
    qcolor = QtGui.QColor(color) if isinstance(color, str) else QtGui.QColor.fromRgbF(*color)
    qcolor.setAlphaF(0.4 if faded else 1.0)
    pixmap = QtGui.QPixmap(SWATCH_SIZE, SWATCH_SIZE)
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    painter.setBrush(qcolor)
    painter.setPen(QtGui.QPen(QtGui.QColor(theme.DARK.border_strong), 1))
    painter.drawRoundedRect(1, 1, SWATCH_SIZE - 2, SWATCH_SIZE - 2, 2, 2)
    painter.end()
    return QtGui.QIcon(pixmap)


class DriverPicker(QtWidgets.QDialog):
    """The picker for one control. `settings` holds the window size, the side and box states and the recent drivers: pass an ini-file
    QSettings to keep a test off the registry."""

    def __init__(self, session: bmaya.maya.rigpanel.RigPanelSession, control: str,
                 parent: QtWidgets.QWidget | None = None, settings: QtCore.QSettings | None = None) -> None:
        super().__init__(parent)
        theme.apply(self)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(f"Add Driver: {bmaya.core.nodenames.leaf_name(control)}")
        self.setMinimumSize(520, 320)
        self.session = session
        self.control = control
        self.settings = settings if settings is not None else QtCore.QSettings(ORGANIZATION, APPLICATION)
        self.catalog = self._read_catalog()
        self.entries = list(self.catalog.entries)
        self.recents = _as_list(self.settings.value("recents", []))
        self.trees: dict[tuple[str, str], QtWidgets.QTreeWidget] = {}
        self.columns: dict[tuple[str, str], QtWidgets.QWidget] = {}
        self.sections: dict[str, CollapsibleSection] = {}
        self.suggested_buttons: list[QtWidgets.QPushButton] = []
        self.visible_ids: list[str] = []
        self._expanded: set[tuple[str, str, str]] = set()
        self._auto_collapsed: set[str] = set()
        self._rebuilding = False
        self._notice: tuple[str, bool] | None = None   # what the status line says about the last action
        self._colors = self._side_colors()

        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(SEARCH_DELAY_MS)
        self._timer.timeout.connect(self.rebuild)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(self._build_search_row())
        layout.addLayout(self._build_options_row())
        self.suggested_layout = QtWidgets.QHBoxLayout()
        self.suggested_label = QtWidgets.QLabel("Suggested:")
        self.suggested_label.setToolTip("The drivers the mirror control has (mirrored), the ones you used last, and the root, COG, chest and head")
        self.suggested_layout.addWidget(self.suggested_label)
        self.suggested_layout.addStretch(1)
        layout.addLayout(self.suggested_layout)
        layout.addWidget(self._build_body(), 1)
        layout.addLayout(self._build_footer())

        self._restore_settings()
        geometry = self.settings.value("geometry")
        if geometry is None or not self.restoreGeometry(geometry):
            self.resize(*DEFAULT_SIZE)
        self.rebuild()

    # ---- building the widgets

    def _read_catalog(self) -> bmaya.maya.rigpanel.DriverCatalog:
        try:
            return self.session.driver_catalog(self.control)
        except RuntimeError as error:
            bmaya.core.log.error(str(error))
            return bmaya.maya.rigpanel.DriverCatalog(self.control, (), (), "")

    def _side_colors(self) -> dict[str, str]:
        """The colour of each side's column band: the first coloured control of that side, else the usual colour."""
        colors = dict(SIDE_COLORS)
        found: set[str] = set()
        for entry in self.entries:
            if entry.color is not None and entry.side not in found:
                found.add(entry.side)
                colors[entry.side] = QtGui.QColor.fromRgbF(*entry.color).name()
        return colors

    def _build_search_row(self) -> QtWidgets.QHBoxLayout:
        row = QtWidgets.QHBoxLayout()
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText(SEARCH_HINT)
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip("Every word must match the rig, module, type, side, usage or name. A word of one or two letters "
                               "must start a word, so L is the left side and not every name with an l in it.")
        self.search.textChanged.connect(self._queue_rebuild)
        self.search.returnPressed.connect(self._on_search_enter)
        self.search.installEventFilter(self)
        row.addWidget(self.search, 1)
        self.side_buttons: dict[str, QtWidgets.QPushButton] = {}
        for side in bmaya.core.driver_catalog.SIDES:
            button = QtWidgets.QPushButton(side[0])
            button.setCheckable(True)
            button.setChecked(True)
            button.setFixedWidth(28)
            button.setToolTip(f"Show or hide the {side} column")
            button.toggled.connect(self._queue_rebuild)
            self.side_buttons[side] = button
            row.addWidget(button)
        self.type_button = QtWidgets.QToolButton()
        self.type_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.type_button.setToolTip("Show only these module types. None checked shows every type.")
        self.type_menu = QtWidgets.QMenu(self.type_button)
        self.type_actions: dict[str, QtGui.QAction] = {}
        for module_type in sorted({entry.module_type for entry in self.entries if entry.module_type}):
            action = QtGui.QAction(module_type, self.type_menu)   # built explicitly: addAction(text) dies in a GUI Maya
            action.setCheckable(True)
            action.toggled.connect(self._on_type_toggled)
            self.type_menu.addAction(action)
            self.type_actions[module_type] = action
        self.type_button.setMenu(self.type_menu)
        self.type_button.setText("Type")
        row.addWidget(self.type_button)
        return row

    def _build_options_row(self) -> QtWidgets.QHBoxLayout:
        row = QtWidgets.QHBoxLayout()
        self.noise_box = QtWidgets.QCheckBox("Hide index/bind")
        self.noise_box.setChecked(True)
        self.noise_box.setToolTip("Every module lists index_N and bind_N entries, and they are rarely a driver")
        self.noise_box.toggled.connect(self._queue_rebuild)
        self.sockets_box = QtWidgets.QCheckBox("Sockets")
        self.sockets_box.setChecked(True)
        self.sockets_box.setToolTip("Show the modules' sockets (start, end...) as well as their controls")
        self.sockets_box.toggled.connect(self._queue_rebuild)
        self.expand_button = QtWidgets.QPushButton("Expand")
        self.expand_button.clicked.connect(lambda checked=False: self._expand_all(True))
        self.collapse_button = QtWidgets.QPushButton("Collapse")
        self.collapse_button.clicked.connect(lambda checked=False: self._expand_all(False))
        for widget in (self.noise_box, self.sockets_box):
            row.addWidget(widget)
        row.addStretch(1)
        row.addWidget(self.expand_button)
        row.addWidget(self.collapse_button)
        return row

    def _build_body(self) -> QtWidgets.QScrollArea:
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        contents = QtWidgets.QWidget()
        self.scroll.setWidget(contents)
        self.body_layout = QtWidgets.QVBoxLayout(contents)
        self.empty_label = QtWidgets.QLabel("There are no drivers this control may take.")
        self.empty_label.setVisible(not self.entries)
        self.body_layout.addWidget(self.empty_label)
        for rig in dict.fromkeys(entry.rig for entry in self.entries):
            section = CollapsibleSection(rig)
            row = QtWidgets.QHBoxLayout()
            for side in bmaya.core.driver_catalog.SIDES:
                column = self._build_column(rig, side)
                row.addWidget(column, 1)
            section.content_layout.addLayout(row)
            self.sections[rig] = section
            self.body_layout.addWidget(section)
        self.body_layout.addStretch(1)
        return self.scroll

    def _build_column(self, rig: str, side: str) -> QtWidgets.QWidget:
        column = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        band = QtWidgets.QLabel(side)
        band.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        band.setStyleSheet(f"background-color: {self._colors[side]}; color: #ffffff; padding: 2px 6px; border-radius: 2px;")
        tree = QtWidgets.QTreeWidget()
        tree.setHeaderHidden(True)
        tree.setUniformRowHeights(True)
        tree.setIndentation(14)
        tree.setIconSize(QtCore.QSize(SWATCH_SIZE, SWATCH_SIZE))
        tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        tree.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        tree.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)   # the dialog's scroll bar scrolls them all
        tree.setProperty("rig", rig)
        tree.setProperty("side", side)
        tree.itemActivated.connect(self._on_item_activated)
        tree.itemSelectionChanged.connect(self._on_selection_changed)
        tree.itemExpanded.connect(lambda item: self._on_expansion(item, True))
        tree.itemCollapsed.connect(lambda item: self._on_expansion(item, False))
        layout.addWidget(band)
        layout.addWidget(tree)
        self.trees[(rig, side)] = tree
        self.columns[(rig, side)] = column
        return column

    def _build_footer(self) -> QtWidgets.QHBoxLayout:
        row = QtWidgets.QHBoxLayout()
        self.status_label = QtWidgets.QLabel()
        self.mirror_box = QtWidgets.QCheckBox("Add to mirror too")
        self.mirror_box.setEnabled(bool(self.catalog.mirror_control))
        self.mirror_box.setToolTip(f"Also give {bmaya.core.nodenames.leaf_name(self.catalog.mirror_control)} the mirrored drivers, when it "
                                   "has a constraint and may take them" if self.catalog.mirror_control
                                   else "This control has no mirror control")
        self.selection_button = QtWidgets.QPushButton("Add from selection")
        self.selection_button.setToolTip("Add the controls selected in the viewport as drivers")
        self.selection_button.clicked.connect(lambda checked=False: self.add_from_selection())
        self.add_button = QtWidgets.QPushButton("Add")
        self.add_button.setDefault(True)
        self.add_button.clicked.connect(lambda checked=False: self.add_ids(self.selected_ids()))
        self.close_button = QtWidgets.QPushButton("Close")
        self.close_button.clicked.connect(self.close)
        row.addWidget(self.status_label, 1)
        row.addWidget(self.mirror_box)
        row.addWidget(self.selection_button)
        row.addWidget(self.add_button)
        row.addWidget(self.close_button)
        return row

    # ---- the query, and filling the trees

    def query(self) -> bmaya.core.driver_catalog.Query:
        return bmaya.core.driver_catalog.Query(
            text=self.search.text(),
            sides=frozenset(side for side, button in self.side_buttons.items() if button.isChecked()),
            module_types=frozenset(name for name, action in self.type_actions.items() if action.isChecked()),
            show_sockets=self.sockets_box.isChecked(),
            hide_noise=self.noise_box.isChecked(),
        )

    def _queue_rebuild(self, *args) -> None:
        self._notice = None
        self._timer.start()

    def _on_type_toggled(self, checked: bool) -> None:
        count = sum(action.isChecked() for action in self.type_actions.values())
        self.type_button.setText(f"Type ({count})" if count else "Type")
        self._queue_rebuild()

    def rebuild(self) -> None:
        """Fills every tree from the entries and the query. Call it from a timer, not from a widget's own signal."""
        query = self.query()
        groups = bmaya.core.driver_catalog.group_entries(self.entries, query)
        self._rebuilding = True
        try:
            self.visible_ids = []
            for group in groups:
                section = self.sections[group.rig]
                section.header.setText(f"{group.rig}      {group.shown} of {group.total}")
                for side in bmaya.core.driver_catalog.SIDES:
                    modules = group.sides[side]
                    self._fill(self.trees[(group.rig, side)], group.rig, side, modules, query)
                    self.columns[(group.rig, side)].setVisible(bool(modules))
                self._sync_section(section, group, query)
            self._fill_suggested()
        finally:
            self._rebuilding = False
        for tree in self.trees.values():
            self._fit(tree)
        self._update_footer()

    def _sync_section(self, section: CollapsibleSection, group: bmaya.core.driver_catalog.RigGroup, query: bmaya.core.driver_catalog.Query) -> None:
        """While searching, a rig with no match folds. When the search ends, the rigs it folded open again."""
        if query.is_searching and group.shown == 0:
            if section.is_expanded:
                self._auto_collapsed.add(group.rig)
                section.set_expanded(False)
        elif group.rig in self._auto_collapsed:
            self._auto_collapsed.discard(group.rig)
            section.set_expanded(True)

    def _fill(self, tree: QtWidgets.QTreeWidget, rig: str, side: str,
              modules: tuple[bmaya.core.driver_catalog.ModuleGroup, ...], query: bmaya.core.driver_catalog.Query) -> None:
        tree.clear()
        searching = query.is_searching
        for module in modules:
            label = bmaya.core.driver_catalog.module_label(module.module)
            top = QtWidgets.QTreeWidgetItem([f"{label}   {module.module_type}" if module.module_type else label])
            top.setData(0, MODULE_ROLE, module.module)
            top.setFlags(top.flags() & ~QtCore.Qt.ItemFlag.ItemIsSelectable)
            tree.addTopLevelItem(top)
            for entry in module.entries:
                top.addChild(self._entry_item(entry))
                if not entry.driven:
                    self.visible_ids.append(entry.id)
            top.setExpanded(searching or (rig, side, module.module) in self._expanded)

    def _entry_item(self, entry: bmaya.core.driver_catalog.DriverEntry) -> QtWidgets.QTreeWidgetItem:
        is_socket = entry.kind == bmaya.core.driver_catalog.KIND_SOCKET
        item = QtWidgets.QTreeWidgetItem([entry.name])
        item.setData(0, ID_ROLE, entry.id)
        color = entry.color if entry.color is not None else self._colors[entry.side]
        item.setIcon(0, _swatch(color, faded=is_socket))
        tip = entry.id + ("  (a socket)" if is_socket else "") + ("  (already a driver)" if entry.driven else "")
        item.setToolTip(0, tip)
        if is_socket:
            item.setForeground(0, QtGui.QBrush(QtGui.QColor(theme.DARK.text_muted)))
        if entry.driven:
            item.setText(0, f"{entry.name}  ✓")
            item.setFlags(item.flags() & ~(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled))
        return item

    def _fit(self, tree: QtWidgets.QTreeWidget) -> None:
        """Sizes the tree to its visible rows, so the dialog has one scroll bar and not one inside each tree."""
        rows = 0
        for index in range(tree.topLevelItemCount()):
            top = tree.topLevelItem(index)
            rows += 1 + (top.childCount() if top.isExpanded() else 0)
        height = tree.sizeHintForRow(0) if tree.topLevelItemCount() else 0
        tree.setFixedHeight(max(rows, 1) * max(height, MIN_ROW_HEIGHT) + 6)

    def _on_expansion(self, item: QtWidgets.QTreeWidgetItem, expanded: bool) -> None:
        tree = item.treeWidget()
        if not self._rebuilding and not self.query().is_searching:
            key = (tree.property("rig"), tree.property("side"), item.data(0, MODULE_ROLE))
            (self._expanded.add if expanded else self._expanded.discard)(key)
        self._fit(tree)

    def _expand_all(self, expanded: bool) -> None:
        for tree in self.trees.values():
            if expanded:
                tree.expandAll()
            else:
                tree.collapseAll()

    def _fill_suggested(self) -> None:
        for button in self.suggested_buttons:
            self.suggested_layout.removeWidget(button)
            button.deleteLater()
        self.suggested_buttons = []
        suggested = bmaya.core.driver_catalog.suggest(self.entries, self.catalog.mirrored_ids, self.recents)
        self.suggested_label.setVisible(bool(suggested))
        for entry in suggested:
            button = QtWidgets.QPushButton(entry.name)
            button.setToolTip(entry.id)
            button.setIcon(_swatch(entry.color if entry.color is not None else self._colors[entry.side]))
            button.clicked.connect(lambda checked=False, id=entry.id: self.add_ids([id]))
            self.suggested_layout.insertWidget(self.suggested_layout.count() - 1, button)
            self.suggested_buttons.append(button)

    # ---- picking and adding

    def selected_ids(self) -> list[str]:
        ids = []
        for tree in self.trees.values():
            for item in tree.selectedItems():
                driver_id = item.data(0, ID_ROLE)
                if driver_id and driver_id not in ids:
                    ids.append(driver_id)
        return ids

    def _update_footer(self) -> None:
        selected = len(self.selected_ids())
        self.add_button.setText(f"Add {selected}" if selected else "Add")
        self.add_button.setEnabled(selected > 0)
        if self._notice is not None:
            self._show_status(*self._notice)
            return
        shown = len(self.visible_ids)
        rigs = len(self.sections)
        self._show_status(f"{shown} shown, {selected} selected, {rigs} rig{'s' if rigs != 1 else ''}", False)

    def set_status(self, text: str, error: bool = False) -> None:
        """Says something about the last action. It stays until the search or the selection changes, and the counts come back."""
        self._notice = (text, error)
        self._show_status(text, error)

    def _show_status(self, text: str, error: bool) -> None:
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color: {theme.DARK.error};" if error else "")

    def _on_selection_changed(self) -> None:
        if not self._rebuilding:
            self._notice = None
        self._update_footer()

    def _on_item_activated(self, item: QtWidgets.QTreeWidgetItem, column: int = 0) -> None:
        driver_id = item.data(0, ID_ROLE)
        if driver_id:
            self.add_ids([driver_id])
            return
        item.setExpanded(not item.isExpanded())

    def _on_search_enter(self) -> None:
        """Enter in the search adds the one entry that is left."""
        if len(self.visible_ids) == 1:
            self.add_ids(list(self.visible_ids))

    def add_from_selection(self) -> None:
        ids = bmaya.core.driver_catalog.ids_for_nodes(self.entries, self.session.selected_controls())
        if not ids:
            self.set_status("None of the selected controls can be a driver of this control.", error=True)
            return
        self.add_ids(ids)

    def add_ids(self, driver_ids: list[str]) -> None:
        """Adds the drivers to the control (one undo), marks them as drivers and remembers them. A refusal goes to the log and the status."""
        if not driver_ids:
            return
        mirror = self.mirror_box.isEnabled() and self.mirror_box.isChecked()
        try:
            skipped = self.session.add_drivers(self.control, list(driver_ids), mirror=mirror)
        except RuntimeError as error:
            bmaya.core.log.error(str(error))
            self.set_status(str(error), error=True)
            return
        for skip in skipped:
            bmaya.core.log.warning(skip)
        added = set(driver_ids)
        self.entries = [dataclasses.replace(entry, driven=True) if entry.id in added else entry for entry in self.entries]
        self.recents = [*driver_ids[::-1], *(driver for driver in self.recents if driver not in added)][:RECENTS_LIMIT]
        self.rebuild_later()
        text = f"Added {len(driver_ids)} driver{'s' if len(driver_ids) != 1 else ''}."
        self.set_status(f"{text} Mirror: {' '.join(skipped)}" if skipped else text, error=bool(skipped))

    def rebuild_later(self) -> None:
        """Rebuilds once the signal that asked for it has returned."""
        QtCore.QTimer.singleShot(0, self.rebuild)

    # ---- keys and settings

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if watched is self.search and event.type() == QtCore.QEvent.Type.KeyPress and event.key() == QtCore.Qt.Key.Key_Down:
            self._focus_first_tree()
            return True
        return super().eventFilter(watched, event)

    def _focus_first_tree(self) -> None:
        for tree in self.trees.values():
            if tree.isVisibleTo(self) and tree.topLevelItemCount():
                tree.setFocus()
                first = tree.topLevelItem(0)
                target = first.child(0) if first.isExpanded() and first.childCount() else first
                tree.setCurrentItem(target)
                return

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.matches(QtGui.QKeySequence.StandardKey.Find):
            self.search.setFocus()
            self.search.selectAll()
        elif event.key() == QtCore.Qt.Key.Key_Escape and self.search.text():
            self.search.clear()   # Escape clears the search first, and closes the dialog the second time
        else:
            super().keyPressEvent(event)

    def _restore_settings(self) -> None:
        sides = self.settings.value("sides")
        if sides is not None:
            checked = set(_as_list(sides))
            for side, button in self.side_buttons.items():
                button.setChecked(side in checked)
        self.noise_box.setChecked(str(self.settings.value("hide_noise", "true")).lower() == "true")
        self.sockets_box.setChecked(str(self.settings.value("sockets", "true")).lower() == "true")

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("sides", [side for side, button in self.side_buttons.items() if button.isChecked()] or [""])
        self.settings.setValue("hide_noise", self.noise_box.isChecked())
        self.settings.setValue("sockets", self.sockets_box.isChecked())
        self.settings.setValue("recents", self.recents)
        self.settings.sync()
        super().closeEvent(event)
