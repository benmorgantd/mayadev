"""The graphics items of the node graph: a node, a constraint pill on a module, an edge and a group.

A node is as wide and as tall as its text needs in its collapse mode (`fit_size`), and the user can make it larger from the grip in
its bottom right corner but never smaller than its text. Plugs (what a module takes its parent from) are drawn as hollow circles on the
left edge, sockets (what other modules parent to) as filled circles in the module's colour on the right edge.
"""

from __future__ import annotations

import math
import re
import typing
import zlib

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
PIP = 5.0          # the marks beside a port's name that say what it can be used for (a DAG or matrix parent, a constraint driver or target)
RADIUS = 4.0      # a node's corner
STRIPE_W = 5.0     # the module-type stripe on a node's left edge
PORT_GAP = 28.0       # between the longest plug name and the longest socket name on one row
GRIP = 12.0
GROUP_W = 172.0
GROUP_H = 44.0
COLUMN_GAP = 133.0    # auto layout: between the widest node of a column and the next, room to see and drag the connections
ROW_GAP = 36.0        # auto layout: between two nodes of a column
Z_FRAME, Z_EDGE, Z_NODE = -5.0, -1.0, 0.0
EDGE_FADED_OPACITY = 0.5          # an implicit wire whose module is not selected
DRIVER_FADED_OPACITY = 0.25       # a constraint driver wire whose constraint or module is not selected


def color_key(node: rig_graph.Node) -> str:
    if node.kind == rig_graph.LAYOUT:
        return "Layout"
    if node.kind == rig_graph.CONSTRAINT:
        return "Constraint"
    return node.type if node.type in theme.NODE_COLORS else "Unknown"


def color_of(node: rig_graph.Node) -> QtGui.QColor:
    if node.kind == rig_graph.MODULE and node.type and node.type not in theme.NODE_COLORS:
        return QtGui.QColor(theme.MODULE_FALLBACK_COLORS[zlib.crc32(node.type.encode()) % len(theme.MODULE_FALLBACK_COLORS)])
    return QtGui.QColor(theme.NODE_COLORS[color_key(node)])


BASE_FONT_HEIGHT = 16.0   # the line height of the theme's 9 pt font on a 96 dpi screen: the size the constants above are drawn for
_BASE = {"MIN_W": MIN_W, "MAX_FIT_W": MAX_FIT_W, "HEADER_H": HEADER_H, "ROW_H": ROW_H, "SUMMARY_H": SUMMARY_H, "PILL_H": PILL_H, "PILL_GAP": PILL_GAP,
         "PAD": PAD, "PORT_R": PORT_R, "PIP": PIP, "STRIPE_W": STRIPE_W, "PORT_GAP": PORT_GAP, "GRIP": GRIP, "GROUP_W": GROUP_W, "GROUP_H": GROUP_H,
         "COLUMN_GAP": COLUMN_GAP, "ROW_GAP": ROW_GAP}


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


def marks_width() -> float:
    """The room a port row keeps between its circle and its name for the two marks (parent, constraint), whether it has them or not, so the names line up."""
    return 2 * PIP + 3 + 5


def uses_of(node: rig_graph.Node, outgoing: bool, name: str) -> tuple[str, ...]:
    """What the port can be used for (DAG, MATRIX, CONSTRAINT), from the schema. A port the schema does not list (a typed ref) says nothing."""
    port = node.port_info.get((outgoing, name))
    return rig_graph.port_uses(port) if port is not None else ()


def paint_pip(painter: QtGui.QPainter, centre: QtCore.QPointF, use: str, bright: bool = True) -> None:
    """One mark: a solid grey square for a DAG parent, an outlined blue square for a matrix parent that is only that, an amber diamond for a
    constraint. `bright` is for one the template uses; the others are drawn quieter."""
    color = QtGui.QColor(theme.PORT_USE_COLORS[use])
    color.setAlpha(255 if bright else 105)
    half = PIP / 2
    if use == rig_graph.CONSTRAINT:
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(color)
        reach = half * 1.3
        painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(centre.x(), centre.y() - reach), QtCore.QPointF(centre.x() + reach, centre.y()),
                                             QtCore.QPointF(centre.x(), centre.y() + reach), QtCore.QPointF(centre.x() - reach, centre.y())]))
    elif use == rig_graph.MATRIX:
        painter.setPen(QtGui.QPen(color, 1.3))
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawRect(QtCore.QRectF(centre.x() - half, centre.y() - half, PIP, PIP))
    else:
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawRect(QtCore.QRectF(centre.x() - half, centre.y() - half, PIP, PIP))


