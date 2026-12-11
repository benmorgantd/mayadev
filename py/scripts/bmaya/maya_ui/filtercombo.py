"""A combo box you can type in to filter its list: the one searchable combo of the editors.

Typing shows a popup of the items that have every word typed (bmaya.core.textfilter), best fit first; Enter or a click
takes one, and so does Tab: it takes the first item of the list and keeps focus here, so Tab then Enter (which the owner
connects to its Add) adds it, and a second Tab moves on. Tab with nothing typed or nothing matching only moves focus. Enter
with the popup closed is used up by the combo (`returnPressed`), so a dialog's default button is not pressed by it. The arrow opens the whole list. By default the text may be anything (an id the list lacks can be typed, as in
the New Solver dialog); allow_free_text=False makes the combo take only an item, and `value()` is "" for text that is not
one. The popup is themed by bmaya.maya_ui.theme like every other widget.

It is a QComboBox, so addItems, clear, currentText, setCurrentIndex(-1) and clearEditText work as on any combo."""

from __future__ import annotations

from collections.abc import Iterable

from PySide6 import QtCore, QtWidgets

import bmaya.core.textfilter
from bmaya.maya_ui import theme


class _FilterModel(QtCore.QSortFilterProxyModel):
    """The combo's items with only those that match the typed text, best fit first."""

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self.text = ""
        self.setSortRole(QtCore.Qt.ItemDataRole.DisplayRole)

    def set_text(self, text: str) -> None:
        self.text = text
        self.invalidate()
        self.sort(0 if bmaya.core.textfilter.tokens(text) else -1)

    def filterAcceptsRow(self, row: int, parent: QtCore.QModelIndex) -> bool:
        index = self.sourceModel().index(row, 0, parent)
        return bmaya.core.textfilter.matches(str(index.data() or ""), self.text)

    def lessThan(self, left: QtCore.QModelIndex, right: QtCore.QModelIndex) -> bool:
        ranks = (bmaya.core.textfilter.rank(str(index.data() or ""), self.text) for index in (left, right))
        first, second = ranks
        return first < second if first != second else left.row() < right.row()


class FilterCombo(QtWidgets.QComboBox):
    """An editable combo whose popup filters as you type. `committed(text)` is sent when the user takes an item or presses
    Enter, not for every key."""

    committed = QtCore.Signal(str)

    def __init__(self, items: Iterable[str] = (), parent: QtWidgets.QWidget | None = None, allow_free_text: bool = True) -> None:
        super().__init__(parent)
        self.allow_free_text = allow_free_text
        self.setEditable(True)
        self.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        # Without this the combo is as wide as its longest item, and a row of them makes the dialog hundreds of pixels wider than it needs.
        self.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(16)
        self.addItems(list(items))
        self.setCurrentIndex(-1)
        self.filter_model = _FilterModel(self)
        self.filter_model.setSourceModel(self.model())
        completer = QtWidgets.QCompleter(self.filter_model, self)
        completer.setCompletionMode(QtWidgets.QCompleter.CompletionMode.UnfilteredPopupCompletion)
        completer.setCaseSensitivity(QtCore.Qt.CaseSensitivity.CaseInsensitive)
        self.setCompleter(completer)
        theme.apply(completer.popup())
        self.lineEdit().textEdited.connect(self._on_text_edited)
        self.lineEdit().returnPressed.connect(self._on_return)
        completer.activated[str].connect(self._on_activated)
        # Qt moves focus on Tab inside QWidget.event, before keyPressEvent, so the key is only seen by a filter on the line edit
        # While the popup is open it holds the keyboard and the completer handles its Tab itself (no focus change, nothing taken), so
        # the popup is watched too. The completer's widget is the combo, so the combo is watched as well.
        self.lineEdit().installEventFilter(self)
        self.installEventFilter(self)
        completer.popup().installEventFilter(self)

    def items(self) -> list[str]:
        return [self.itemText(index) for index in range(self.count())]

    def matching_items(self) -> list[str]:
        """What the popup lists for the text now, in its order."""
        model = self.filter_model
        return [str(model.index(row, 0).data()) for row in range(model.rowCount())]

    def set_items(self, items: Iterable[str]) -> None:
        """Replaces the list and clears the text."""
        self.clear()
        self.addItems(list(items))
        self.setCurrentIndex(-1)
        self.clearEditText()
        self.filter_model.set_text("")

    def value(self) -> str:
        """The text, stripped. With allow_free_text off, "" unless it is an item (the item's own spelling is returned)."""
        text = self.currentText().strip()
        if self.allow_free_text:
            return text
        index = bmaya.core.textfilter.first_exact(self.items(), text)
        return self.itemText(index) if index >= 0 else ""

    def set_value(self, text: str) -> None:
        self.setCurrentText(text)
        self.filter_model.set_text("")

    def clear_value(self) -> None:
        self.setCurrentIndex(-1)
        self.clearEditText()
        self.filter_model.set_text("")

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        """Tab with a filter typed takes the first match and is used up, so focus stays; with nothing to take, and for Shift+Tab, it
        moves focus as usual. Enter with the popup closed emits returnPressed and is used up, so a dialog's default button is not pressed."""
        if watched in (self, self.lineEdit(), self.completer().popup()) and event.type() == QtCore.QEvent.Type.KeyPress:
            key = event.key()
            if key == QtCore.Qt.Key.Key_Tab and not event.modifiers() & ~QtCore.Qt.KeyboardModifier.KeypadModifier:
                if self._take_first_match():
                    return True
            elif watched is self.lineEdit() and key in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter) and not self.completer().popup().isVisible():
                self.lineEdit().returnPressed.emit()
                return True
        return super().eventFilter(watched, event)

    def _take_first_match(self) -> bool:
        if not bmaya.core.textfilter.tokens(self.filter_model.text) or not self.filter_model.rowCount():
            return False
        text = self.filter_model.index(0, 0).data()
        self.completer().popup().hide()
        self._on_activated(str(text))
        return True

    def _on_text_edited(self, text: str) -> None:
        self.filter_model.set_text(text)

    def _on_activated(self, text: str) -> None:
        index = self.findText(text, QtCore.Qt.MatchFlag.MatchExactly)
        if index >= 0:
            self.setCurrentIndex(index)
        self.setCurrentText(text)
        self.filter_model.set_text("")
        self.committed.emit(text)

    def _on_return(self) -> None:
        text = self.value()
        if text:
            self.committed.emit(text)
