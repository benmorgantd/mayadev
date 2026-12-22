"""Widgets of the Asset Editor, each over a plain list or value so another window can use them (RigModules
design/asset-editor.md, D61): AssetPicker, OwnerCombo and MixedFieldForm. Qt only, no Maya. The file tiles are in filetiles.py.

They hold no asset logic. The editor window binds them to an AssetEditorSession.
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from bmaya.core.fieldset import FieldSpec, FieldState

ICON_SIZE = 32   # the Save and Load buttons of the Shapes tab show only an icon, so it fills the button
MIN_FIELD_CHARS = 12   # a drop-down in a form shows this many characters at least
MIN_FIELD_WIDTH = 90   # and a number field this many pixels


class AssetPicker(QtWidgets.QComboBox):
    """A searchable list of asset ids: type to narrow it, pick one or press Return on a typed id. asset_picked emits the
    id the user chose, never one set from code. An id that is not in the list can be typed, so an asset that is not
    made yet can be named."""

    asset_picked = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        self.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(24)
        self.lineEdit().setPlaceholderText("Asset id: game\\project\\type\\name")
        completer = self.completer()
        completer.setFilterMode(QtCore.Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(QtCore.Qt.CaseSensitivity.CaseInsensitive)
        self.activated.connect(self._on_activated)
        self.lineEdit().returnPressed.connect(self._on_return)

    def set_ids(self, ids: list[str], current: str | None) -> None:
        """Fills the list and shows current (or nothing) without emitting asset_picked."""
        self.blockSignals(True)
        self.clear()
        self.addItems(ids)
        self.set_current(current)
        self.blockSignals(False)

    def set_current(self, asset_id: str | None) -> None:
        self.blockSignals(True)
        index = self.findText(asset_id) if asset_id else -1
        self.setCurrentIndex(index)
        self.setEditText(asset_id or "")
        self.blockSignals(False)

    def _on_activated(self, index: int) -> None:
        self.asset_picked.emit(self.itemText(index))

    def _on_return(self) -> None:
        text = self.currentText().strip()
        if text:
            self.asset_picked.emit(text)


class OwnerCombo(QtWidgets.QComboBox):
    """The skeletons, rigs or looks of an asset to choose from. owner_picked emits the name the user chose. With none, it
    shows the text given to set_names and is disabled."""

    owner_picked = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        # Wide enough for a typical name whatever the list holds, so an empty one is not a sliver.
        self.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(14)
        self.activated.connect(lambda index: self.owner_picked.emit(self.itemText(index)))

    def set_names(self, names: list[str], current: str | None, empty_text: str) -> None:
        self.blockSignals(True)
        self.clear()
        self.addItems(names)
        if names:
            self.setCurrentIndex(max(0, self.findText(current)) if current else 0)
        else:
            self.addItem(empty_text)
        self.setEnabled(bool(names))
        self.blockSignals(False)


MIXED_TEXT = "Mixed"
PLACEHOLDER = "placeholder"   # the item data of a choice's Mixed or blank row
SCRUB_PIXELS = 8      # a middle-button drag of this many pixels is one step
SCRUB_STEP = 1.0      # what one step changes the value by
SCRUB_FINE_STEP = 0.1  # and with Ctrl held
INT_LIMIT = 999999     # an integer box takes anything up to this either way: what a field allows is the command's rule


class ScrubLineEdit(QtWidgets.QLineEdit):
    """A number box that a middle-button drag nudges: left or right changes the value by SCRUB_STEP for every
    SCRUB_PIXELS of drag, or SCRUB_FINE_STEP with Ctrl held. nudged emits the amount (negative for left) for each step
    and never changes the text itself, so the owner decides what a nudge means."""

    nudged = QtCore.Signal(float)
    scrub_started = QtCore.Signal()    # the middle button went down: the owner can group the nudges that follow
    scrub_finished = QtCore.Signal()   # and it came up, or the box lost the mouse or was hidden

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._scrub_x: int | None = None
        self._scrub_rest = 0

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.MiddleButton:
            self._scrub_x, self._scrub_rest = int(event.position().x()), 0
            self.setCursor(QtCore.Qt.CursorShape.SizeHorCursor)
            self.scrub_started.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._scrub_x is None:
            super().mouseMoveEvent(event)
            return
        x = int(event.position().x())
        self._scrub_rest += x - self._scrub_x
        self._scrub_x = x
        steps = int(self._scrub_rest / SCRUB_PIXELS)   # toward zero, so the remainder keeps its sign
        if steps:
            self._scrub_rest -= steps * SCRUB_PIXELS
            fine = bool(event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier)
            self.nudged.emit(round(steps * (SCRUB_FINE_STEP if fine else SCRUB_STEP), 6))
        event.accept()

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._scrub_x is not None and event.button() == QtCore.Qt.MouseButton.MiddleButton:
            self._end_scrub()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def hideEvent(self, event: QtGui.QHideEvent) -> None:
        self._end_scrub()   # a tab switch mid-drag must not leave the owner's group open
        super().hideEvent(event)

    def _end_scrub(self) -> None:
        if self._scrub_x is not None:
            self._scrub_x = None
            self.unsetCursor()
            self.scrub_finished.emit()


class ScrubSpinBox(QtWidgets.QSpinBox):
    """A whole-number ticker: up and down arrows that step by 1, a box to type in, and the middle-button drag of
    ScrubLineEdit (nudged, scrub_started and scrub_finished, the owner decides what a nudge means). entered emits the value
    the user typed or stepped to, never one set_number showed. A blank box (no value, or Mixed) stays blank: its arrows are
    off until a number is typed. The mouse wheel does nothing to it, so it scrolls the panel, and a held arrow steps once,
    so a press is one edit."""

    entered = QtCore.Signal(int)
    nudged = QtCore.Signal(float)
    scrub_started = QtCore.Signal()
    scrub_finished = QtCore.Signal()

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._no_value = False   # what set_number showed was blank
        self._blank = False      # and the box is still blank: no number has been typed over it
        self._typed = False
        edit = ScrubLineEdit()
        self.setLineEdit(edit)
        self.setRange(-INT_LIMIT, INT_LIMIT)
        self.setKeyboardTracking(False)   # a typed number counts once, on Return or on leaving the box
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)   # the wheel does not give it the focus
        edit.textEdited.connect(self._on_typed)
        edit.nudged.connect(self.nudged)
        edit.scrub_started.connect(self.scrub_started)
        edit.scrub_finished.connect(self.scrub_finished)
        self.editingFinished.connect(self._commit)

    def set_number(self, value: int | None) -> None:
        """Shows value, or a blank box (with its placeholder) for None, without emitting entered."""
        self._no_value = self._blank = value is None
        self._typed = False
        self.setValue(0 if value is None else value)

    def textFromValue(self, value: int) -> str:
        return "" if self._blank else super().textFromValue(value)

    def stepEnabled(self) -> QtWidgets.QAbstractSpinBox.StepEnabledFlag:
        return QtWidgets.QAbstractSpinBox.StepEnabledFlag.StepNone if self._blank else super().stepEnabled()

    def stepBy(self, steps: int) -> None:
        """One step of 1, whatever asks for more (Ctrl, Page Up)."""
        if self._blank or not steps:
            return
        super().stepBy(1 if steps > 0 else -1)
        self._typed = False
        self.entered.emit(self.value())

    def timerEvent(self, event: QtCore.QTimerEvent) -> None:
        event.accept()   # the timer of a held arrow: it is not repeated

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        event.ignore()

    def _on_typed(self, text: str) -> None:
        self._typed = True
        if self._no_value:
            self._blank = not any(character.isdigit() for character in text)

    def _commit(self) -> None:
        if self._typed and self.text():
            self._typed = False
            self.entered.emit(self.value())


class FieldComboBox(QtWidgets.QComboBox):
    """A drop-down the mouse wheel does not change, so the wheel scrolls the panel instead."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)   # the wheel does not give it the focus

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        event.ignore()


