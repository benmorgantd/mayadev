"""The graphics items of the node graph: a node, a constraint pill on a module, an edge and a group.

A node is as wide and as tall as its text needs in its collapse mode (`fit_size`), and the user can make it larger from the grip in
its bottom right corner but never smaller than its text. Plugs (what a module takes its parent from) are drawn as triangles on the
left edge, sockets (what other modules parent to) as circles in the module's colour on the right edge.
"""

from __future__ import annotations

import math

from PySide6 import QtCore, QtGui, QtWidgets

from bmaya.core.rigtemplate import graph as rig_graph
from bmaya.core.rigtemplate import layout
from bmaya.maya_ui import theme

MIN_W = 120.0
MAX_FIT_W = 560.0
HEADER_H = 24.0
ROW_H = 18.0
SUMMARY_H = 15.0
PILL_H = 18.0
PILL_GAP = 4.0
PAD = 6.0
PORT_R = 3.5
RADIUS = 4.0       # a node's corner
STRIPE_W = 5.0     # the module-type stripe on a node's left edge
PORT_GAP = 28.0       # between the longest plug name and the longest socket name on one row
GRIP = 12.0
GROUP_W = 172.0
GROUP_H = 44.0
Z_FRAME, Z_EDGE, Z_NODE = -5.0, -1.0, 0.0


def color_key(node: rig_graph.Node) -> str:
    if node.kind == rig_graph.LAYOUT:
        return "Layout"
    if node.kind == rig_graph.CONSTRAINT:
        return "Constraint"
    return node.type if node.type in theme.NODE_COLORS else "Unknown"


def color_of(node: rig_graph.Node) -> QtGui.QColor:
    return QtGui.QColor(theme.NODE_COLORS[color_key(node)])


BASE_FONT_HEIGHT = 16.0   # the line height of the theme's 9 pt font on a 96 dpi screen: the size the constants above are drawn for
_BASE = {"MIN_W": MIN_W, "MAX_FIT_W": MAX_FIT_W, "HEADER_H": HEADER_H, "ROW_H": ROW_H, "SUMMARY_H": SUMMARY_H, "PILL_H": PILL_H, "PILL_GAP": PILL_GAP,
         "PAD": PAD, "PORT_R": PORT_R, "STRIPE_W": STRIPE_W, "PORT_GAP": PORT_GAP, "GRIP": GRIP, "GROUP_W": GROUP_W, "GROUP_H": GROUP_H}


def node_font() -> QtGui.QFont:
    """The font every node, pill and group is drawn and measured with: the theme's size on the application's face, whatever style sheet
    the view sits under. Fixing it here keeps the measured text and the drawn text the same."""
    font = QtGui.QFont(QtWidgets.QApplication.font())
    font.setPointSize(theme.FONT_SIZE_PT)
    return font


def rescale() -> float:
    """Sizes the node's boxes for the font. Scene units are pixels, but the font follows the display scale (Maya does not scale a scene), so
    on a 200% display the text is twice as tall as a row drawn for 96 dpi. Every size grows with the font's line height, never shrinks."""
    line = QtGui.QFontMetricsF(node_font()).height()
    scale = max(1.0, line / BASE_FONT_HEIGHT)
    for name, value in _BASE.items():
        globals()[name] = value * scale
    for name in ("ROW_H", "SUMMARY_H", "PILL_H"):   # a row is never shorter than a line of text, whatever the font's proportions
        globals()[name] = max(globals()[name], math.ceil(line))
    globals()["HEADER_H"] = max(globals()["HEADER_H"], math.ceil(line) + 8)
    return scale


def text_width(text: str) -> float:
    return QtGui.QFontMetricsF(node_font()).horizontalAdvance(text)


def TEXT_LEFT() -> float:   # noqa: N802  where a node's plug names and arguments start: clear of the stripe, at any scale
    return STRIPE_W + 6