def paint_marks(painter: QtGui.QPainter, left: float, y: float, uses: tuple[str, ...], used: set[str]) -> None:
    """The two marks of a port with its circle: first the parent one (a DAG parent when it can be, else a matrix-only one), then the
    constraint one. A port that cannot be either leaves its place empty."""
    parent = rig_graph.DAG if rig_graph.DAG in uses else (rig_graph.MATRIX if rig_graph.MATRIX in uses else "")
    if parent:
        paint_pip(painter, QtCore.QPointF(left + PIP / 2, y), parent, bool(used & {rig_graph.DAG, rig_graph.MATRIX}))
    if rig_graph.CONSTRAINT in uses:
        paint_pip(painter, QtCore.QPointF(left + PIP + 3 + PIP / 2, y), rig_graph.CONSTRAINT, rig_graph.CONSTRAINT in used)


def icon_size() -> float:
    """The side of the type icon in a node's title bar."""
    return HEADER_H - 9


def title_left() -> float:
    """Where a node's title starts: after the stripe and the type icon."""
    return STRIPE_W + 6 + icon_size() + 5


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


class Row(typing.NamedTuple):
    """A row of one column of a node's ports: a port, or the row that folds a family of numbered ports (index_0.., bind_0..) under it."""
    kind: str                    # "port" or "family"
    name: str                    # the port's name, or the family's prefix (`bind`)
    members: tuple = ()          # a family's ports
    open: bool = True            # a family's members are drawn under it


FAMILY_MIN = 3      # numbered ports fold under one row when a node has this many
FAMILY_INDENT = 10.0
FAMILY_PORT = re.compile(r"^([A-Za-z]+)_(\d+)$")   # a numbered port, `<prefix>_<n>`: what the schema calls a family
MATRIX_ONLY_TAG = "matrix only"


def _rows_of(node: rig_graph.Node, names: list[str], connected: list[str], groups: dict[str, bool]) -> list[Row]:
    families: dict[str, list[str]] = {}
    for name in names:
        match = FAMILY_PORT.match(name)
        if match:
            families.setdefault(match.group(1), []).append(name)
    families = {prefix: members for prefix, members in families.items() if len(members) >= FAMILY_MIN}
    rows: list[Row] = []
    done: set[str] = set()
    for name in names:
        match = FAMILY_PORT.match(name)
        prefix = match.group(1) if match else None
        if prefix not in families:
            rows.append(Row("port", name))
        elif prefix not in done:
            done.add(prefix)
            members = tuple(families[prefix])
            opened = groups.get(f"{node.id}/{prefix}", any(member in connected for member in members))
            rows.append(Row("family", prefix, members, opened))
            if opened:
                rows.extend(Row("port", member) for member in members)
    return rows


def port_rows(node: rig_graph.Node, mode: str, groups: dict[str, bool] | None = None) -> tuple[list[Row], list[Row]]:
    """The (plug rows, socket rows) a node draws in `mode`: its shown ports, with the numbered ones folded under a row of their own."""
    plugs, sockets = shown_ports(node, mode)
    groups = groups or {}
    return _rows_of(node, plugs, node.plugs, groups), _rows_of(node, sockets, node.sockets, groups)


def colhead_h() -> float:
    """The strip above the ports that says which column holds the child plugs and which the sockets."""
    return ROW_H * 0.85


def ports_top(has_ports: bool) -> float:
    return HEADER_H + 4 + (colhead_h() if has_ports else 0.0)


def port_role(node: rig_graph.Node, outgoing: bool, name: str) -> str:
    """What a port is, from the schema, for its colour: chain, control, bind, ik, aim, matrix or other. A plug with no control only says
    where a matrix comes from, so it is `matrix`."""
    port = node.port_info.get((outgoing, name))
    if port is None:
        return "other"
    return "matrix" if port.matrix_only and not outgoing else port.role


