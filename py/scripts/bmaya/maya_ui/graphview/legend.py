"""The port legend: a small panel in the bottom left of the view that says what the marks beside a port's name mean, drawn with the same
marks the nodes use (`items.paint_pip`) so the two cannot drift apart. It takes no mouse, so it never covers a click."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from bmaya.core.rigtemplate import graph as rig_graph
from bmaya.maya_ui import theme
from bmaya.maya_ui.graphview import items, view as graph_view

MARGIN = 10.0
PAD = 8.0
LINES = (
    (rig_graph.DAG, "DAG parent (parentStructure)"),
    (rig_graph.MATRIX, "matrix parent only: no control (matrixParentStructure)"),
    (rig_graph.CONSTRAINT, "constraint driver (socket) or target (plug)"),
)
FOOTER = "A port with two marks does both. A bright mark is in use. Shift-drag: a matrix parent."


class PortLegend(QtWidgets.QWidget):
    def __init__(self, view: graph_view.GraphView) -> None:
        super().__init__(view.viewport())
        self.view = view
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setToolTip("")
        view.viewChanged.connect(self._reposition)
        self._reposition()

    def _font(self) -> QtGui.QFont:
        return items.node_font()

    def _line_height(self) -> float:
        return max(items.ROW_H, QtGui.QFontMetricsF(self._font()).height() + 2)

    def size_hint_for_text(self) -> QtCore.QSize:
        metrics = QtGui.QFontMetricsF(self._font())
        widest = max(items.PIP + 8 + max(metrics.horizontalAdvance(text) for _use, text in LINES), metrics.horizontalAdvance(FOOTER))
        width = PAD * 2 + widest
        return QtCore.QSize(int(width), int(PAD * 2 + self._line_height() * (len(LINES) + 1)))

    def _reposition(self) -> None:
        size = self.size_hint_for_text()
        self.resize(size)
        viewport = self.view.viewport()
        self.move(int(MARGIN), int(viewport.height() - size.height() - MARGIN))
        self.raise_()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setFont(self._font())
        painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_PANEL_LINE), 1))
        panel = QtGui.QColor(theme.GRAPH_PANEL)
        panel.setAlpha(225)
        painter.setBrush(panel)
        painter.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), items.RADIUS, items.RADIUS)
        row = self._line_height()
        for index, (use, text) in enumerate(LINES):
            y = PAD + index * row + row / 2
            items.paint_pip(painter, QtCore.QPointF(PAD + items.PIP / 2, y), use)
            painter.setPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED))
            painter.drawText(QtCore.QRectF(PAD + items.PIP + 8, y - row / 2, self.width(), row), QtCore.Qt.AlignmentFlag.AlignVCenter, text)
        painter.setPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED).darker(120))
        painter.drawText(QtCore.QRectF(PAD, PAD + len(LINES) * row, self.width(), row), QtCore.Qt.AlignmentFlag.AlignVCenter, FOOTER)
        painter.end()
