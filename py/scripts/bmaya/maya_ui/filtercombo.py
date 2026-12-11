"""A combo box you can type in to filter its list: the one searchable combo of the editors.

Typing shows a popup of the items that have every word typed (bmaya.core.textfilter), best fit first; Enter or a click
takes one. The arrow opens the whole list. By default the text may be anything (an id the list lacks can be typed, as in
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

    def _on_text_edited(self, text: str) -> None:
        self.filter_model.set_text(text)

    def _on_activated(self, text: str) -> None:
        self.setCurrentText(text)
        self.filter_model.set_text("")
        self.committed.emit(text)

    def _on_return(self) -> None:
        text = self.value()
        if text:
            self.committed.emit(text)
