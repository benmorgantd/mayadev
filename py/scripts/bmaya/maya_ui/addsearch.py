"""The searchable Add popup of the Rig Template Editor: Tab in the graph opens it at the cursor.

A search field (focused) over one list of every Add entry with its category. The typed words filter the list the way the combo
boxes do (bmaya.core.textfilter: every word, any order, ignoring case, over the name and its category), best fit first, the top
match highlighted. Up and Down move the highlight, Enter or a click takes it, Escape or a click outside closes. The entries are
the actions of the Add menu, so the list is whatever the plugin's schema gave that menu."""

from __future__ import annotations

from collections.abc import Iterable

from PySide6 import QtCore, QtGui, QtWidgets

import bmaya.core.textfilter
from bmaya.maya_ui import theme

ENTRY_ROLE = QtCore.Qt.ItemDataRole.UserRole


def entries_of(menu: QtWidgets.QMenu) -> list[tuple[str, str, QtGui.QAction]]:
    """(category, name, action) for every action of an Add menu: a submenu's title is the category of its actions, and an action
    of the menu itself (Comment) is its own category."""
    found: list[tuple[str, str, QtGui.QAction]] = []
    for action in menu.actions():
        if action.isSeparator():
            continue
        if action.menu() is not None:
            found.extend((action.menu().title(), sub.text(), sub) for sub in action.menu().actions() if not sub.isSeparator())
        else:
            found.append(("Comments", action.text(), action))
    return found


class AddSearch(QtWidgets.QDialog):
    """The popup. `exec()` blocks like a menu; afterwards `chosen` is the action to trigger, or None."""

    def __init__(self, entries: Iterable[tuple[str, str, QtGui.QAction]], parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent, QtCore.Qt.WindowType.Popup)
        self.entries = list(entries)
        self.chosen: QtGui.QAction | None = None
        self.field = QtWidgets.QLineEdit(self)
        self.field.setPlaceholderText("Search to add...")
        self.field.setClearButtonEnabled(True)
        self.results = QtWidgets.QListWidget(self)
        self.results.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.results.setMinimumWidth(260)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.field)
        layout.addWidget(self.results)
        theme.apply(self)
        self.field.textChanged.connect(self.refresh)
        self.field.installEventFilter(self)
        self.results.itemClicked.connect(self._take_item)
        self.setFocusProxy(self.field)
        self.refresh("")

    def shown_names(self) -> list[str]:
        """What the list shows now, in order, as "Name (Category)"."""
        return [self.results.item(row).text() for row in range(self.results.count())]

    def refresh(self, text: str = "") -> None:
        """Lists the entries that have every typed word in their name or category, best fit of the name first, and highlights the first."""
        found = [entry for entry in self.entries if bmaya.core.textfilter.matches(f"{entry[1]} {entry[0]}", text)]
        found.sort(key=lambda entry: bmaya.core.textfilter.rank(entry[1], text))
        self.results.clear()
        for category, name, action in found:
            item = QtWidgets.QListWidgetItem(f"{name}  ({category})", self.results)
            item.setData(ENTRY_ROLE, action)
            item.setToolTip(action.statusTip())
        if found:
            self.results.setCurrentRow(0)

    def take_current(self) -> None:
        item = self.results.currentItem()
        if item is not None:
            self._take_item(item)

    def _take_item(self, item: QtWidgets.QListWidgetItem) -> None:
        self.chosen = item.data(ENTRY_ROLE)
        self.accept()

    def _move(self, step: int) -> None:
        count = self.results.count()
        if count:
            self.results.setCurrentRow(max(0, min(count - 1, self.results.currentRow() + step)))

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if watched is self.field and event.type() == QtCore.QEvent.Type.KeyPress:
            key = event.key()
            if key == QtCore.Qt.Key.Key_Down:
                self._move(1)
                return True
            if key == QtCore.Qt.Key.Key_Up:
                self._move(-1)
                return True
            if key in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
                self.take_current()
                return True
            if key == QtCore.Qt.Key.Key_Escape:
                self.reject()
                return True
            if key == QtCore.Qt.Key.Key_Tab:
                if self.results.count() == 1:
                    self.take_current()   # one item left shown: Tab chooses it, as Enter does
                return True   # Tab opened this popup: it does not move the focus out of it
        return super().eventFilter(watched, event)

    def show_at(self, global_point: QtCore.QPoint) -> None:
        """Opens at the cursor, the search field focused."""
        self.adjustSize()
        self.move(global_point)
        self.field.setFocus()
        self.exec()