def visible_summary(node: rig_graph.Node) -> list[str]:
    lines = node.summary[:rig_graph.MAX_SUMMARY_LINES]
    if len(node.summary) > len(lines):
        lines = lines + [f"... {len(node.summary) - len(lines)} more"]
    return lines


def shown_ports(node: rig_graph.Node, mode: str) -> tuple[list[str], list[str]]:
    """The (plugs, sockets) a node draws in `mode`: full lists everything the module can be connected through, partial only what the
    template connects, minimal none (it collapses them into one plug and one socket)."""
    if mode == layout.MINIMAL:
        return [], []
    if mode != layout.FULL:
        return list(node.plugs), list(node.sockets)
    plugs = node.plug_choices + [name for name in node.plugs if name not in node.plug_choices]
    sockets = node.socket_choices + [name for name in node.sockets if name not in node.socket_choices]
    return plugs, sockets


def body_height(node: rig_graph.Node, mode: str) -> float:
    """A node's box without its pills, for the text it shows in `mode`."""
    if mode == layout.MINIMAL:
        return HEADER_H + 4
    plugs, sockets = shown_ports(node, mode)
    rows = max(len(plugs), len(sockets))
    height = HEADER_H + 4 + rows * ROW_H + 4
    if mode == layout.FULL and node.summary:
        height += 8 + len(visible_summary(node)) * SUMMARY_H
    return height


def fit_size(node: rig_graph.Node, mode: str) -> tuple[float, float]:
    """The smallest box that shows all the text of the node in `mode`."""
    width = text_width(node.id) + STRIPE_W + 22 + (20 if node.errors else 0)
    if mode != layout.MINIMAL:
        shown_plugs, shown_sockets = shown_ports(node, mode)
        plugs = max((text_width(name) for name in shown_plugs), default=0.0)
        sockets = max((text_width(name) for name in shown_sockets), default=0.0)
        if plugs or sockets:
            width = max(width, TEXT_LEFT() + plugs + PORT_GAP + sockets + 10)
        if mode == layout.FULL and node.summary:
            width = max(width, TEXT_LEFT() + 8 + max(text_width(line) for line in visible_summary(node)))
    return float(math.ceil(min(max(width, MIN_W), MAX_FIT_W))), body_height(node, mode)


def box_size(node: rig_graph.Node, mode: str, override: tuple[float, float] | None = None) -> tuple[float, float]:
    """The node's box: its text size, or the size the user dragged it to when that is larger."""
    width, height = fit_size(node, mode)
    if override:
        width, height = max(width, override[0]), max(height, override[1])
    return width, height


def pills_height(count: int) -> float:
    return 4 + count * (PILL_H + PILL_GAP) - PILL_GAP if count else 0.0


def node_height(node: rig_graph.Node, mode: str, pill_count: int, override: tuple[float, float] | None = None) -> float:
    """The height the layout reserves: the box and the pills under it."""
    return box_size(node, mode, override)[1] + pills_height(pill_count)


