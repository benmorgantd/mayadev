"""A curve you edit by dragging its points: the field for a remap channel's `curve`, and for any list of `[position, value]` points such
as a module's `twistRamp`. Click empty space to add a point, drag a point to move it, right-click it or press Delete to remove it. The
selected point's position and value are the fields under the graph. The curve is drawn with the channel's interpolation.

Qt only, no Maya. The field widgets' value interface: `value`, `set_value`, and `changed(list)`, which is sent when an edit ends (the
mouse is released), not for every pixel of a drag, so one drag is one undo step. The curve rules are in `bmaya.core.rigtemplate.ramp`.
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from bmaya.core.rigtemplate import ramp
from bmaya.maya_ui import templatefields, theme

SAMPLES = 96


class _Canvas(QtWidgets.QWidget):
    """The graph. It holds the points and draws them; the field around it owns the spin boxes."""

    edited = QtCore.Signal()       # an edit ended: the points are final
    selection_changed = QtCore.Signal()

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.points: list[list[float]] = [list(point) for point in ramp.DEFAULT_CURVE]
        self.interp = "linear"
        self.selected = 0
        self._dragging = False
        self._dirty = False
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(False)
        self.setToolTip("Click to add a point, drag a point to move it, right-click a point or press Delete to remove it.")

    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(220, self.fontMetrics().height() * 8)

    def minimumSizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(120, self.fontMetrics().height() * 6)

    # ---- geometry --------------------------------------------------------------------------

    def plot_rect(self) -> QtCore.QRectF:
        margin = max(8.0, self.fontMetrics().height() * 0.6)
        return QtCore.QRectF(self.rect()).adjusted(margin, margin, -margin, -margin)

    def value_range(self) -> tuple[float, float]:
        """The values the vertical axis covers: 0 to 1, grown to hold a point that overshoots it."""
        values = [point[1] for point in self.points]
        low, high = min(0.0, min(values)), max(1.0, max(values))
        pad = (high - low) * 0.05
        return (low - pad if low < 0 else low), (high + pad if high > 1 else high)

    def to_pixel(self, x: float, y: float) -> QtCore.QPointF:
        rect = self.plot_rect()
        low, high = self.value_range()
        return QtCore.QPointF(rect.left() + x * rect.width(), rect.bottom() - (y - low) / (high - low) * rect.height())

    def from_pixel(self, position: QtCore.QPointF) -> tuple[float, float]:
        rect = self.plot_rect()
        low, high = self.value_range()
        x = (position.x() - rect.left()) / max(rect.width(), 1.0)
        y = low + (rect.bottom() - position.y()) / max(rect.height(), 1.0) * (high - low)
        return min(max(x, 0.0), 1.0), y

    def hit_radius(self) -> float:
        return max(8.0, self.fontMetrics().height() * 0.6)

    def point_at(self, position: QtCore.QPointF) -> int:
        """The index of the point under `position`, or -1."""
        best, best_distance = -1, self.hit_radius()
        for index, (x, y) in enumerate(self.points):
            distance = QtCore.QLineF(self.to_pixel(x, y), position).length()
            if distance <= best_distance:
                best, best_distance = index, distance
        return best

    # ---- editing ---------------------------------------------------------------------------

    def set_points(self, points: list) -> None:
        self.points = [[float(x), float(y)] for x, y in points] if ramp.check(points) is None else [list(point) for point in ramp.DEFAULT_CURVE]
        self.selected = min(self.selected, len(self.points) - 1)
        self.update()
        self.selection_changed.emit()

    def select(self, index: int) -> None:
        self.selected = index
        self.update()
        self.selection_changed.emit()

    def add_at(self, x: float, y: float) -> None:
        self.points, index = ramp.insert_point(self.points, x, y)
        self.select(index)

    def remove(self, index: int) -> bool:
        before = len(self.points)
        self.points = ramp.remove_point(self.points, index)
        self.selected = min(self.selected, len(self.points) - 1)
        self.update()
        self.selection_changed.emit()
        return len(self.points) != before

    def move_selected(self, x: float, y: float) -> None:
        self.points = ramp.move_point(self.points, self.selected, x, y)
        self.update()
        self.selection_changed.emit()

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        position = event.position()
        index = self.point_at(position)
        if event.button() == QtCore.Qt.MouseButton.RightButton:
            if index >= 0 and self.remove(index):
                self.edited.emit()
            return
        if event.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        if index >= 0:
            self.select(index)
        else:
            before = len(self.points)
            self.add_at(*self.from_pixel(position))
            self._dirty = len(self.points) != before
        self._dragging = True

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._dragging:
            self.move_selected(*self.from_pixel(event.position()))
            self._dirty = True

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._dragging and self._dirty:
            self.edited.emit()
        self._dragging = self._dirty = False

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() in (QtCore.Qt.Key.Key_Delete, QtCore.Qt.Key.Key_Backspace):
            if self.remove(self.selected):
                self.edited.emit()
            return
        super().keyPressEvent(event)

    # ---- drawing ---------------------------------------------------------------------------

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QtGui.QColor(theme.GRAPH_BACKGROUND))
        rect = self.plot_rect()
        painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_GRID_MAJOR), 1))
        for step in range(5):
            x = rect.left() + rect.width() * step / 4
            painter.drawLine(QtCore.QPointF(x, rect.top()), QtCore.QPointF(x, rect.bottom()))
        for level in (0.0, 0.5, 1.0):
            y = self.to_pixel(0, level).y()
            painter.drawLine(QtCore.QPointF(rect.left(), y), QtCore.QPointF(rect.right(), y))
        painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_NODE_BORDER), 1))
        painter.drawRect(rect)
        curve = QtGui.QPainterPath(self.to_pixel(0.0, ramp.evaluate(self.points, self.interp, 0.0)))
        for step in range(1, SAMPLES + 1):
            x = step / SAMPLES
            curve.lineTo(self.to_pixel(x, ramp.evaluate(self.points, self.interp, x)))
        painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_EDGE), 2))
        painter.drawPath(curve)
        radius = max(4.0, self.fontMetrics().height() * 0.3)
        for index, (x, y) in enumerate(self.points):
            chosen = index == self.selected
            painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_PILL_SELECT if chosen else theme.GRAPH_PORT_LINE), 1.5))
            painter.setBrush(QtGui.QColor(theme.GRAPH_PILL_LINE if chosen else theme.GRAPH_PORT_FILL))
            painter.drawEllipse(self.to_pixel(x, y), radius, radius)


class RampField(QtWidgets.QWidget):
    changed = QtCore.Signal(list)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        self.canvas = _Canvas()
        column.addWidget(self.canvas)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(4)
        self.position = QtWidgets.QDoubleSpinBox()
        self.position.setRange(0.0, 1.0)
        self.position.setDecimals(3)
        self.position.setSingleStep(0.05)
        self.position.setPrefix("pos ")
        self.position.setToolTip("The selected point's position along the input, 0 to 1.")
        self.value_box = QtWidgets.QDoubleSpinBox()
        self.value_box.setRange(-1e6, 1e6)
        self.value_box.setDecimals(3)
        self.value_box.setSingleStep(0.05)
        self.value_box.setPrefix("value ")
        self.value_box.setToolTip("The selected point's value. Usually 0 to 1; outside it the curve overshoots.")
        self.count = QtWidgets.QLabel()
        self.count.setProperty("muted", True)
        for spin in (self.position, self.value_box):
            spin.setKeyboardTracking(False)
            templatefields.fixed_height(spin)
            row.addWidget(spin, 1)
        row.addWidget(self.count)
        column.addLayout(row)
        self.canvas.edited.connect(lambda: self.changed.emit(self.value()))
        self.canvas.selection_changed.connect(self._show_selected)
        self.position.valueChanged.connect(self._spin_edited)
        self.value_box.valueChanged.connect(self._spin_edited)
        self._show_selected()

    def value(self) -> list[list[float]]:
        return [list(point) for point in self.canvas.points]

    def set_value(self, points: list | None) -> None:
        self.canvas.set_points(points if points else ramp.DEFAULT_CURVE)

    def set_interp(self, interp: str) -> None:
        self.canvas.interp = interp if interp in ramp.interps() else ramp.default_interp()
        self.canvas.update()

    def _show_selected(self) -> None:
        point = self.canvas.points[self.canvas.selected]
        for spin, number in ((self.position, point[0]), (self.value_box, point[1])):
            with QtCore.QSignalBlocker(spin):
                spin.setValue(number)
        self.count.setText(f"{self.canvas.selected + 1}/{len(self.canvas.points)}")

    def _spin_edited(self, _number: float) -> None:
        self.canvas.move_selected(self.position.value(), self.value_box.value())
        self.changed.emit(self.value())