def row_label(node: rig_graph.Node, row: Row, outgoing: bool, mode: str) -> tuple[str, str]:
    """(the name drawn at the port, a word for what it is). The word is shown in full mode only."""
    if row.kind == "family":
        return f"{row.name}_<n>  ({len(row.members)})", ""
    if mode != layout.FULL:
        return row.name, ""
    port = node.port_info.get((outgoing, row.name))
    if port is None:
        return row.name, ""
    if (outgoing, row.name) in node.locked:
        return row.name, f"needs {node.locked[(outgoing, row.name)]}"
    tag = MATRIX_ONLY_TAG if port.matrix_only and not outgoing else port.tag
    lead = row.name.lower() + " "
    return row.name, tag[len(lead):] if tag.lower().startswith(lead) else tag   # `settings` + `settings control` reads `settings control`


def row_text_width(node: rig_graph.Node, row: Row, outgoing: bool, mode: str) -> float:
    name, tag = row_label(node, row, outgoing, mode)
    width = text_width(name) + (8 + text_width(tag) if tag else 0.0)
    if row.kind == "family":
        width += 16   # the arrow
    if row.kind == "port":
        width += marks_width() + (FAMILY_INDENT if FAMILY_PORT.match(row.name) else 0.0)
    return width


def body_height(node: rig_graph.Node, mode: str, groups: dict[str, bool] | None = None) -> float:
    """A node's box without its pills, for the text it shows in `mode`."""
    if mode == layout.MINIMAL:
        return HEADER_H + 4
    plugs, sockets = port_rows(node, mode, groups)
    rows = max(len(plugs), len(sockets))
    height = ports_top(bool(rows)) + rows * ROW_H + 4
    if mode == layout.FULL and node.summary:
        height += 8 + len(visible_summary(node)) * SUMMARY_H
    return height


def fit_size(node: rig_graph.Node, mode: str, groups: dict[str, bool] | None = None) -> tuple[float, float]:
    """The smallest box that shows all the text of the node in `mode`."""
    width = text_width(node.id) + title_left() + 16 + (20 if node.errors else 0)
    if mode != layout.MINIMAL:
        plug_rows, socket_rows = port_rows(node, mode, groups)
        plugs = max((row_text_width(node, row, False, mode) for row in plug_rows), default=0.0)
        sockets = max((row_text_width(node, row, True, mode) for row in socket_rows), default=0.0)
        if plugs or sockets:
            width = max(width, TEXT_LEFT() + plugs + PORT_GAP + sockets + 10, TEXT_LEFT() + text_width("child plugs") + PORT_GAP + text_width("sockets") + 10)
        if mode == layout.FULL and node.summary:
            width = max(width, TEXT_LEFT() + 8 + max(text_width(line) for line in visible_summary(node)))
    return float(math.ceil(min(max(width, MIN_W), MAX_FIT_W))), body_height(node, mode, groups)


def box_size(node: rig_graph.Node, mode: str, override: tuple[float, float] | None = None, groups: dict[str, bool] | None = None) -> tuple[float, float]:
    """The node's box: its text size, or the size the user dragged it to when that is larger."""
    width, height = fit_size(node, mode, groups)
    if override:
        width, height = max(width, override[0]), max(height, override[1])
    return width, height


def pills_height(count: int) -> float:
    return 4 + count * (PILL_H + PILL_GAP) - PILL_GAP if count else 0.0