class PillItem(QtWidgets.QGraphicsItem):
    """A constraint or solver on a module, drawn as a pill under the module. Selecting it shows its driver edges."""

    def __init__(self, node: rig_graph.Node, parent: "NodeItem") -> None:
        super().__init__(parent)
        self.node = node
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setAcceptHoverEvents(True)
        self.label = f"{rig_graph.base_name(node.id)} · {len(node.drivers)}"
        lines = [f"{node.id} ({node.type})", "Targets: " + ", ".join(node.targets)]
        lines += [f"Driver: {d.ref}" + (f" ({d.label})" if d.label else "") for d in node.drivers]
        lines += node.errors
        self.setToolTip("\n".join(lines))

    def width(self) -> float:
        return self.parentItem().width() - 2 * PAD

    def boundingRect(self) -> QtCore.QRectF:
        return QtCore.QRectF(-1, -1, self.width() + 2, PILL_H + 2)

    def anchor(self) -> QtCore.QPointF:
        return self.mapToScene(QtCore.QPointF(0, PILL_H / 2))

    def paint(self, painter: QtGui.QPainter, option, widget=None) -> None:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setFont(node_font())
        line = theme.GRAPH_ERROR if self.node.errors else (theme.GRAPH_PILL_SELECT if self.isSelected() else theme.GRAPH_PILL_LINE)
        painter.setPen(QtGui.QPen(QtGui.QColor(line), 2 if self.isSelected() else 1))
        painter.setBrush(QtGui.QColor(theme.GRAPH_PILL_FILL))
        rect = QtCore.QRectF(0, 0, self.width(), PILL_H)
        painter.drawRoundedRect(rect, PILL_H / 2, PILL_H / 2)
        if option.levelOfDetailFromTransform(painter.worldTransform()) > 0.35:
            painter.setPen(QtGui.QColor(theme.GRAPH_PILL_TEXT))
            painter.drawText(rect.adjusted(PILL_H / 2, 0, -PILL_H / 2, 0), QtCore.Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(self.label, QtCore.Qt.TextElideMode.ElideRight, int(rect.width() - PILL_H)))


