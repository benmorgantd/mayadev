"""Small field widgets for editing a rig template's values (RigModules `docs/templates.md`). Each one holds one kind of value, takes
it with `set_value`, gives it back with `value`, and says `changed` when the user edits it. Qt only, no Maya, no knowledge of the
template: the inspector decides which widget a module argument gets.

SideRadio       a side: Left, Center or Right.
JointSelector   one joint selector, `[side, usage]` (`["Left", "upperArm"]`).
JointList       a vertical list of joint selectors, each with an X, and an Add button. NameList is the same for plain names.
VectorField     [x, y, z], optional.
DriverRow       one constraint driver: a chooser, a label and a weight. DriverList is a list of them.
RefField        one searchable chooser of a `module.childPlug`. RefList is a list of them.
SolverDriverRow one pose solver driver: a source, a space and a weight. SolverDriverList is a list of them.
NumberField     a number with a range. An optional one has a reset button: unset, it shows its default and is left out of the template.
"""

from __future__ import annotations

from collections.abc import Iterable

from PySide6 import QtCore, QtGui, QtWidgets

from bmaya.core.rigtemplate import schema
from bmaya.maya_ui import filtercombo, host, theme

ICON_BUTTON = 22
SEPARATOR_GAP = 7   # the room above and below the line between two rows of a list (a driver), in pixels


def fixed_height(widget: QtWidgets.QWidget) -> None:
    """A field keeps its natural height, so a form that is taller than its window scrolls and never squeezes the fields."""
    widget.setSizePolicy(widget.sizePolicy().horizontalPolicy(), QtWidgets.QSizePolicy.Policy.Fixed)