class MixedFieldForm(QtWidgets.QWidget):
    """A form for fields edited across several objects (bmaya.core.fieldset). set_states shows each field's value over
    the selection, and a field the objects disagree on says Mixed. field_edited emits (name, value) when the user
    changes a field, never when set_states does. A choice is a drop-down, text an editable drop-down of suggestions, a
    bool a check box (partly checked when mixed), a float a line edit, an int a ScrubSpinBox. values() reads what is on screen: None for a
    field that is blank or mixed. A field can be hidden (with its label) or disabled for the objects shown."""

    field_edited = QtCore.Signal(str, object)
    field_nudged = QtCore.Signal(str, float)   # a float or int field was dragged with the middle button: (name, amount)
    scrub_started = QtCore.Signal()            # a middle-button drag began on a float or int field
    scrub_finished = QtCore.Signal()           # and it ended

    def __init__(self, specs: tuple[FieldSpec, ...], parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.specs = {spec.name: spec for spec in specs}
        self.editors: dict[str, QtWidgets.QWidget] = {}
        self._shown: dict[str, object] = {}   # the value each field was last set to, to tell an edit from a refill
        layout = self._layout = QtWidgets.QFormLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)   # a narrow window puts the label over the field
        for spec in specs:
            editor = self._make_editor(spec)
            if isinstance(editor, QtWidgets.QComboBox):
                editor.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                editor.setMinimumContentsLength(MIN_FIELD_CHARS)
            elif isinstance(editor, (QtWidgets.QLineEdit, ScrubSpinBox)):
                editor.setMinimumWidth(MIN_FIELD_WIDTH)
            editor.setToolTip(spec.tip)
            self.editors[spec.name] = editor
            layout.addRow(spec.label, editor)

    # ---- building --------------------------------------------------------------------------

    def _make_editor(self, spec: FieldSpec) -> QtWidgets.QWidget:
        name = spec.name
        if spec.kind == "choice":
            combo = FieldComboBox()
            combo.addItems(spec.options)
            combo.activated.connect(lambda index, name=name, combo=combo: self._emit_choice(name, combo))
            return combo
        if spec.kind == "text":
            combo = FieldComboBox()
            combo.setEditable(True)
            combo.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
            combo.addItems(spec.options)
            combo.lineEdit().setPlaceholderText(MIXED_TEXT)
            combo.activated.connect(lambda index, name=name, combo=combo: self._emit_text(name, combo))
            combo.lineEdit().editingFinished.connect(lambda name=name, combo=combo: self._emit_text(name, combo))
            return combo
        if spec.kind == "bool":
            box = QtWidgets.QCheckBox()
            box.clicked.connect(lambda checked=False, name=name, box=box: self._emit_bool(name, box))
            return box
        if spec.kind == "int":
            spin = ScrubSpinBox()
            spin.lineEdit().setPlaceholderText(MIXED_TEXT)
            spin.entered.connect(lambda value, name=name: self.field_edited.emit(name, value))
            spin.nudged.connect(lambda amount, name=name: self._emit_int_nudge(name, amount))
            spin.scrub_started.connect(self.scrub_started)
            spin.scrub_finished.connect(self.scrub_finished)
            return spin
        edit = ScrubLineEdit()
        edit.setPlaceholderText(MIXED_TEXT)
        edit.setValidator(QtGui.QDoubleValidator(edit))
        edit.editingFinished.connect(lambda name=name, edit=edit: self._emit_float(name, edit))
        edit.nudged.connect(lambda amount, name=name: self.field_nudged.emit(name, amount))
        edit.scrub_started.connect(self.scrub_started)
        edit.scrub_finished.connect(self.scrub_finished)
        return edit

    def _emit_bool(self, name: str, box: QtWidgets.QCheckBox) -> None:
        """A click on a mixed box makes the value True for every object. A click on any other flips it."""
        if box.property("mixed"):
            box.setProperty("mixed", False)
            box.setCheckState(QtCore.Qt.CheckState.Checked)
        self.field_edited.emit(name, box.isChecked())

    def _emit_choice(self, name: str, combo: QtWidgets.QComboBox) -> None:
        text = combo.currentText()
        if text and text != MIXED_TEXT:
            self.field_edited.emit(name, text)

    def _emit_text(self, name: str, combo: QtWidgets.QComboBox) -> None:
        text = combo.currentText().strip()
        if text and text != self._shown.get(name):
            self.field_edited.emit(name, text)

    def _emit_float(self, name: str, edit: QtWidgets.QLineEdit) -> None:
        if edit.isModified() and edit.text().strip():
            edit.setModified(False)
            try:
                self.field_edited.emit(name, float(edit.text()))
            except ValueError:
                pass

    def _emit_int_nudge(self, name: str, amount: float) -> None:
        """A drag nudges an int field by whole numbers: the Ctrl fine step (a tenth) is not a count, so it is dropped."""
        if amount == int(amount):
            self.field_nudged.emit(name, amount)

    # ---- showing and reading ---------------------------------------------------------------

    def set_field_visible(self, name: str, visible: bool) -> None:
        """Shows or hides a field with its label, for objects it does not apply to."""
        self._layout.setRowVisible(self.editors[name], visible)

    def set_field_enabled(self, name: str, enabled: bool) -> None:
        """Greys a field out, for a value that is shown and cannot be edited."""
        self.editors[name].setEnabled(enabled)

    def set_options(self, name: str, options: list[str]) -> None:
        """Replaces the suggestions of a text field, or the choices of a choice field. A choice field shows nothing
        until set_state gives it a value again."""
        combo = self.editors[name]
        text = combo.currentText()
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(options)
        if self.specs[name].kind == "text":
            combo.setEditText(text)
        combo.blockSignals(False)

    def set_states(self, states: dict[str, FieldState]) -> None:
        """Shows the state of each named field. A field with no state is blank."""
        self._shown = {}
        for name, spec in self.specs.items():
            self.set_state(name, states.get(name, FieldState()))

    def set_state(self, name: str, state: FieldState) -> None:
        spec, editor = self.specs[name], self.editors[name]
        editor.blockSignals(True)
        shown = None if state.mixed else state.value
        self._shown[name] = shown
        if spec.kind == "choice":
            for index in reversed(range(editor.count())):
                if editor.itemData(index) == PLACEHOLDER:   # the Mixed or blank row an earlier state put in
                    editor.removeItem(index)
            if shown is None:
                editor.insertItem(0, MIXED_TEXT if state.mixed else "", PLACEHOLDER)
                editor.setCurrentIndex(0)
            else:
                editor.setCurrentIndex(editor.findText(str(shown)))
        elif spec.kind == "text":
            editor.setEditText("" if shown is None else str(shown))
        elif spec.kind == "bool":
            editor.setProperty("mixed", state.mixed)
            editor.setCheckState(QtCore.Qt.CheckState.PartiallyChecked if state.mixed else
                                 (QtCore.Qt.CheckState.Checked if shown else QtCore.Qt.CheckState.Unchecked))
        elif spec.kind == "int":
            editor.set_number(shown)
        else:
            editor.setText("" if shown is None else f"{shown:.6g}")
            editor.setModified(False)
        editor.blockSignals(False)

    def values(self) -> dict[str, object]:
        """What the form shows, by field name. None for a blank or mixed field."""
        out: dict[str, object] = {}
        for name, spec in self.specs.items():
            editor = self.editors[name]
            if spec.kind == "choice":
                text = editor.currentText()
                out[name] = text if text and text != MIXED_TEXT else None
            elif spec.kind == "text":
                out[name] = editor.currentText().strip() or None
            elif spec.kind == "bool":
                out[name] = None if editor.checkState() == QtCore.Qt.CheckState.PartiallyChecked else editor.isChecked()
            elif spec.kind == "int":
                out[name] = int(editor.text()) if editor.text().strip() else None
            else:
                out[name] = float(editor.text()) if editor.text().strip() else None
        return out