class NodeItem(QtWidgets.QGraphicsObject):
    """A module, the layout module, a collision or a remap. Ports show per collapse mode: minimal none (edges join the title bar),
    partial the plugs and sockets the template connects, full those and the moduleArgs."""

    def __init__(self, node: rig_graph.Node, mode: str, pills: list[rig_graph.Node], override: tuple[float, float] | None = None) -> None:
        super().__init__()
        self.node = node
        self.mode = mode
        self.override = override
        self.pill_items: list[PillItem] = []
        self._hover_port: tuple[bool, str] | None = None
        self._resize: tuple[QtCore.QPointF, QtCore.QSizeF] | None = None
        self._connecting = False
        self.setFlags(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable | QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
                      | QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setZValue(Z_NODE)
        self.color = color_of(node)
        for pill in pills:
            self.pill_items.append(PillItem(pill, self))
        self.set_mode(mode)
        self.default_tip = "\n".join([node.id, node.type + (f", mirrored to the {'Right' if node.side == 'Left' else 'Left'}" if node.mirror else "")] + node.errors)
        self.setToolTip(self.default_tip)

    # ---- size ------------------------------------------------------------------------------

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self._relayout()

    def set_override(self, size: tuple[float, float] | None) -> None:
        """The size the user dragged the node to, or None for the text's own size. Never smaller than the text."""
        self.override = size
        self._relayout()

    def _relayout(self) -> None:
        self.prepareGeometryChange()
        self._w, self._body = box_size(self.node, self.mode, self.override)
        for index, pill in enumerate(self.pill_items):
            pill.prepareGeometryChange()
            pill.setPos(PAD, self._body + 4 + index * (PILL_H + PILL_GAP))
        self.update()

    def width(self) -> float:
        return self._w

    def total_height(self) -> float:
        return self._body + pills_height(len(self.pill_items))

    def scene_rect(self) -> QtCore.QRectF:
        """The node and its pills, in the scene."""
        return self.mapRectToScene(QtCore.QRectF(0, 0, self._w, self.total_height()))

    def boundingRect(self) -> QtCore.QRectF:
        return QtCore.QRectF(-6, -3, self._w + 12, self._body + 6)

    def shape(self) -> QtGui.QPainterPath:
        path = QtGui.QPainterPath()
        path.addRoundedRect(QtCore.QRectF(0, 0, self._w, self._body), 5, 5)
        return path

    def _grip_rect(self) -> QtCore.QRectF:
        return QtCore.QRectF(self._w - GRIP, self._body - GRIP, GRIP, GRIP)

    # ---- ports -----------------------------------------------------------------------------

    def port_pos(self, outgoing: bool, port: str) -> QtCore.QPointF:
        """Scene position of a plug (outgoing False, left edge) or socket (outgoing True, right edge)."""
        y = HEADER_H / 2
        if self.mode != layout.MINIMAL:
            plugs, sockets = shown_ports(self.node, self.mode)
            names = sockets if outgoing else plugs
            if port in names:
                y = HEADER_H + 4 + names.index(port) * ROW_H + ROW_H / 2
        return self.mapToScene(QtCore.QPointF(self._w if outgoing else 0.0, y))

    def port_at(self, pos: QtCore.QPointF) -> tuple[bool, str] | None:
        """(outgoing, name) of the port row under `pos` (item coordinates) when it is near that port, else None."""
        if self.mode == layout.MINIMAL:
            return None
        plugs, sockets = shown_ports(self.node, self.mode)
        for outgoing, names in ((False, plugs), (True, sockets)):
            near = pos.x() >= self._w - 24 if outgoing else pos.x() <= 24
            row = int((pos.y() - HEADER_H - 4) // ROW_H)
            if near and 0 <= row < len(names) and pos.y() >= HEADER_H + 4:
                return outgoing, names[row]
        return None

    def _paint_plug(self, painter: QtGui.QPainter, point: QtCore.QPointF, hot: bool = False) -> None:
        """A plug (it takes a parent) is a hollow circle."""
        painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_PORT_LINE), 1.2))
        painter.setBrush(QtGui.QColor(theme.GRAPH_PORT_LINE) if hot else QtGui.QColor(theme.GRAPH_PORT_FILL))
        painter.drawEllipse(point, PORT_R + (1.5 if hot else 0), PORT_R + (1.5 if hot else 0))

    def _paint_socket(self, painter: QtGui.QPainter, point: QtCore.QPointF, hot: bool = False) -> None:
        """A socket (children take their parent from it) is the same circle, filled."""
        painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_PORT_LINE), 1.2))
        painter.setBrush(QtGui.QColor(theme.GRAPH_PORT_LINE))
        painter.drawEllipse(point, PORT_R + (1.5 if hot else 0), PORT_R + (1.5 if hot else 0))

    # ---- painting --------------------------------------------------------------------------

    def paint(self, painter: QtGui.QPainter, option, widget=None) -> None:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setFont(node_font())
        detail = option.levelOfDetailFromTransform(painter.worldTransform())
        rect = QtCore.QRectF(0, 0, self._w, self._body)
        selected = self.isSelected()
        edge = QtGui.QColor(theme.GRAPH_SELECT if selected else (theme.GRAPH_ERROR if self.node.errors else theme.GRAPH_NODE_BORDER))
        painter.setPen(QtGui.QPen(edge, 2 if selected or self.node.errors else 1))
        painter.setBrush(QtGui.QColor(theme.GRAPH_NODE_BODY))
        painter.drawRoundedRect(rect, RADIUS, RADIUS)
        # The module's type is a slim stripe down the left edge; the body is one flat colour.
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(self.color)
        painter.drawRoundedRect(QtCore.QRectF(0, 0, STRIPE_W, self._body), 2, 2)
        if self.node.mirror:
            painter.setBrush(QtGui.QColor(theme.GRAPH_MIRROR))
            painter.drawRect(QtCore.QRectF(STRIPE_W + 2, self._body - 4, self._w - STRIPE_W - 4, 3))
        if detail > 0.25:
            title_left = STRIPE_W + 7
            title_width = self._w - title_left - 8 - (18 if self.node.errors else 0)
            painter.setPen(QtGui.QColor(theme.GRAPH_TEXT))
            painter.drawText(QtCore.QRectF(title_left, 0, title_width, HEADER_H), QtCore.Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(self.node.id, QtCore.Qt.TextElideMode.ElideRight, int(title_width)))
        if self.node.errors:
            painter.setBrush(QtGui.QColor(theme.GRAPH_ERROR))
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.drawEllipse(QtCore.QPointF(self._w - 12, HEADER_H / 2), 6, 6)
            painter.setPen(QtGui.QColor("#ffffff"))
            painter.drawText(QtCore.QRectF(self._w - 18, 0, 12, HEADER_H), QtCore.Qt.AlignmentFlag.AlignCenter, "!")
        if self.mode == layout.MINIMAL:
            self._paint_plug(painter, QtCore.QPointF(0, HEADER_H / 2))
            self._paint_socket(painter, QtCore.QPointF(self._w, HEADER_H / 2))
            return
        muted = QtGui.QColor(theme.GRAPH_TEXT_MUTED)
        plugs, sockets = shown_ports(self.node, self.mode)
        for index, name in enumerate(plugs):
            y = HEADER_H + 4 + index * ROW_H
            self._paint_plug(painter, QtCore.QPointF(0, y + ROW_H / 2), self._hover_port == (False, name))
            if detail > 0.45:
                painter.setPen(muted)
                painter.drawText(QtCore.QRectF(TEXT_LEFT(), y, self._w / 2, ROW_H), QtCore.Qt.AlignmentFlag.AlignVCenter, name)
        for index, name in enumerate(sockets):
            y = HEADER_H + 4 + index * ROW_H
            self._paint_socket(painter, QtCore.QPointF(self._w, y + ROW_H / 2), self._hover_port == (True, name))
            if detail > 0.45:
                painter.setPen(muted)
                painter.drawText(QtCore.QRectF(self._w / 2 - 10, y, self._w / 2, ROW_H),
                                 QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignRight, name)
        if self.mode == layout.FULL and self.node.summary and detail > 0.45:
            top = HEADER_H + 4 + max(len(plugs), len(sockets)) * ROW_H + 8
            painter.setPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED))
            for index, line in enumerate(visible_summary(self.node)):
                room = self._w - TEXT_LEFT() - 8
                painter.drawText(QtCore.QRectF(TEXT_LEFT(), top + index * SUMMARY_H, room, SUMMARY_H), QtCore.Qt.AlignmentFlag.AlignVCenter,
                                 painter.fontMetrics().elidedText(line, QtCore.Qt.TextElideMode.ElideRight, int(room)))
        if selected or self._hover_port is not None or self.override is not None:
            grip = self._grip_rect()
            painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED), 1.2))
            for step in (3, 6, 9):
                painter.drawLine(QtCore.QPointF(grip.right() - 2, grip.bottom() - step - 1), QtCore.QPointF(grip.right() - step - 1, grip.bottom() - 2))

    # ---- events ----------------------------------------------------------------------------

    def hoverMoveEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        port = self.port_at(event.pos())
        if port != self._hover_port:
            self._hover_port = port
            self.setToolTip(self.scene().describe_port(self.node.id, *port) if port else self.default_tip)
            self.scene().set_hover_port(self.node.id, port)
            self.update()
        if self._grip_rect().contains(event.pos()):
            self.setCursor(QtCore.Qt.CursorShape.SizeFDiagCursor)
        else:
            self.unsetCursor()
        super().hoverMoveEvent(event)

    def hoverLeaveEvent(self, event: QtWidgets.QGraphicsSceneHoverEvent) -> None:
        if self._hover_port is not None:
            self._hover_port = None
            self.setToolTip(self.default_tip)
            self.scene().set_hover_port(self.node.id, None)
            self.update()
        self.unsetCursor()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self._grip_rect().contains(event.pos()):
            self._resize = (event.pos(), QtCore.QSizeF(self._w, self._body))
            event.accept()
            return
        left = event.button() == QtCore.Qt.MouseButton.LeftButton and not event.modifiers() & QtCore.Qt.KeyboardModifier.AltModifier
        port = self.port_at(event.pos()) if left and self.node.kind in (rig_graph.MODULE, rig_graph.LAYOUT) else None
        if port is not None:
            self._connecting = True   # a drag from a port connects; a drag from anywhere else moves the node
            self.scene().begin_connect(self, *port)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        if self._resize is not None:
            start, size = self._resize
            delta = event.pos() - start
            self.set_override((size.width() + delta.x(), size.height() + delta.y()))
            self.scene().node_resized(self)
            event.accept()
            return
        if self._connecting:
            self.scene().update_connect(event.scenePos())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        if self._connecting:
            self._connecting = False
            self.scene().finish_connect(event.scenePos(), bool(event.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier))
            event.accept()
            return
        resized = self._resize is not None
        self._resize = None
        if not resized:
            super().mouseReleaseEvent(event)
        else:
            event.accept()
        if self.scene() is not None:
            self.scene().drag_finished()

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and self.scene() is not None:
            self.scene().node_moved(self)
        return super().itemChange(change, value)


