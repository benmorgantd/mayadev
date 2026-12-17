"""The graph view. Mouse and keys follow Maya's Node Editor: the wheel zooms about the cursor, the right or middle button (or Alt and
the left button) drags to pan, Alt and the right button drags to zoom, a drag on the background is a rubber band, and F frames the
selection, or everything when nothing is selected. Tab asks for the Add menu at the cursor."""

from __future__ import annotations

import math

from PySide6 import QtCore, QtGui, QtWidgets

from bmaya.maya_ui import theme
from bmaya.maya_ui.graphview import scene as graph_scene

MIN_ZOOM, MAX_ZOOM = 0.1, 3.0
FRAME_MARGIN = 48.0       # around everything
FRAME_MARGIN_SELECTED = 24.0   # around the selection, which is framed closer
MAX_FRAME_ZOOM = 2.5
NAVIGATION_HELP = ("Pan: right-drag, middle-drag, or Alt + left-drag.\nZoom: mouse wheel, or Alt + right-drag.\n"
                   "F: frame the selection, or everything when nothing is selected.\nL: auto layout.\nTab: the Add menu at the cursor; the new node lands there.\n"
                   "1, 2, 3: collapse the selected nodes (or all, with none selected) to minimal, partial or full.\n"
                   "Drag on the background: select several nodes.\n"
                   "Drag the grip in a node's bottom right corner to make it larger.\n"
                   "Connect: drag from a socket (right) to a child plug (left), or the reverse. Drop on the other module itself, not on a port, to pick "
                   "the port from a list: it holds the ones that are not drawn, such as a ribbon's bind_3. Hold Shift for a matrix parent.\n"
                   "A dim port that says 'needs <argument>' is one the module has with that argument on: connecting to it turns the argument on.\n"
                   "The marks beside a port: grey square, a DAG parent; blue outlined square, a matrix parent only; amber diamond, a constraint driver or target. "
                   "View > Show Port Legend keeps them in the corner.\n"
                   "Click a connection, then Delete, to remove it.")
MODE_KEYS = {QtCore.Qt.Key.Key_1: "minimal", QtCore.Qt.Key.Key_2: "partial", QtCore.Qt.Key.Key_3: "full"}   # collapse the selected nodes
KEYS = (QtCore.Qt.Key.Key_F, QtCore.Qt.Key.Key_L, QtCore.Qt.Key.Key_Tab, *MODE_KEYS)
WHEEL_STEP = 1.15
GRID_MINOR, GRID_MAJOR = 20, 100


