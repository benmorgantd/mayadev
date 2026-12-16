"""The fields of a remap's channels (RigModules `docs/remap.md`): one channel's editor, and the list of them. A channel is the keys the user
set: a default is left out of the template, and a key the editor does not know is kept as it was.

ChannelEditor   one channel: name, source, connectTo, input and output ranges, clamp, interp and the curve.
ChannelList     a vertical list of them, each with an X, and an Add button. A remap keeps at least one.
"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from bmaya.core.rigtemplate import ramp
from bmaya.maya_ui import rampfield, templatefields

KNOWN_KEYS = ("name", "source", "connectTo", "inMin", "inMax", "outMin", "outMax", "clamp", "interp", "curve")
RANGE_LIMIT = 1e9


class ChannelEditor(QtWidgets.QFrame):
    changed = QtCore.Signal(object)

    def __init__(self, name: str = "channel0", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        self._extra: dict = {}
        form = QtWidgets.QFormLayout(self)
        form.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
        self.name = templatefields.NameEdit("name")
        self.name.setToolTip("The channel's name: letters, digits and _, starting with a letter. Unique within the remap.")
        self.source = templatefields.NameEdit("control.attribute")
        self.source.setToolTip("The control channel that feeds the input (`a_00_M_CTRL.translateY`). Left out, the input is unconnected.")
        self.connect_to = templatefields.NameEdit("node.attribute")
        self.connect_to.setToolTip("The attribute the output feeds. Left out, the output is there to connect later.")
        self.in_min, self.in_max = self._number(0.0), self._number(1.0)
        self.out_min, self.out_max = self._number(0.0), self._number(1.0)
        self.in_min.setToolTip("The input that maps to the start of the curve. Above inMax runs the channel backwards.")
        self.in_max.setToolTip("The input that maps to the end of the curve. It must differ from inMin.")
        self.out_min.setToolTip("The output when the curve's value is 0.")
        self.out_max.setToolTip("The output when the curve's value is 1.")
        self.clamp = QtWidgets.QCheckBox("Clamp the input to its range")
        self.clamp.setChecked(True)
        self.clamp.setToolTip("On (the default), an input outside inMin to inMax holds the output at its end.")
        self.interp = QtWidgets.QComboBox()
        self.interp.addItems(ramp.interps())
        self.interp.setToolTip(f"How the curve runs between its points. {ramp.default_interp()} is the default and is left out of the template.")
        self.curve = rampfield.RampField()
        form.addRow("name", self.name)
        form.addRow("source", self.source)
        form.addRow("connectTo", self.connect_to)
        form.addRow("in", self._pair(self.in_min, self.in_max))
        form.addRow("out", self._pair(self.out_min, self.out_max))
        form.addRow("", self.clamp)
        form.addRow("interp", self.interp)
        form.addRow("curve", self.curve)
        self.name.set_value(name)
        for edit_field in (self.name, self.source, self.connect_to):
            edit_field.changed.connect(lambda _text: self.changed.emit(self.value()))
        for number in (self.in_min, self.in_max, self.out_min, self.out_max):
            number.changed.connect(lambda _value: self.changed.emit(self.value()))
        self.clamp.toggled.connect(lambda _checked: self.changed.emit(self.value()))
        self.interp.activated.connect(self._interp_chosen)
        self.curve.changed.connect(lambda _points: self.changed.emit(self.value()))

    @staticmethod
    def _number(default: float) -> templatefields.NumberField:
        return templatefields.NumberField(-RANGE_LIMIT, RANGE_LIMIT, default=default, step=0.1)

    @staticmethod
    def _pair(first: QtWidgets.QWidget, second: QtWidgets.QWidget) -> QtWidgets.QWidget:
        holder = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(first, 1)
        row.addWidget(second, 1)
        return holder

    def _interp_chosen(self, _index: int) -> None:
        self.curve.set_interp(self.interp.currentText())
        self.changed.emit(self.value())

    def value(self) -> dict:
        """The channel with the keys that differ from their defaults, in the order the docs list them."""
        result: dict = {"name": self.name.value()}
        for key, field in (("source", self.source), ("connectTo", self.connect_to)):
            if field.value():
                result[key] = field.value()
        for key, field in (("inMin", self.in_min), ("inMax", self.in_max), ("outMin", self.out_min), ("outMax", self.out_max)):
            if field.value() is not None:
                result[key] = field.value()
        if not self.clamp.isChecked():
            result["clamp"] = False
        if self.interp.currentText() != ramp.default_interp():
            result["interp"] = self.interp.currentText()
        if self.curve.value() != ramp.DEFAULT_CURVE:
            result["curve"] = self.curve.value()
        result.update(self._extra)
        return result

    def set_value(self, channel: object) -> None:
        data = channel if isinstance(channel, dict) else {}
        self._extra = {key: value for key, value in data.items() if key not in KNOWN_KEYS}
        self.name.set_value(str(data.get("name", "")))
        self.source.set_value(str(data.get("source", "")))
        self.connect_to.set_value(str(data.get("connectTo", "")))
        for key, field in (("inMin", self.in_min), ("inMax", self.in_max), ("outMin", self.out_min), ("outMax", self.out_max)):
            field.set_value(data.get(key) if isinstance(data.get(key), (int, float)) and not isinstance(data.get(key), bool) else None)
        self.clamp.setChecked(data.get("clamp") is not False)
        interp = str(data.get("interp") or ramp.default_interp())
        if self.interp.findText(interp) < 0:
            self.interp.addItem(interp)
        self.interp.setCurrentText(interp)
        self.curve.set_interp(interp)
        self.curve.set_value(data.get("curve") if ramp.check(data.get("curve")) is None else None)


class ChannelList(templatefields.ListField):
    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(lambda: ChannelEditor(self._next_name()), "Add Channel",
                         "Add a channel at the end. A new channel goes last so no existing output moves.",
                         "Remove this channel. A connection made to a later output by position then points at the channel before it.",
                         parent, minimum=1, maximum=None)

    def _next_name(self) -> str:
        names = {chooser.name.value() for _row, chooser in self._rows}
        index = len(names)
        while f"channel{index}" in names:
            index += 1
        return f"channel{index}"