def node_height(node: rig_graph.Node, mode: str, pill_count: int, override: tuple[float, float] | None = None, groups: dict[str, bool] | None = None) -> float:
    """The height the layout reserves: the box and the pills under it."""
    return box_size(node, mode, override, groups)[1] + pills_height(pill_count)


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

    def __init__(self, node: rig_graph.Node, mode: str, pills: list[rig_graph.Node], override: tuple[float, float] | None = None,
                 port_groups: dict[str, bool] | None = None) -> None:
        super().__init__()
        self.node = node
        self.mode = mode
        self.override = override
        self.port_groups = dict(port_groups or {})   # which folded families of numbered ports are open (the layout state's)
        self.pill_items: list[PillItem] = []
        self._hover_port: tuple[bool, str] | None = None
        self.drop_port: tuple[bool, str] | None = None   # while a connection is dragged: the port the cursor is on (it takes the drop)
        self.drop_node = False                           # ... the node the cursor is on, which offers a list of ports when no port is hit
        self.drag_port: tuple[bool, str] | None = None   # ... the port the connection is dragged from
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
        self._w, self._body = box_size(self.node, self.mode, self.override, self.port_groups)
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
            plug_rows, socket_rows = port_rows(self.node, self.mode, self.port_groups)
            rows = socket_rows if outgoing else plug_rows
            top = ports_top(bool(max(len(plug_rows), len(socket_rows))))
            for index, row in enumerate(rows):
                if (row.kind == "port" and row.name == port) or (row.kind == "family" and not row.open and port in row.members):
                    y = top + index * ROW_H + ROW_H / 2   # a port folded under its family is reached at the family's row
                    break
        return self.mapToScene(QtCore.QPointF(self._w if outgoing else 0.0, y))

    def row_at(self, pos: QtCore.QPointF) -> tuple[bool, Row] | None:
        """(outgoing, row) of the port or family row under `pos` (item coordinates): the left half is the plugs, the right the sockets."""
        if self.mode == layout.MINIMAL:
            return None
        plug_rows, socket_rows = port_rows(self.node, self.mode, self.port_groups)
        top = ports_top(bool(max(len(plug_rows), len(socket_rows))))
        outgoing = pos.x() > self._w / 2
        rows = socket_rows if outgoing else plug_rows
        index = int((pos.y() - top) // ROW_H)
        if pos.y() >= top and 0 <= index < len(rows):
            return outgoing, rows[index]
        return None

    def port_at(self, pos: QtCore.QPointF) -> tuple[bool, str] | None:
        """(outgoing, name) of the port row under `pos` (item coordinates) when it is near that port, else None."""
        found = self.row_at(pos)
        if found is None or found[1].kind != "port":
            return None
        outgoing = found[0]
        return (outgoing, found[1].name) if (pos.x() >= self._w - 24 if outgoing else pos.x() <= 24) else None

    def set_drop(self, port: tuple[bool, str] | None, node: bool, drag: tuple[bool, str] | None = None) -> None:
        """What a connection being dragged is over on this node, so the user sees what the drop connects to."""
        if (port, node, drag) != (self.drop_port, self.drop_node, self.drag_port):
            self.drop_port, self.drop_node, self.drag_port = port, node, drag
            self.update()

    def _paint_plug(self, painter: QtGui.QPainter, point: QtCore.QPointF, hot: bool = False, role: str = "chain") -> None:
        """A plug (it takes a parent) is a hollow circle, ringed in the colour of what it is."""
        color = QtGui.QColor(theme.PORT_ROLE_COLORS.get(role, theme.GRAPH_PORT_LINE))
        painter.setPen(QtGui.QPen(color, 1.6))
        painter.setBrush(color if hot else QtGui.QColor(theme.GRAPH_PORT_FILL))
        painter.drawEllipse(point, PORT_R + (1.5 if hot else 0), PORT_R + (1.5 if hot else 0))

    def _paint_socket(self, painter: QtGui.QPainter, point: QtCore.QPointF, hot: bool = False, role: str = "chain") -> None:
        """A socket (children take their parent from it) is the same circle, filled in the colour of what it is."""
        color = QtGui.QColor(theme.PORT_ROLE_COLORS.get(role, theme.GRAPH_PORT_LINE))
        painter.setPen(QtGui.QPen(color.lighter(130) if hot else color, 1.6))
        painter.setBrush(color)
        painter.drawEllipse(point, PORT_R + (1.5 if hot else 0), PORT_R + (1.5 if hot else 0))

    def _paint_family(self, painter: QtGui.QPainter, row: Row, outgoing: bool, y: float, detail: float) -> None:
        """The row that folds numbered ports: an arrow (right when folded, down when open), the family's name and how many it holds."""
        shade = QtGui.QColor(theme.GRAPH_TEXT_MUTED)
        shade.setAlpha(26)
        painter.fillRect(QtCore.QRectF(STRIPE_W + 2, y + 1, self._w - STRIPE_W - 4, ROW_H - 2), shade)
        if detail <= 0.45:
            return
        name, _tag = row_label(self.node, row, outgoing, self.mode)
        x = TEXT_LEFT() if not outgoing else self._w / 2 + 6
        pen = QtGui.QPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED), 1.5)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        centre = QtCore.QPointF(x + 5, y + ROW_H / 2)
        r = 3.0
        points = ([(-r / 2, -r), (r / 2, 0), (-r / 2, r)] if not row.open else [(-r, -r / 2), (0, r / 2), (r, -r / 2)])
        painter.drawPolyline([QtCore.QPointF(centre.x() + dx, centre.y() + dy) for dx, dy in points])
        painter.setPen(QtGui.QColor(theme.PORT_ROLE_COLORS.get(port_role(self.node, outgoing, row.members[0]), theme.GRAPH_TEXT_MUTED)))
        painter.drawText(QtCore.QRectF(x + 16, y, self._w / 2 - 22, ROW_H), QtCore.Qt.AlignmentFlag.AlignVCenter, name)

    # ---- painting --------------------------------------------------------------------------

    def paint(self, painter: QtGui.QPainter, option, widget=None) -> None:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setFont(node_font())
        detail = option.levelOfDetailFromTransform(painter.worldTransform())
        rect = QtCore.QRectF(0, 0, self._w, self._body)
        selected = self.isSelected()
        edge = QtGui.QColor(theme.GRAPH_SELECT if selected or self.drop_node else (theme.GRAPH_ERROR if self.node.errors else theme.GRAPH_NODE_BORDER))
        painter.setPen(QtGui.QPen(edge, 2 if selected or self.node.errors or self.drop_node else 1))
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
            left = title_left()
            title_width = self._w - left - 8 - (18 if self.node.errors else 0)
            theme.paint_node_icon(painter, "Layout" if self.node.kind == rig_graph.LAYOUT else self.node.type,
                                  QtCore.QRectF(STRIPE_W + 6, (HEADER_H - icon_size()) / 2, icon_size(), icon_size()), self.color.lighter(135))
            painter.setPen(QtGui.QColor(theme.GRAPH_TEXT))
            painter.drawText(QtCore.QRectF(left, 0, title_width, HEADER_H), QtCore.Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(self.node.id, QtCore.Qt.TextElideMode.ElideRight, int(title_width)))
        if self.node.errors:
            painter.setBrush(QtGui.QColor(theme.GRAPH_ERROR))
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.drawEllipse(QtCore.QPointF(self._w - 12, HEADER_H / 2), 6, 6)
            painter.setPen(QtGui.QColor(theme.Palette.accent_text))
            painter.drawText(QtCore.QRectF(self._w - 18, 0, 12, HEADER_H), QtCore.Qt.AlignmentFlag.AlignCenter, "!")
        if self.mode == layout.MINIMAL:
            self._paint_plug(painter, QtCore.QPointF(0, HEADER_H / 2), self.drop_node and not (self.drag_port and not self.drag_port[0]))
            self._paint_socket(painter, QtCore.QPointF(self._w, HEADER_H / 2), self.drop_node and not (self.drag_port and self.drag_port[0]))
            return
        muted = QtGui.QColor(theme.GRAPH_TEXT_MUTED)
        dim = QtGui.QColor(theme.GRAPH_TEXT_MUTED)
        dim.setAlpha(150)
        plug_rows, socket_rows = port_rows(self.node, self.mode, self.port_groups)
        count = max(len(plug_rows), len(socket_rows))
        top = ports_top(bool(count))
        if count and detail > 0.45:   # which column is which
            painter.setPen(dim)
            painter.drawText(QtCore.QRectF(TEXT_LEFT(), HEADER_H, self._w / 2, colhead_h() + 4), QtCore.Qt.AlignmentFlag.AlignVCenter, "child plugs")
            painter.drawText(QtCore.QRectF(self._w / 2 - 10, HEADER_H, self._w / 2, colhead_h() + 4),
                             QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignRight, "sockets")
        for outgoing, rows in ((False, plug_rows), (True, socket_rows)):
            for index, row in enumerate(rows):
                y = top + index * ROW_H
                if row.kind == "family":
                    self._paint_family(painter, row, outgoing, y, detail)
                    continue
                port = (outgoing, row.name)
                if self.drop_port == port:   # the row the drop would connect to is lit
                    lit = QtGui.QColor(theme.GRAPH_SELECT)
                    lit.setAlpha(70)
                    painter.fillRect(QtCore.QRectF(STRIPE_W, y, self._w - STRIPE_W, ROW_H), lit)
                role = port_role(self.node, outgoing, row.name)
                hot = self._hover_port == port or self.drop_port == port or self.drag_port == port
                point = QtCore.QPointF(self._w if outgoing else 0.0, y + ROW_H / 2)
                locked = port in self.node.locked
                painter.setOpacity(0.45 if locked else 1.0)   # a port the module has only with an argument on is drawn quiet
                (self._paint_socket if outgoing else self._paint_plug)(painter, point, hot, role)
                if detail <= 0.45:
                    painter.setOpacity(1.0)
                    continue
                name, tag = row_label(self.node, row, outgoing, self.mode)
                indent = FAMILY_INDENT if FAMILY_PORT.match(row.name) else 0.0
                flags = QtCore.Qt.AlignmentFlag.AlignVCenter | (QtCore.Qt.AlignmentFlag.AlignRight if outgoing else QtCore.Qt.AlignmentFlag.AlignLeft)
                name_width = text_width(name)
                marks_left = (self._w - 5 - indent - marks_width()) if outgoing else (TEXT_LEFT() + indent)   # a socket's end up between its name and its circle
                paint_marks(painter, marks_left, y + ROW_H / 2, uses_of(self.node, outgoing, row.name), self.node.port_used.get(port, set()))
                if outgoing:   # the name sits against the marks and the word for it is inside
                    right = self._w - 10 - indent - marks_width()
                    painter.setPen(muted)
                    painter.drawText(QtCore.QRectF(right - name_width - 2, y, name_width + 4, ROW_H), flags, name)
                    if tag:
                        painter.setPen(dim)
                        painter.drawText(QtCore.QRectF(right - name_width - 8 - text_width(tag) - 2, y, text_width(tag) + 4, ROW_H), flags, tag)
                else:
                    left = TEXT_LEFT() + indent + marks_width()
                    painter.setPen(muted)
                    painter.drawText(QtCore.QRectF(left, y, name_width + 4, ROW_H), flags, name)
                    if tag:
                        painter.setPen(dim)
                        painter.drawText(QtCore.QRectF(left + name_width + 8, y, text_width(tag) + 4, ROW_H), flags, tag)
                painter.setOpacity(1.0)
        if self.mode == layout.FULL and self.node.summary and detail > 0.45:
            top = top + count * ROW_H + 8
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
        found = self.row_at(event.pos()) if left else None
        if found is not None and found[1].kind == "family":
            self.scene().toggle_family(self.node.id, found[1])   # a click on a folded row of numbered ports opens or folds it
            event.accept()
            return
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

    def set_faded(self, faded: bool) -> None:
        """A quiet wire until what it belongs to is selected, so the many constraint and implicit wires do not crowd the graph. A
        constraint driver wire is quieter than an implicit one."""
        quiet = DRIVER_FADED_OPACITY if self.edge.kind == rig_graph.DRIVER else EDGE_FADED_OPACITY
        self.setOpacity(quiet if faded else 1.0)

    def set_highlight(self, hot: bool) -> None:
        color = QtGui.QColor(self.color)
        width = 1.6 if self.edge.kind == rig_graph.DRIVER else 1.3
        pen = QtGui.QPen(color.lighter(150) if hot else color, width + (1.5 if hot else 0))
        pen.setCosmetic(True)
        if self.edge.kind == rig_graph.MATRIX:
            pen.setStyle(QtCore.Qt.PenStyle.DashLine)
        self.setPen(pen)
        self.setZValue(Z_EDGE + (0.5 if hot else 0))

    def paint(self, painter: QtGui.QPainter, option, widget=None) -> None:
        """The wire only. A selected path item would also draw the dashed box of its bounding rectangle; the highlight (`set_highlight`) is
        how a selected wire shows."""
        plain = QtWidgets.QStyleOptionGraphicsItem(option)
        plain.state &= ~(QtWidgets.QStyle.StateFlag.State_Selected | QtWidgets.QStyle.StateFlag.State_HasFocus)
        super().paint(painter, plain, widget)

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
        self._framing = False              # the scene is fitting the frame to its members: that is not the user moving the group
        self._on_chevron = False
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)   # by its label when expanded, by its card when collapsed
        self.setAcceptHoverEvents(True)
        self.set_collapsed(group.collapsed)

    def set_collapsed(self, collapsed: bool) -> None:
        self.prepareGeometryChange()
        self.group.collapsed = collapsed
        self.setZValue(Z_NODE if collapsed else Z_FRAME)
        self.setToolTip(f"{self.group.name}: {len(self.group.members)} nodes. Drag the " + ("card" if collapsed else "label") + " to move them. Click the arrow "
                        "or double-click to " + ("expand." if collapsed else "collapse."))
        self.update()

    def set_frame(self, rect: QtCore.QRectF) -> None:
        """The scene rectangle around the members, for the expanded frame."""
        self._framing = True
        try:
            self.prepareGeometryChange()
            self.frame = rect.adjusted(-14, -30, 14, 14)
            self.setPos(self.frame.topLeft())
            self.frame.moveTopLeft(QtCore.QPointF(0, 0))
            self.last_pos = self.pos()
        finally:
            self._framing = False

    def chevron_rect(self) -> QtCore.QRectF:
        """The arrow that collapses or expands the group, at the left of its label or card."""
        return QtCore.QRectF(2, 2, 22, 22)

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
            self._paint_chevron(painter, True)
            painter.setPen(QtGui.QColor(theme.GRAPH_TEXT))
            painter.drawText(QtCore.QRectF(26, 4, GROUP_W - 34, 18), QtCore.Qt.AlignmentFlag.AlignVCenter, self.group.name)
            painter.setPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED))
            painter.drawText(QtCore.QRectF(26, 22, GROUP_W - 34, 18), QtCore.Qt.AlignmentFlag.AlignVCenter, f"{len(self.group.members)} nodes")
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
        self._paint_chevron(painter, False)
        painter.setPen(QtGui.QColor(theme.GRAPH_TEXT))
        painter.drawText(self.label_rect().adjusted(26, 0, 0, 0), QtCore.Qt.AlignmentFlag.AlignVCenter, self.group.name)

    def _paint_chevron(self, painter: QtGui.QPainter, collapsed: bool) -> None:
        """An arrow right when collapsed (click to expand), down when expanded."""
        box = self.chevron_rect()
        centre = box.center()
        pen = QtGui.QPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED), 1.6)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        r = 4.0
        points = ([(-r / 2, -r), (r / 2, 0), (-r / 2, r)] if collapsed else [(-r, -r / 2), (0, r / 2), (r, -r / 2)])
        painter.drawPolyline([QtCore.QPointF(centre.x() + x, centre.y() + y) for x, y in points])

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and self.scene() is not None and not self._framing:
            self.scene().group_moved(self)
        return super().itemChange(change, value)

    def mousePressEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self.chevron_rect().contains(event.pos()):
            self._on_chevron = True   # the arrow toggles on release and never drags
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        if self._on_chevron:
            self._on_chevron = False
            event.accept()
            if self.scene() is not None:
                self.scene().toggle_group(self.group.name)
            return
        super().mouseReleaseEvent(event)
        if self.scene() is not None:
            self.scene().drag_finished()

    def mouseDoubleClickEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        if self.scene() is not None:
            self.scene().toggle_group(self.group.name)