class GraphView(QtWidgets.QGraphicsView):
    viewChanged = QtCore.Signal()
    modeRequested = QtCore.Signal(str)    # 1, 2 or 3: the collapse mode for the selected nodes
    autoLayoutRequested = QtCore.Signal()   # L
    addMenuRequested = QtCore.Signal(QtCore.QPointF, QtCore.QPoint)   # Tab: the scene point and the screen point of the cursor

    def __init__(self, scene: graph_scene.GraphScene, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(scene, parent)
        self.setRenderHints(QtGui.QPainter.RenderHint.Antialiasing | QtGui.QPainter.RenderHint.TextAntialiasing)
        self.setDragMode(QtWidgets.QGraphicsView.DragMode.RubberBandDrag)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QtWidgets.QGraphicsView.ViewportAnchor.NoAnchor)
        self.setViewportUpdateMode(QtWidgets.QGraphicsView.ViewportUpdateMode.SmartViewportUpdate)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self._drag: tuple[str, QtCore.QPoint] | None = None

    # ---- zoom and frame --------------------------------------------------------------------

    def zoom(self) -> float:
        return self.transform().m11()

    def zoom_at(self, factor: float, position: QtCore.QPoint) -> None:
        """Scales by `factor` (kept inside MIN_ZOOM..MAX_ZOOM) so the scene point under `position` stays there."""
        factor = max(MIN_ZOOM, min(MAX_ZOOM, self.zoom() * factor)) / self.zoom()
        before = self.mapToScene(position)
        self.scale(factor, factor)
        after = self.mapToScene(position)
        self.translate(after.x() - before.x(), after.y() - before.y())
        self.viewChanged.emit()

    def frame(self, selected_only: bool = True) -> None:
        """Frames the selection, or everything when `selected_only` is false or nothing is selected."""
        rect = self.scene().frame_rect(selected_only)
        if rect.isEmpty():
            return
        margin = FRAME_MARGIN_SELECTED if selected_only and self.scene().selected_frameable() else FRAME_MARGIN
        rect = rect.adjusted(-margin, -margin, margin, margin)
        self.fitInView(rect, QtCore.Qt.AspectRatioMode.KeepAspectRatio)
        if self.zoom() > MAX_FRAME_ZOOM:   # a lone node is framed at a readable size, not blown up
            self.resetTransform()
            self.scale(MAX_FRAME_ZOOM, MAX_FRAME_ZOOM)
            self.centerOn(rect.center())
        elif self.zoom() < MIN_ZOOM:
            self.resetTransform()
            self.scale(MIN_ZOOM, MIN_ZOOM)
            self.centerOn(rect.center())
        self.viewChanged.emit()

    def visible_rect(self) -> QtCore.QRectF:
        return self.mapToScene(self.viewport().rect()).boundingRect()

    # ---- events ----------------------------------------------------------------------------

    def event(self, event: QtCore.QEvent) -> bool:
        # Maya binds some of these keys itself (F frames, 1 2 3 set a smoothness level): say they are ours so a shortcut of Maya's does not take them.
        if event.type() == QtCore.QEvent.Type.ShortcutOverride and event.key() in KEYS and event.modifiers() == QtCore.Qt.KeyboardModifier.NoModifier:
            event.accept()
            return True
        if event.type() == QtCore.QEvent.Type.KeyPress and event.key() == QtCore.Qt.Key.Key_Tab and event.modifiers() == QtCore.Qt.KeyboardModifier.NoModifier:
            self.request_add_menu()   # here, not in keyPressEvent: a widget takes Tab for moving the focus before its key handler runs
            event.accept()
            return True
        return super().event(event)

    def request_add_menu(self) -> None:
        """Asks for the Add menu at the cursor (at the middle of the view when the cursor is outside it)."""
        local = self.viewport().mapFromGlobal(QtGui.QCursor.pos())
        if not self.viewport().rect().contains(local):
            local = self.viewport().rect().center()
        self.addMenuRequested.emit(self.mapToScene(local), self.viewport().mapToGlobal(local))

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        key = event.key()
        if event.modifiers() == QtCore.Qt.KeyboardModifier.NoModifier and key == QtCore.Qt.Key.Key_F:
            self.frame(True)
        elif event.modifiers() == QtCore.Qt.KeyboardModifier.NoModifier and key in MODE_KEYS:
            self.modeRequested.emit(MODE_KEYS[key])
        elif event.modifiers() == QtCore.Qt.KeyboardModifier.NoModifier and key == QtCore.Qt.Key.Key_L:
            self.autoLayoutRequested.emit()
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        steps = event.angleDelta().y() / 120.0
        if steps:
            self.zoom_at(WHEEL_STEP ** steps, event.position().toPoint())
        event.accept()

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        alt = bool(event.modifiers() & QtCore.Qt.KeyboardModifier.AltModifier)
        button = event.button()
        self.setFocus()   # so F reaches the view whatever had the keyboard
        if button == QtCore.Qt.MouseButton.RightButton and alt:
            self._begin_drag("zoom", event)
        elif button in (QtCore.Qt.MouseButton.RightButton, QtCore.Qt.MouseButton.MiddleButton) or (button == QtCore.Qt.MouseButton.LeftButton and alt):
            self._begin_drag("pan", event)
        else:
            super().mousePressEvent(event)

    def _begin_drag(self, kind: str, event: QtGui.QMouseEvent) -> None:
        self._drag = (kind, event.position().toPoint())
        self.viewport().setCursor(QtCore.Qt.CursorShape.ClosedHandCursor if kind == "pan" else QtCore.Qt.CursorShape.SizeVerCursor)
        event.accept()

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._drag is None:
            super().mouseMoveEvent(event)
            return
        kind, last = self._drag
        position = event.position().toPoint()
        delta = position - last
        if kind == "pan":
            self.translate(delta.x() / self.zoom(), delta.y() / self.zoom())
            self.viewChanged.emit()
        else:
            self.zoom_at(math.exp((delta.x() - delta.y()) * 0.01), last)
        self._drag = (kind, position)
        event.accept()

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._drag is not None:
            self._drag = None
            self.viewport().unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        self.viewChanged.emit()

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self.viewChanged.emit()

    def drawBackground(self, painter: QtGui.QPainter, rect: QtCore.QRectF) -> None:
        painter.fillRect(rect, QtGui.QColor(theme.GRAPH_BACKGROUND))
        zoom = self.zoom()
        for step, color, visible in ((GRID_MINOR, theme.GRAPH_GRID_MINOR, zoom > 0.45), (GRID_MAJOR, theme.GRAPH_GRID_MAJOR, zoom > 0.15)):
            if not visible:
                continue
            pen = QtGui.QPen(QtGui.QColor(color), 1)
            pen.setCosmetic(True)
            painter.setPen(pen)
            left, top = math.floor(rect.left() / step) * step, math.floor(rect.top() / step) * step
            lines = [QtCore.QLineF(x, rect.top(), x, rect.bottom()) for x in _frange(left, rect.right(), step)]
            lines += [QtCore.QLineF(rect.left(), y, rect.right(), y) for y in _frange(top, rect.bottom(), step)]
            painter.drawLines(lines)


def _frange(start: float, stop: float, step: float):
    value = start
    while value <= stop:
        yield value
        value += step