class EdgeItem(QtWidgets.QGraphicsPathItem):
    """One colour per meaning, as in the mockup: grey is a DAG parent, dashed blue a matrix parent, amber a constraint driver."""

    def __init__(self, edge: rig_graph.Edge) -> None:
        super().__init__()
        self.edge = edge
        self.setZValue(Z_EDGE)
        if edge.kind in (rig_graph.DAG, rig_graph.MATRIX) and not edge.implicit:
            self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)   # click an edge, then Delete, to disconnect it
        else:
            self.setAcceptedMouseButtons(QtCore.Qt.MouseButton.NoButton)
        self.color = QtGui.QColor({rig_graph.DRIVER: theme.EDGE_DRIVER, rig_graph.MATRIX: theme.GRAPH_EDGE_MATRIX}.get(edge.kind, theme.GRAPH_EDGE))
        self.set_highlight(False)
        if edge.via_mirror:
            self.setToolTip("The template names the mirrored side. The edge goes to the authored module.")

    def set_highlight(self, hot: bool) -> None:
        color = QtGui.QColor(self.color)
        width = 1.6 if self.edge.kind == rig_graph.DRIVER else 1.3
        pen = QtGui.QPen(color.lighter(150) if hot else color, width + (1.5 if hot else 0))
        pen.setCosmetic(True)
        if self.edge.kind == rig_graph.MATRIX:
            pen.setStyle(QtCore.Qt.PenStyle.DashLine)
        self.setPen(pen)
        self.setZValue(Z_EDGE + (0.5 if hot else 0))

    def shape(self) -> QtGui.QPainterPath:
        stroker = QtGui.QPainterPathStroker()
        stroker.setWidth(12)   # a wider target than the line, so it can be clicked
        return stroker.createStroke(self.path())

    def set_ends(self, start: QtCore.QPointF, end: QtCore.QPointF) -> None:
        path = QtGui.QPainterPath(start)
        reach = max(40.0, abs(end.x() - start.x()) * 0.5)
        path.cubicTo(start.x() + reach, start.y(), end.x() - reach, end.y(), end.x(), end.y())
        self.setPath(path)