class SquareButton(QtWidgets.QToolButton):
    """A button as wide as it is tall, whatever height its row has: the height comes from the field beside it (so it follows the font and
    the display scale), and the width follows the height. Fixed in height it would cap its row and cut off the field's text."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(ICON_BUTTON, ICON_BUTTON)
        self.setFixedWidth(ICON_BUTTON)

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        width = max(ICON_BUTTON, self.height())
        if self.width() != width:
            self.setFixedWidth(width)


def padded(widget: QtWidgets.QWidget) -> QtWidgets.QWidget:
    """`widget` with the room of a reset button beside it, so a field that has no X lines up with the ones that do."""
    holder = QtWidgets.QWidget()
    row = QtWidgets.QHBoxLayout(holder)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(2)
    row.addWidget(widget, 1)
    spacer = SquareButton()   # never drawn: no icon, flat and disabled, but it is as wide as the real buttons
    spacer.setAutoRaise(True)
    spacer.setEnabled(False)
    row.addWidget(spacer)
    return holder


def icon_button(icon_name: str, tooltip: str) -> SquareButton:
    button = SquareButton()
    button.setIcon(theme.icon(icon_name))
    button.setToolTip(tooltip)
    button.setAutoRaise(True)
    return button


class SideRadio(QtWidgets.QWidget):
    changed = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self._buttons: dict[str, QtWidgets.QRadioButton] = {}
        self._group = QtWidgets.QButtonGroup(self)
        for side in schema.sides():
            button = QtWidgets.QRadioButton(side)
            self._group.addButton(button)
            self._buttons[side] = button
            row.addWidget(button)
            button.toggled.connect(lambda checked, side=side: checked and self.changed.emit(side))
        row.addStretch(1)
        self._buttons["Center"].setChecked(True)

    def value(self) -> str:
        return next(side for side, button in self._buttons.items() if button.isChecked())

    def set_value(self, side: str) -> None:
        with QtCore.QSignalBlocker(self._group):
            for button in self._buttons.values():
                button.blockSignals(True)
            self._buttons.get(side, self._buttons["Center"]).setChecked(True)
            for button in self._buttons.values():
                button.blockSignals(False)


class JointSelector(QtWidgets.QWidget):
    changed = QtCore.Signal(list)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.side = QtWidgets.QComboBox()
        self.side.addItems(schema.sides())
        self.side.setCurrentText("Center")
        self.side.setToolTip("The side in the joint's name.")
        self.usage = QtWidgets.QLineEdit()
        self.usage.setPlaceholderText("joint usage")
        self.usage.setToolTip("The joint's usage: the part of its name between the side and the index (upperArm).")
        row.addWidget(self.side)
        row.addWidget(self.usage, 1)
        fixed_height(self.side)
        fixed_height(self.usage)
        self.side.activated.connect(lambda _index: self.changed.emit(self.value()))
        self.usage.editingFinished.connect(lambda: self.changed.emit(self.value()))

    def value(self) -> list[str]:
        return [self.side.currentText(), self.usage.text().strip()]

    def set_value(self, selector: list) -> None:
        side, usage = (list(selector) + ["", ""])[:2] if isinstance(selector, (list, tuple)) else ("Center", "")
        self.side.setCurrentText(str(side) if str(side) in schema.sides() else "Center")
        self.usage.setText(str(usage))


class NameEdit(QtWidgets.QLineEdit):
    """A line edit with the field widgets' value interface."""

    changed = QtCore.Signal(str)

    def __init__(self, placeholder: str = "", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.editingFinished.connect(lambda: self.changed.emit(self.value()))
        fixed_height(self)

    def value(self) -> str:
        return self.text().strip()

    def set_value(self, text: str) -> None:
        self.setText(str(text))


class ListField(QtWidgets.QWidget):
    """A vertical list of one kind of chooser, each row with an X, and an Add button. `make_row` builds a chooser: a widget with
    `value`, `set_value` and a `changed` signal."""

    changed = QtCore.Signal(list)

    def __init__(self, make_row, add_text: str, add_tip: str, remove_tip: str, parent: QtWidgets.QWidget | None = None,
                 minimum: int = 0, maximum: int | None = None, separators: bool = False) -> None:
        """`separators` draws a line between the rows, for rows of several lines (a driver), so a row's lines read as one item."""
        super().__init__(parent)
        self.minimum, self.maximum, self.separators = minimum, maximum, separators
        self._make_row, self._remove_tip = make_row, remove_tip
        self._rows: list[tuple[QtWidgets.QWidget, QtWidgets.QWidget]] = []
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(3)
        self._rows_layout = QtWidgets.QVBoxLayout()
        self._rows_layout.setSpacing(3)
        outer.addLayout(self._rows_layout)
        self.add_button = QtWidgets.QPushButton(add_text)
        self.add_button.setIcon(theme.icon("plus"))
        self.add_button.setToolTip(add_tip)
        self.add_button.clicked.connect(self._add_clicked)
        outer.addWidget(self.add_button, 0, QtCore.Qt.AlignmentFlag.AlignLeft)

    def value(self) -> list:
        return [chooser.value() for _row, chooser in self._rows]

    def set_value(self, values: list) -> None:
        while self._rows:
            self._remove_row(len(self._rows) - 1)
        for value in values or []:
            self._add_row(value)
        self._update_buttons()

    def _add_row(self, value: object = None) -> None:
        row = QtWidgets.QWidget()
        layout = QtWidgets.QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        chooser = self._make_row()
        if value is not None:
            chooser.set_value(value)
        remove = icon_button("close", self._remove_tip)
        fixed_height(chooser)   # a chooser of several lines (a driver: ref, label and weight) keeps all of them, so a short sidebar scrolls
        fixed_height(row)
        layout.addWidget(chooser, 1)
        layout.addWidget(remove)
        row.separator = None
        if self.separators:
            row.separator = QtWidgets.QWidget()   # above the row; the first row's is hidden. The line has room above and below, so a row reads as one group
            gap = QtWidgets.QVBoxLayout(row.separator)
            gap.setContentsMargins(0, SEPARATOR_GAP, 0, SEPARATOR_GAP)
            line = QtWidgets.QFrame()
            line.setObjectName("listSeparator")
            line.setFixedHeight(1)
            gap.addWidget(line)
            row.separator.setVisible(bool(self._rows))
            self._rows_layout.addWidget(row.separator)
        self._rows_layout.addWidget(row)
        self._rows.append((row, chooser))
        chooser.changed.connect(lambda _value: self.changed.emit(self.value()))
        remove.clicked.connect(lambda: self._remove_clicked(row))

    def _remove_row(self, index: int) -> None:
        row, _chooser = self._rows.pop(index)
        self._rows_layout.removeWidget(row)
        row.hide()
        row.deleteLater()
        if row.separator is not None:
            self._rows_layout.removeWidget(row.separator)
            row.separator.hide()
            row.separator.deleteLater()
        if index == 0 and self._rows and self._rows[0][0].separator is not None:
            self._rows[0][0].separator.hide()   # the new first row has nothing above it

    def _add_clicked(self) -> None:
        if self.maximum is None or len(self._rows) < self.maximum:
            self._add_row()
            self._update_buttons()
            self.changed.emit(self.value())

    def _remove_clicked(self, row: QtWidgets.QWidget) -> None:
        index = next(i for i, (candidate, _chooser) in enumerate(self._rows) if candidate is row)
        if len(self._rows) > self.minimum:
            self._remove_row(index)
            self._update_buttons()
            self.changed.emit(self.value())

    def _update_buttons(self) -> None:
        self.add_button.setEnabled(self.maximum is None or len(self._rows) < self.maximum)
        removable = len(self._rows) > self.minimum
        for row, _chooser in self._rows:
            row.layout().itemAt(1).widget().setEnabled(removable)


class JointList(ListField):
    def __init__(self, parent: QtWidgets.QWidget | None = None, minimum: int = 0, maximum: int | None = None) -> None:
        super().__init__(JointSelector, "Add Joint", "Add a joint to the end of the list.", "Remove this joint from the list.", parent, minimum, maximum)


class NameList(ListField):
    def __init__(self, placeholder: str = "name", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(lambda: NameEdit(placeholder), "Add", "Add a name to the end of the list.", "Remove this name.", parent)


class DriverRow(QtWidgets.QWidget):
    """One driver of a constraint: its `module.name` (a chooser that also takes typed text), a label and a weight. `value` is the
    `{"driver", "label", "weight"}` row; an empty label and an unset weight are left out of the template by the edit."""

    changed = QtCore.Signal(object)

    def __init__(self, choices: Iterable[str] = (), parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        self.ref = filtercombo.FilterCombo(choices)
        self.ref.lineEdit().setPlaceholderText("module.socket or module.control")
        self.ref.setToolTip("The space the control can follow: a socket (`spine_00_M_MOD.end`) or a control of any module.")
        self.label = NameEdit("label")
        self.label.setToolTip("The driver's name, and its weight channel `space_<label>`. Defaults to the driver.")
        self.weight = NumberField(0.0, 1.0, default=0.0, unset_tip="Not in the template: the first driver starts at 1 and the others at 0.")
        self.weight.spin.setPrefix("weight ")
        low = QtWidgets.QHBoxLayout()
        low.setSpacing(2)
        low.addWidget(self.label, 1)
        low.addWidget(self.weight, 1)
        column.addWidget(self.ref)
        column.addLayout(low)
        fixed_height(self.ref)
        self.ref.committed.connect(lambda _text: self.changed.emit(self.value()))
        self.ref.lineEdit().editingFinished.connect(lambda: self.changed.emit(self.value()))
        self.label.changed.connect(lambda _text: self.changed.emit(self.value()))
        self.weight.changed.connect(lambda _number: self.changed.emit(self.value()))

    def value(self) -> dict:
        return {"driver": self.ref.value(), "label": self.label.value(), "weight": self.weight.value()}

    def set_value(self, row: object) -> None:
        data = {"driver": row} if isinstance(row, str) else (row if isinstance(row, dict) else {})
        self.ref.set_value(str(data.get("driver", "")))
        self.label.set_value(str(data.get("label", "")))
        self.weight.set_value(data.get("weight"))


class DriverList(ListField):
    def __init__(self, choices: Iterable[str] = (), parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(lambda: DriverRow(choices), "Add Driver", "Add a driver to the end of the list.", "Remove this driver.", parent,
                         separators=True)


class RefField(QtWidgets.QWidget):
    """One searchable chooser of a reference (`module.childPlug`), which also takes typed text, with the field widgets' value interface."""

    changed = QtCore.Signal(str)

    def __init__(self, choices: Iterable[str] = (), placeholder: str = "", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.combo = filtercombo.FilterCombo(choices)
        self.combo.lineEdit().setPlaceholderText(placeholder)
        fixed_height(self.combo)
        row.addWidget(self.combo)
        self.combo.committed.connect(lambda _text: self.changed.emit(self.value()))
        self.combo.lineEdit().editingFinished.connect(lambda: self.changed.emit(self.value()))

    def value(self) -> str:
        return self.combo.value()

    def set_value(self, text: str) -> None:
        self.combo.set_value(str(text or ""))


class ControlField(QtWidgets.QWidget):
    """One searchable chooser of the control a constraint sits on, from every control of the template's modules, each with its kind (plug,
    slot). `changed` sends what `edit.set_constraint_target` takes: `module.plug` for a plug control, `[side, usage]` for any other.
    Typed text that is not in the list is read as `module.plug`, or as `side, usage`, so a control the schema does not list can be typed."""

    changed = QtCore.Signal(object)

    def __init__(self, choices: Iterable[object] = (), placeholder: str = "", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._choices = {choice.label: choice for choice in choices}
        self._sent: object = ""   # the target last shown or sent, so the same one is not sent twice
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.combo = filtercombo.FilterCombo(self._choices)
        self.combo.lineEdit().setPlaceholderText(placeholder)
        fixed_height(self.combo)
        # A form row gives a combo its size hint only, so the labels ("arm_00_L_MOD · pole_00  (plug)") were cut: fill the row instead, show the
        # label from its start, repeat it as the tip for a row narrower than it, and open the popup wide enough for the longest label.
        expanding = QtWidgets.QSizePolicy.Policy.Expanding
        self.setSizePolicy(expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.combo.setSizePolicy(expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        widest = max((self.combo.fontMetrics().horizontalAdvance(label) for label in self._choices), default=0)
        self.combo.view().setMinimumWidth(widest + 40)
        self.combo.completer().popup().setMinimumWidth(widest + 40)
        row.addWidget(self.combo)
        self.combo.committed.connect(lambda _text: self._send())
        self.combo.lineEdit().editingFinished.connect(self._send)
        self.combo.lineEdit().textChanged.connect(self._show_whole_label)

    def _show_whole_label(self, text: str) -> None:
        """Keeps the start of the label in view (a line edit scrolls to the end of a long text) and gives it as the tip, for a row too narrow."""
        edit = self.combo.lineEdit()
        cut = edit.fontMetrics().horizontalAdvance(text) > edit.width() - 8
        self.combo.setToolTip(text if cut else "")   # empty: the row's own tip shows
        if not edit.hasFocus():
            edit.setCursorPosition(0)

    def _send(self) -> None:
        """Sends the target once: Enter and the focus loss that follows it, or a popup pick and its focus loss, mean the same text."""
        target = self.value()
        if target and target != self._sent:
            self._sent = target
            self.changed.emit(target)

    def value(self) -> object:
        """The target the text means, or "" when it means none (text with neither a `.` nor a `,` is half typed, so it is not sent)."""
        text = self.combo.value().strip()
        choice = self._choices.get(text)
        if choice is not None:
            return choice.target
        if "," in text:
            side, _comma, usage = text.partition(",")
            return [side.strip(), usage.strip()] if side.strip() and usage.strip() else ""
        return text if "." in text else ""

    def set_value(self, target: str, control: object = None) -> None:
        """Shows the chosen control: the label of the choice that `target` (`module.plug`) or `control` (`[side, usage]`) is, else the raw text."""
        wanted = control if isinstance(control, (list, tuple)) and len(control) == 2 else None
        found = [label for label, choice in self._choices.items()
                 if (wanted is not None and [choice.side, choice.usage] == [str(wanted[0]), str(wanted[1])])
                 or (target and choice.kind == "plug" and choice.target == target)]
        if len(found) == 1:   # `[side, usage]` names no module: with several matches the raw text is the honest answer
            self._sent = self._choices[found[0]].target
            self.combo.set_value(found[0])
            return
        self.combo.set_value(str(target or "") if target else (f"{wanted[0]}, {wanted[1]}" if wanted else ""))
        self._sent = self.value()


class RefList(ListField):
    def __init__(self, choices: Iterable[str], placeholder: str, add_text: str, add_tip: str, remove_tip: str,
                 parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(lambda: RefField(choices, placeholder), add_text, add_tip, remove_tip, parent)


class SolverDriverRow(QtWidgets.QWidget):
    """One driver of a pose solver: a source, an optional space and an optional weight. In `float` mode the source is `control.channel` and
    there is no space. `value` is the `{"source", "weight", "space"}` row."""

    changed = QtCore.Signal(object)

    def __init__(self, source_choices: Iterable[str] = (), mode: str = "matrix", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        self.source = filtercombo.FilterCombo(source_choices)
        self.space = filtercombo.FilterCombo(source_choices)
        self.space.lineEdit().setPlaceholderText("optional: the frame the motion is measured in")
        self.space.setToolTip("A socket or control whose frame the driver's motion is measured in. Left empty, it is measured in the world.")
        self.weight = NumberField(0.0, 1e6, default=1.0, unset_tip="Not in the template: the weight is 1.")
        self.weight.spin.setPrefix("weight ")
        fixed_height(self.source)
        fixed_height(self.space)
        self.space_label = QtWidgets.QLabel("space")
        self.space_label.setProperty("muted", True)
        low = QtWidgets.QHBoxLayout()
        low.setSpacing(4)
        low.addWidget(self.space_label)
        low.addWidget(self.space, 2)
        low.addWidget(self.weight, 1)
        column.addWidget(self.source)
        column.addLayout(low)
        for combo in (self.source, self.space):
            combo.committed.connect(lambda _text: self.changed.emit(self.value()))
            combo.lineEdit().editingFinished.connect(lambda: self.changed.emit(self.value()))
        self.weight.changed.connect(lambda _number: self.changed.emit(self.value()))
        self.set_mode(mode)

    def set_mode(self, mode: str) -> None:
        float_mode = mode == "float"
        self.space.setVisible(not float_mode)
        self.space_label.setVisible(not float_mode)
        self.source.lineEdit().setPlaceholderText("control.channel" if float_mode else "module.socket or module.control")
        self.source.setToolTip("A control's channel (`arm_00_L_CTRL.rotateX`)." if float_mode else "A socket or control whose motion since rest drives the poses.")

    def value(self) -> dict:
        return {"source": self.source.value(), "weight": self.weight.value(), "space": "" if self.space.isHidden() else self.space.value()}

    def set_value(self, row: object) -> None:
        data = {"source": row} if isinstance(row, str) else (row if isinstance(row, dict) else {})
        self.source.set_value(str(data.get("source", "")))
        self.space.set_value(str(data.get("space", "")))
        self.weight.set_value(data.get("weight"))


class SolverDriverList(ListField):
    def __init__(self, choices: Iterable[str] = (), mode: str = "matrix", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(lambda: SolverDriverRow(choices, self.mode), "Add Driver", "Add a driver to the end of the list.", "Remove this driver.", parent,
                         separators=True)
        self.mode = mode

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        for _row, chooser in self._rows:
            chooser.set_mode(mode)


class VectorField(QtWidgets.QWidget):
    """[x, y, z], optional: unset it is left out of the template."""

    changed = QtCore.Signal(object)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.spins = []
        for axis in "XYZ":
            spin = TypingDoubleSpinBox()
            spin.setRange(-1e6, 1e6)
            spin.setDecimals(3)
            spin.setPrefix(axis + " ")
            spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
            spin.setKeyboardTracking(False)
            fixed_height(spin)
            spin.valueChanged.connect(self._edited)
            row.addWidget(spin, 1)
            self.spins.append(spin)
        self.reset_button = icon_button("close", "Leave this out of the template: the module uses its default.")
        policy = self.reset_button.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.reset_button.setSizePolicy(policy)
        self.reset_button.clicked.connect(self._reset)
        row.addWidget(self.reset_button)
        self._set = False
        self._refresh()

    def value(self) -> list[float] | None:
        return [spin.value() for spin in self.spins] if self._set else None

    def set_value(self, vector: list | None) -> None:
        self._set = isinstance(vector, (list, tuple)) and len(vector) == 3
        for spin, number in zip(self.spins, vector if self._set else (0, 0, 0)):
            with QtCore.QSignalBlocker(spin):
                spin.setValue(float(number))
        self._refresh()

    def _edited(self, _value: float) -> None:
        self._set = True
        self._refresh()
        self.changed.emit(self.value())

    def _reset(self) -> None:
        self.set_value(None)
        self.changed.emit(None)

    def _refresh(self) -> None:
        for spin in self.spins:
            theme.set_flag(spin, "unset", not self._set)
        self.reset_button.setVisible(self._set)


def _select_number_later(spin: QtWidgets.QAbstractSpinBox) -> None:
    """Selects the number (not its prefix) once the click that focused the box has been handled: the click would otherwise put the cursor
    in the middle of the old text, and typing `.5` would land inside `0.000`."""
    host.call_later(spin, lambda: spin.selectAll() if spin.hasFocus() else None)


class TypingSpinBox(QtWidgets.QSpinBox):
    """A spin box that selects its number when it gets the focus, so typing replaces it. Enter or leaving the box commits."""

    def focusInEvent(self, event: QtGui.QFocusEvent) -> None:
        super().focusInEvent(event)
        _select_number_later(self)


class TypingDoubleSpinBox(QtWidgets.QDoubleSpinBox):
    """The same for a float. `.5` is read as 0.5."""

    def focusInEvent(self, event: QtGui.QFocusEvent) -> None:
        super().focusInEvent(event)
        _select_number_later(self)

    def valueFromText(self, text: str) -> float:
        body = text.removeprefix(self.prefix()).removesuffix(self.suffix()).strip()
        try:
            return float(body)
        except ValueError:
            return super().valueFromText(text)


class NumberField(QtWidgets.QWidget):
    """A number in a range. With a `default` the field is optional: until it is set it shows the default as a hint and `value` is None.
    Clicking it selects the number, so typing replaces it (`.5` is 0.5); Enter or leaving the field commits."""

    changed = QtCore.Signal(object)

    def __init__(self, minimum: float, maximum: float, default: float | None = None, integer: bool = False, step: float = 0.1,
                 parent: QtWidgets.QWidget | None = None, unset_tip: str = "") -> None:
        super().__init__(parent)
        self.default, self.integer, self.unset_tip = default, integer, unset_tip
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.spin: QtWidgets.QSpinBox | QtWidgets.QDoubleSpinBox
        if integer:
            self.spin = TypingSpinBox()
            self.spin.setRange(int(minimum), int(maximum))
        else:
            self.spin = TypingDoubleSpinBox()
            self.spin.setRange(minimum, maximum)
            self.spin.setDecimals(3)
            self.spin.setSingleStep(step)
        self.spin.setKeyboardTracking(False)
        self.reset_button = icon_button("close", "Leave this out of the template: the module uses its default.")
        row.addWidget(self.spin, 1)
        # An unset field keeps the button's space, so the spin boxes of a form line up whether or not they have an X.
        policy = self.reset_button.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.reset_button.setSizePolicy(policy)
        row.addWidget(self.reset_button)
        fixed_height(self.spin)
        self._set = default is None
        self._show(default if default is not None else minimum)
        self.spin.valueChanged.connect(self._edited)
        self.reset_button.clicked.connect(self._reset)
        self._refresh()

    def value(self) -> float | int | None:
        return self.spin.value() if self._set else None

    def set_value(self, value: float | int | None) -> None:
        self._set = value is not None or self.default is None
        self._show(value if value is not None else (self.default if self.default is not None else self.spin.minimum()))
        self._refresh()

    def _show(self, value: float | int) -> None:
        with QtCore.QSignalBlocker(self.spin):
            self.spin.setValue(int(value) if self.integer else float(value))

    def _edited(self, _value: float) -> None:
        self._set = True
        self._refresh()
        self.changed.emit(self.value())

    def _reset(self) -> None:
        self._set = False
        self._show(self.default)
        self._refresh()
        self.changed.emit(None)

    def _refresh(self) -> None:
        theme.set_flag(self.spin, "unset", not self._set)
        self.reset_button.setVisible(self._set and self.default is not None)
        self.spin.setToolTip("" if self._set else (self.unset_tip or f"Not in the template: the module uses {self.default}."))