COMMENT_MIN = (80.0, 40.0)
COMMENT_HEAD = 20.0   # the strip of a framed comment that selects and moves it: the rest is left to the nodes behind it


class CommentItem(QtWidgets.QGraphicsObject):
    """A free note. Unframed it is a sticky note over the graph; framed it is a tinted rectangle behind the nodes, which only its top
    strip and its corner grip take the mouse in, so the nodes and the empty graph inside it still work. It holds nothing: a group does."""

    def __init__(self, comment: layout.Comment) -> None:
        super().__init__()
        self.comment = comment
        self._resize: tuple[QtCore.QPointF, QtCore.QSizeF] | None = None
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setToolTip("Double-click to edit the text. Drag the corner to resize.")
        self.refresh()

    def refresh(self) -> None:
        """Takes the look from `comment`: size, tint, framed or not, and its text."""
        self.prepareGeometryChange()
        self.setZValue(Z_FRAME - 1 if self.comment.framed else Z_NODE + 0.5)
        self.update()

    def width(self) -> float:
        return self.comment.size[0]

    def size(self) -> tuple[float, float]:
        return self.comment.size

    def set_size(self, size: tuple[float, float]) -> None:
        self.prepareGeometryChange()
        self.comment.size = (max(size[0], COMMENT_MIN[0]), max(size[1], COMMENT_MIN[1]))
        self.update()

    def scene_rect(self) -> QtCore.QRectF:
        return self.mapRectToScene(QtCore.QRectF(0, 0, *self.comment.size))

    def grip_rect(self) -> QtCore.QRectF:
        width, height = self.comment.size
        return QtCore.QRectF(width - GRIP, height - GRIP, GRIP, GRIP)

    def boundingRect(self) -> QtCore.QRectF:
        return QtCore.QRectF(-2, -2, self.comment.size[0] + 4, self.comment.size[1] + 4)

    def shape(self) -> QtGui.QPainterPath:
        path = QtGui.QPainterPath()
        width, height = self.comment.size
        if self.comment.framed:
            path.addRect(QtCore.QRectF(0, 0, width, min(COMMENT_HEAD, height)))
            path.addRect(self.grip_rect())
        else:
            path.addRect(QtCore.QRectF(0, 0, width, height))
        return path

    def paint(self, painter: QtGui.QPainter, option, widget=None) -> None:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setFont(node_font())
        tint = QtGui.QColor(theme.GRAPH_COMMENT_COLORS.get(self.comment.color, theme.GRAPH_COMMENT_COLORS["yellow"]))
        selected = self.isSelected()
        width, height = self.comment.size
        body = QtCore.QRectF(0, 0, width, height)
        fill = QtGui.QColor(tint)
        fill.setAlpha(34 if self.comment.framed else 70)
        pen = QtGui.QPen(QtGui.QColor(theme.GRAPH_SELECT) if selected else tint, 2 if selected else 1)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(fill)
        painter.drawRoundedRect(body, RADIUS, RADIUS)
        if self.comment.framed:
            strip = QtGui.QColor(tint)
            strip.setAlpha(90)
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(strip)
            painter.drawRoundedRect(QtCore.QRectF(0, 0, width, min(COMMENT_HEAD, height)), RADIUS, RADIUS)
        painter.setPen(QtGui.QColor(theme.GRAPH_TEXT))
        flags = QtCore.Qt.TextFlag.TextWordWrap | QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignLeft
        top = 2.0 if self.comment.framed else PAD
        painter.drawText(body.adjusted(PAD, top, -PAD, -PAD), int(flags), self.comment.text)
        painter.setPen(QtGui.QPen(tint, 1.2))
        for step in (4.0, 8.0):   # the grip: two short diagonals in the corner
            painter.drawLine(QtCore.QPointF(width - step, height - 2), QtCore.QPointF(width - 2, height - step))

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and self.scene() is not None:
            self.scene().comment_moved(self)
        return super().itemChange(change, value)

    def mousePressEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self.grip_rect().contains(event.pos()):
            self._resize = (event.pos(), QtCore.QSizeF(*self.comment.size))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        if self._resize is not None:
            start, size = self._resize
            delta = event.pos() - start
            self.set_size((size.width() + delta.x(), size.height() + delta.y()))
            self.scene().comment_moved(self)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        self._resize = None
        super().mouseReleaseEvent(event)
        if self.scene() is not None:
            self.scene().drag_finished()

    def mouseDoubleClickEvent(self, event: QtWidgets.QGraphicsSceneMouseEvent) -> None:
        if self.scene() is not None:
            self.scene().commentEditRequested.emit(self.comment.id)