class GroupItem(QtWidgets.QGraphicsObject):
    """A named group of nodes. Expanded it is a frame behind its members (its label is the handle); collapsed it is one stacked
    node that stands for them, and moving it moves them."""

    def __init__(self, group: layout.Group) -> None:
        super().__init__()
        self.group = group
        self.frame = QtCore.QRectF()
        self.last_pos = QtCore.QPointF()   # where the scene last saw it, to move the members by the difference
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setAcceptHoverEvents(True)
        self.set_collapsed(group.collapsed)

    def set_collapsed(self, collapsed: bool) -> None:
        self.prepareGeometryChange()
        self.group.collapsed = collapsed
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable, collapsed)
        self.setZValue(Z_NODE if collapsed else Z_FRAME)
        self.setToolTip(f"{self.group.name}: {len(self.group.members)} nodes. Double-click to " + ("expand." if collapsed else "collapse."))
        self.update()

    def set_frame(self, rect: QtCore.QRectF) -> None:
        """The scene rectangle around the members, for the expanded frame."""
        self.prepareGeometryChange()
        self.frame = rect.adjusted(-14, -30, 14, 14)
        self.setPos(self.frame.topLeft())
        self.frame.moveTopLeft(QtCore.QPointF(0, 0))

    def width(self) -> float:
        return GROUP_W

    def boundingRect(self) -> QtCore.QRectF:
        if self.group.collapsed:
            return QtCore.QRectF(-3, -3, GROUP_W + 12, GROUP_H + 12)
        return self.frame.adjusted(-2, -2, 2, 2)

    def label_rect(self) -> QtCore.QRectF:
        return QtCore.QRectF(0, 0, min(max(self.frame.width(), 80), 220), 26)

    def shape(self) -> QtGui.QPainterPath:
        path = QtGui.QPainterPath()
        path.addRect(QtCore.QRectF(0, 0, GROUP_W, GROUP_H) if self.group.collapsed else self.label_rect())
        return path

    def port_pos(self, outgoing: bool) -> QtCore.QPointF:
        return self.mapToScene(QtCore.QPointF(GROUP_W if outgoing else 0.0, GROUP_H / 2))

    def paint(self, painter: QtGui.QPainter, option, widget=None) -> None:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setFont(node_font())
        select = QtGui.QColor(theme.GRAPH_SELECT)
        border = QtGui.QColor(theme.GRAPH_NODE_BORDER)
        selected = self.isSelected()
        if self.group.collapsed:
            for offset in (8, 4, 0):
                painter.setPen(QtGui.QPen(border, 1))
                painter.setBrush(QtGui.QColor(theme.GRAPH_NODE_BODY))
                painter.drawRoundedRect(QtCore.QRectF(offset, offset, GROUP_W, GROUP_H), RADIUS, RADIUS)
            painter.setPen(QtGui.QPen(select if selected else border, 2 if selected else 1))
            painter.setBrush(QtGui.QColor(theme.GRAPH_NODE_BODY))
            painter.drawRoundedRect(QtCore.QRectF(0, 0, GROUP_W, GROUP_H), RADIUS, RADIUS)
            painter.setPen(QtGui.QColor(theme.GRAPH_TEXT))
            painter.drawText(QtCore.QRectF(12, 4, GROUP_W - 20, 18), QtCore.Qt.AlignmentFlag.AlignVCenter, self.group.name)
            painter.setPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED))
            painter.drawText(QtCore.QRectF(12, 22, GROUP_W - 20, 18), QtCore.Qt.AlignmentFlag.AlignVCenter, f"{len(self.group.members)} nodes")
            painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_PORT_LINE), 1.2))
            painter.setBrush(QtGui.QColor(theme.GRAPH_PORT_FILL))
            painter.drawEllipse(QtCore.QPointF(0, GROUP_H / 2), PORT_R, PORT_R)
            painter.setBrush(QtGui.QColor(theme.GRAPH_PORT_LINE))
            painter.drawEllipse(QtCore.QPointF(GROUP_W, GROUP_H / 2), PORT_R, PORT_R)
            return
        tint = QtGui.QColor(theme.GRAPH_SELECT)
        tint.setAlpha(18 if not selected else 40)
        pen = QtGui.QPen(QtGui.QColor(theme.GRAPH_SELECT), 1, QtCore.Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(tint)
        painter.drawRoundedRect(self.frame, 8, 8)
        painter.setPen(QtGui.QColor(theme.GRAPH_TEXT))
        painter.drawText(self.label_rect().adjusted(10, 0, 0, 0), QtCore.Qt.AlignmentFlag.AlignVCenter, self.group.name)

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and self.scene() is not None and self.group.collapsed:
            self.scene().group_moved(self)
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        if self.scene() is not None:
            self.scene().drag_finished()

    def mouseDoubleClickEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        if self.scene() is not None:
            self.scene().toggle_group(self.group.name)
