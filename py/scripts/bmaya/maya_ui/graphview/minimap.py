"""The navigator: the whole graph in a corner of the view with a rectangle for what the view shows.

The map always shows the graph's own bounds, so it does not rescale as the view moves. Drag the rectangle to move the view with it
(the view moves by the same fraction of the graph, from wherever you grabbed it); click outside it to centre the view there.
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from bmaya.maya_ui import theme
from bmaya.maya_ui.graphview import items, view as graph_view

SIZE = QtCore.QSize(220, 140)
MARGIN = 10.0
INSET = 6.0
PADDING = 60.0   # scene units around the graph, so the rectangle can sit at an edge
MIN_RECT = 8.0   # the view's rectangle is drawn at least this big, so a zoomed-in view stays visible


class MiniMap(QtWidgets.QWidget):
    def __init__(self, view: graph_view.GraphView) -> None:
        super().__init__(view.viewport())
        self.view = view
        self._grab = QtCore.QPointF()
        self.setFixedSize(SIZE)
        self.setCursor(QtCore.Qt.CursorShape.CrossCursor)
        self.setToolTip("Navigator: drag the rectangle to move the view, or click to centre it")
        view.viewChanged.connect(self._reposition)
        view.viewChanged.connect(self.update)
        view.scene().changed.connect(lambda *args: self.update())
        self._reposition()

    def _reposition(self) -> None:
        viewport = self.view.viewport()
        self.move(int(viewport.width() - self.width() - MARGIN), int(viewport.height() - self.height() - MARGIN))

    def bounds(self) -> QtCore.QRectF:
        """The scene rectangle the map shows: the graph and a margin. It does not depend on where the view is."""
        return self.view.scene().itemsBoundingRect().adjusted(-PADDING, -PADDING, PADDING, PADDING)

    def _fit(self) -> tuple[QtCore.QRectF, float]:
        bounds = self.bounds()
        area = QtCore.QRectF(self.rect()).adjusted(INSET, INSET, -INSET, -INSET)
        scale = min(area.width() / max(bounds.width(), 1), area.height() / max(bounds.height(), 1))
        return bounds, scale

    def _origin(self, bounds: QtCore.QRectF, scale: float) -> QtCore.QPointF:
        return QtCore.QPointF((self.width() - bounds.width() * scale) / 2, (self.height() - bounds.height() * scale) / 2)

    def to_widget(self, point: QtCore.QPointF) -> QtCore.QPointF:
        bounds, scale = self._fit()
        return QtCore.QPointF((point.x() - bounds.left()) * scale, (point.y() - bounds.top()) * scale) + self._origin(bounds, scale)

    def to_scene(self, point: QtCore.QPointF) -> QtCore.QPointF:
        bounds, scale = self._fit()
        origin = self._origin(bounds, scale)
        return QtCore.QPointF(bounds.left() + (point.x() - origin.x()) / scale, bounds.top() + (point.y() - origin.y()) / scale)

    def view_rect(self) -> QtCore.QRectF:
        """What the view shows, in map coordinates."""
        visible = self.view.visible_rect()
        top_left, bottom_right = self.to_widget(visible.topLeft()), self.to_widget(visible.bottomRight())
        rect = QtCore.QRectF(top_left, bottom_right)
        if rect.width() < MIN_RECT or rect.height() < MIN_RECT:
            rect = QtCore.QRectF(0, 0, max(rect.width(), MIN_RECT), max(rect.height(), MIN_RECT))
            rect.moveCenter(QtCore.QRectF(top_left, bottom_right).center())
        return rect

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        background = QtGui.QColor(theme.GRAPH_PANEL)
        background.setAlpha(235)
        painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_PANEL_LINE), 1))
        painter.setBrush(background)
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        _bounds, scale = self._fit()
        scene = self.view.scene()
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        for item in list(scene.nodes.values()) + list(scene.groups.values()):
            if not item.isVisible() or (isinstance(item, items.GroupItem) and not item.group.collapsed):
                continue
            is_node = isinstance(item, items.NodeItem)
            painter.setBrush(QtGui.QColor(theme.GRAPH_MAP_NODE))
            size = QtCore.QSizeF(item.width() * scale, max((item.total_height() if is_node else items.GROUP_H) * scale, 1.5))
            painter.drawRect(QtCore.QRectF(self.to_widget(item.scenePos()), size))
        painter.setClipRect(self.rect().adjusted(1, 1, -1, -1))
        accent = QtGui.QColor(theme.GRAPH_SELECT)
        painter.setPen(QtGui.QPen(accent, 1.2))
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawRect(self.view_rect())

    def _move_view_to(self, widget_point: QtCore.QPointF) -> None:
        self.view.centerOn(self.to_scene(widget_point - self._grab))

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        rect = self.view_rect()
        position = event.position()
        # Grabbing the rectangle keeps the point you hold; anywhere else centres the view on the click.
        self._grab = position - rect.center() if rect.contains(position) else QtCore.QPointF()
        self._move_view_to(position)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.buttons() & QtCore.Qt.MouseButton.LeftButton:
            self._move_view_to(event.position())
