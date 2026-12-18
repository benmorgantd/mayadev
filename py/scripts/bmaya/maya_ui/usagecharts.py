"""The painted widgets of the usage viewer (usageviewer.py): a line graph of uses per day, the session lanes, a treemap
of the editors and a row of pills. Qt only; the numbers come from bmaya.core.usage_report. Colours are the theme's.
"""

from __future__ import annotations

import datetime

from PySide6 import QtCore, QtGui, QtWidgets

from bmaya.core import usage_report
from bmaya.maya_ui import theme

EDITOR_COLORS = {"asset_editor": "#4d8fe0", "library": "#d9a441", "rig_template_editor": "#6fbf73",
                 "rig_panel": "#b07fd6", "skin_brush": "#e0875a", "tool": "#8b8f97"}
FALLBACK_COLORS = ("#2e9fc4", "#d4537e", "#9aa65a", "#c97fa5")
EDITOR_LABELS = {"tool": "Menu tools", "library": "Library", "rig_panel": "Rig Panel"}
PANEL = "#24262a"
PANEL_LINE = "#3f4248"
GRID = "#2b2d31"
AXIS = "#43464c"
LANE_HEIGHT = 26
LANE_LABEL_WIDTH = 100
NICE_STEPS_S = (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200)


def editor_color(editor: str) -> str:
    if editor in EDITOR_COLORS:
        return EDITOR_COLORS[editor]
    return FALLBACK_COLORS[sum(ord(letter) for letter in editor) % len(FALLBACK_COLORS)]


def editor_label(editor: str) -> str:
    return EDITOR_LABELS.get(editor) or editor.replace("_", " ").title()


def format_duration_ms(milliseconds: float) -> str:
    if milliseconds < 1000.0:
        return f"{milliseconds:.0f} ms"
    seconds = milliseconds / 1000.0
    if seconds < 10.0:
        return f"{seconds:.1f} s"
    if seconds < 60.0:
        return f"{seconds:.0f} s"
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} m {rest} s" if minutes < 60 else f"{minutes // 60} h {minutes % 60} m"


def format_minutes(minutes: float) -> str:
    if minutes < 1.0:
        return "under 1 min"
    return f"{minutes:.0f} min" if minutes < 90.0 else f"{minutes / 60.0:.1f} h"


def short_date(day: str) -> str:
    parsed = datetime.date.fromisoformat(day)
    return f"{parsed.strftime('%b')} {parsed.day}"


def nice_maximum(value: float) -> int:
    """The smallest 1, 2, 5 or 10 times a power of ten that holds value (a graph's top line)."""
    if value <= 1:
        return 1
    magnitude = 1
    while magnitude * 10 < value:
        magnitude *= 10
    for factor in (1, 2, 5, 10):
        if magnitude * factor >= value:
            return magnitude * factor
    return magnitude * 10


def _font(widget: QtWidgets.QWidget, points: int = 8) -> QtGui.QFont:
    font = QtGui.QFont(widget.font())
    font.setPointSize(points)
    return font


def _empty_text(painter: QtGui.QPainter, rect: QtCore.QRectF, text: str) -> None:
    painter.setPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED))
    painter.drawText(rect, QtCore.Qt.AlignmentFlag.AlignCenter, text)


class LineGraph(QtWidgets.QWidget):
    """Runs per day as a line over a faint area, the errors as a dashed red line, and a readout under the pointer."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._days: list[usage_report.DayCount] = []
        self._hover = -1
        self.setMouseTracking(True)
        self.setMinimumHeight(150)

    def set_days(self, days: list[usage_report.DayCount]) -> None:
        self._days = list(days)
        self._hover = -1
        self.update()

    def days(self) -> list[usage_report.DayCount]:
        return list(self._days)

    def _plot(self) -> QtCore.QRectF:
        """The plot area, inside margins sized to the font so the axis figures and dates are not cut off."""
        metrics = QtGui.QFontMetricsF(_font(self))
        left = metrics.horizontalAdvance("0000") + 10.0
        if self._days:
            top = nice_maximum(max([day.count for day in self._days] + [1]))
            left = max(left, metrics.horizontalAdvance(f"{top:g}") + 10.0)
        top_margin = metrics.height() + 6.0
        bottom_margin = metrics.height() + 12.0
        right = metrics.horizontalAdvance("0") + 6.0
        return QtCore.QRectF(left, top_margin, max(10.0, self.width() - left - right),
                             max(10.0, self.height() - top_margin - bottom_margin))

    def _x(self, index: int, plot: QtCore.QRectF) -> float:
        count = len(self._days)
        return plot.left() + (plot.width() * index / (count - 1) if count > 1 else plot.width() / 2.0)

    def _y(self, value: float, top: int, plot: QtCore.QRectF) -> float:
        return plot.bottom() - plot.height() * value / top

    def index_at(self, x: float) -> int:
        """The day nearest this x, or -1 without data."""
        if not self._days:
            return -1
        plot = self._plot()
        count = len(self._days)
        if count == 1:
            return 0
        return max(0, min(count - 1, round((x - plot.left()) / plot.width() * (count - 1))))

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        index = self.index_at(event.position().x())
        if index != self._hover:
            self._hover = index
            self.update()

    def leaveEvent(self, event: QtCore.QEvent) -> None:
        self._hover = -1
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setFont(_font(self))
        plot = self._plot()
        if not self._days or not any(day.count for day in self._days):
            _empty_text(painter, QtCore.QRectF(self.rect()), "No runs in this range")
            return
        top = nice_maximum(max(day.count for day in self._days))
        muted = QtGui.QColor(theme.GRAPH_TEXT_MUTED)
        text_height = painter.fontMetrics().height()
        for fraction in (0.0, 0.5, 1.0):
            y = self._y(top * fraction, top, plot)
            painter.setPen(QtGui.QPen(QtGui.QColor(AXIS if fraction == 0.0 else GRID), 1.0))
            painter.drawLine(QtCore.QPointF(plot.left(), y), QtCore.QPointF(plot.right(), y))
            painter.setPen(muted)
            painter.drawText(QtCore.QRectF(0, y - text_height / 2.0, plot.left() - 6, text_height),
                             QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter,
                             f"{top * fraction:g}")
        points = [QtCore.QPointF(self._x(index, plot), self._y(day.count, top, plot))
                  for index, day in enumerate(self._days)]
        accent = QtGui.QColor(theme.GRAPH_SELECT)
        area = QtGui.QPolygonF(points + [QtCore.QPointF(points[-1].x(), plot.bottom()),
                                         QtCore.QPointF(points[0].x(), plot.bottom())])
        fill = QtGui.QColor(accent)
        fill.setAlpha(28)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawPolygon(area)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        if any(day.errors for day in self._days):
            error_pen = QtGui.QPen(QtGui.QColor(theme.GRAPH_ERROR), 2.0, QtCore.Qt.PenStyle.CustomDashLine)
            error_pen.setDashPattern([1.0, 2.5])
            error_pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
            painter.setPen(error_pen)
            painter.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(self._x(index, plot), self._y(day.errors, top, plot))
                                                  for index, day in enumerate(self._days)]))
        line = QtGui.QPen(accent, 2.0)
        line.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        line.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        painter.setPen(line)
        painter.drawPolyline(QtGui.QPolygonF(points))
        painter.setPen(muted)
        date_width = painter.fontMetrics().horizontalAdvance("May 30") + 12.0
        painter.drawText(QtCore.QRectF(plot.left() - 10, plot.bottom() + 6, date_width, text_height),
                         QtCore.Qt.AlignmentFlag.AlignLeft, short_date(self._days[0].day))
        painter.drawText(QtCore.QRectF(plot.right() + 10 - date_width, plot.bottom() + 6, date_width, text_height),
                         QtCore.Qt.AlignmentFlag.AlignRight, short_date(self._days[-1].day))
        marked = self._hover if self._hover >= 0 else len(self._days) - 1
        painter.setPen(QtGui.QPen(QtGui.QColor(PANEL), 2.0))
        painter.setBrush(accent)
        painter.drawEllipse(points[marked], 4.0, 4.0)
        if self._hover >= 0:
            self._draw_readout(painter, plot, points[marked], self._days[marked])

    def _draw_readout(self, painter: QtGui.QPainter, plot: QtCore.QRectF, point: QtCore.QPointF,
                      day: usage_report.DayCount) -> None:
        painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED), 1.0, QtCore.Qt.PenStyle.DashLine))
        painter.drawLine(QtCore.QPointF(point.x(), plot.top() - 4), QtCore.QPointF(point.x(), plot.bottom()))
        text = f"{short_date(day.day)} · {day.count}" + (f" · {day.errors} errors" if day.errors else "")
        metrics = QtGui.QFontMetricsF(painter.font())
        width = metrics.horizontalAdvance(text) + 14.0
        box = QtCore.QRectF(min(max(point.x() - width / 2.0, 0.0), self.width() - width), 0.0, width,
                            metrics.height() + 2.0)
        painter.setPen(QtGui.QPen(QtGui.QColor(PANEL_LINE), 1.0))
        painter.setBrush(QtGui.QColor(theme.GRAPH_NODE_BODY))
        painter.drawRoundedRect(box, 3.0, 3.0)
        painter.setPen(QtGui.QColor(theme.GRAPH_TEXT))
        painter.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, text)


def axis_ticks(length_s: float) -> list[tuple[float, str]]:
    """About four steps along a session of this length: (seconds, label)."""
    step = next((item for item in NICE_STEPS_S if item * 4 >= length_s), NICE_STEPS_S[-1])
    ticks = []
    seconds = 0
    while seconds <= max(length_s, step):
        ticks.append((float(seconds), f"{seconds} s" if step < 60 else f"{seconds // 60} min"))
        seconds += step
    return ticks


class SessionLanes(QtWidgets.QWidget):
    """One lane a session: a dot a action at its time since the session began, coloured by editor. The first action is
    large and ringed, a failure is a hollow red dot. `hovered(lane, event)` follows the pointer (event is None over
    empty lane, lane is None outside the lanes)."""

    hovered = QtCore.Signal(object, object)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._lanes: list[usage_report.SessionLane] = []
        self._scale = 1.0
        self._hover: tuple[int, int] = (-1, -1)
        self.setMouseTracking(True)
        self.setMinimumHeight(80)

    def set_lanes(self, lanes: list[usage_report.SessionLane]) -> None:
        self._lanes = list(lanes)
        self._scale = max([lane.length_s for lane in lanes] + [1.0])
        self._hover = (-1, -1)
        self.setMinimumHeight(max(80, len(lanes) * LANE_HEIGHT + 30))
        self.update()

    def lanes(self) -> list[usage_report.SessionLane]:
        return list(self._lanes)

    def _x_of(self, seconds: float) -> float:
        return LANE_LABEL_WIDTH + (self.width() - LANE_LABEL_WIDTH - 14.0) * seconds / self._scale

    def _y_of(self, lane_index: int) -> float:
        return 14.0 + lane_index * LANE_HEIGHT

    def hit(self, x: float, y: float) -> tuple[int, int]:
        """(lane, event) under the point: the event within 8 pixels of it, or -1 for the event over a bare lane, and
        (-1, -1) outside the lanes."""
        lane_index = int((y - 14.0 + LANE_HEIGHT / 2.0) // LANE_HEIGHT)
        if not 0 <= lane_index < len(self._lanes):
            return -1, -1
        best, best_distance = -1, 8.0
        for index, event in enumerate(self._lanes[lane_index].events):
            distance = abs(self._x_of(event.offset_s) - x)
            if distance <= best_distance:
                best, best_distance = index, distance
        return lane_index, best

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        found = self.hit(event.position().x(), event.position().y())
        if found != self._hover:
            self._hover = found
            self.update()
            lane = self._lanes[found[0]] if found[0] >= 0 else None
            self.hovered.emit(lane, lane.events[found[1]] if lane is not None and found[1] >= 0 else None)

    def leaveEvent(self, event: QtCore.QEvent) -> None:
        self._hover = (-1, -1)
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setFont(_font(self))
        if not self._lanes:
            _empty_text(painter, QtCore.QRectF(self.rect()), "No sessions in this range")
            return
        muted = QtGui.QColor(theme.GRAPH_TEXT_MUTED)
        bottom = self._y_of(len(self._lanes)) - LANE_HEIGHT / 2.0
        for seconds, label in axis_ticks(self._scale):
            x = self._x_of(seconds)
            if x > self.width():
                break
            painter.setPen(QtGui.QPen(QtGui.QColor(GRID), 1.0))
            painter.drawLine(QtCore.QPointF(x, 4.0), QtCore.QPointF(x, bottom))
            painter.setPen(muted)
            painter.drawText(QtCore.QRectF(x - 30, bottom + 4, 60, 16), QtCore.Qt.AlignmentFlag.AlignCenter, label)
        for lane_index, lane in enumerate(self._lanes):
            y = self._y_of(lane_index)
            painter.setPen(muted)
            started = datetime.datetime.fromtimestamp(lane.start)
            painter.drawText(QtCore.QRectF(0, y - 8, LANE_LABEL_WIDTH - 8, 16),
                             QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter,
                             f"{started.strftime('%b')} {started.day} {started:%H:%M}")
            painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_PANEL_LINE), 1.0))
            painter.drawLine(QtCore.QPointF(LANE_LABEL_WIDTH, y), QtCore.QPointF(self._x_of(lane.length_s), y))
            for index, item in enumerate(lane.events):
                self._draw_dot(painter, QtCore.QPointF(self._x_of(item.offset_s), y), item, index == 0,
                               self._hover == (lane_index, index))

    def _draw_dot(self, painter: QtGui.QPainter, center: QtCore.QPointF, item: usage_report.LaneEvent, first: bool,
                  hovered: bool) -> None:
        color = QtGui.QColor(editor_color(item.action.split(".", 1)[0]))
        radius = 6.0 if first else 3.5
        if hovered:
            radius += 1.5
        if not item.ok:
            painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_ERROR), 2.0))
            painter.setBrush(QtGui.QColor(theme.GRAPH_BACKGROUND))
        elif first:
            painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_TEXT), 1.5))
            painter.setBrush(color)
        else:
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(color)
        painter.drawEllipse(center, radius, radius)


class Treemap(QtWidgets.QWidget):
    """The editors as tiles sized by their share: the busiest takes the left side, the others stack on the right."""

    MINIMUM_LEFT = 0.4
    MAXIMUM_LEFT = 0.62

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._shares: list[tuple[str, int]] = []
        self.setMinimumHeight(170)

    def set_shares(self, shares: list[tuple[str, int]]) -> None:
        self._shares = list(shares)
        self.update()

    def tiles(self) -> list[tuple[str, QtCore.QRectF]]:
        """(editor, rectangle) of every tile."""
        if not self._shares:
            return []
        area = QtCore.QRectF(self.rect()).adjusted(0, 0, 0, 0)
        gap = 3.0
        total = float(sum(count for _, count in self._shares))
        head, rest = self._shares[0], self._shares[1:]
        if not rest:
            return [(head[0], area)]
        left_width = area.width() * min(self.MAXIMUM_LEFT, max(self.MINIMUM_LEFT, head[1] / total))
        tiles = [(head[0], QtCore.QRectF(area.left(), area.top(), left_width - gap / 2.0, area.height()))]
        rest_total = float(sum(count for _, count in rest))
        y = area.top()
        for index, (editor, count) in enumerate(rest):
            height = area.height() * count / rest_total
            top = y + (gap / 2.0 if index else 0.0)
            tiles.append((editor, QtCore.QRectF(area.left() + left_width + gap / 2.0, top,
                                                area.width() - left_width - gap / 2.0,
                                                height - (gap / 2.0 if index else 0.0) - (gap / 2.0 if index < len(rest) - 1 else 0.0))))
            y += height
        return tiles

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        if not self._shares:
            _empty_text(painter, QtCore.QRectF(self.rect()), "No runs in this range")
            return
        total = float(sum(count for _, count in self._shares))
        counts = dict(self._shares)
        for editor, rect in self.tiles():
            color = QtGui.QColor(editor_color(editor))
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(rect, 4.0, 4.0)
            painter.setPen(color.darker(330))
            bold = _font(self, 9)
            bold.setWeight(QtGui.QFont.Weight.Medium)
            painter.setFont(bold)
            share = f"{counts[editor]:,} · {counts[editor] / total * 100:.0f}%"
            inner = rect.adjusted(8, 5, -8, -5)
            title_height = painter.fontMetrics().height()
            if rect.height() >= title_height * 2 + 16:
                painter.drawText(inner, QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignLeft,
                                 editor_label(editor))
                painter.setFont(_font(self, 8))
                painter.drawText(inner.adjusted(0, title_height + 2, 0, 0),
                                 QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignLeft, share)
            else:
                painter.drawText(inner, QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft,
                                 f"{editor_label(editor)}  {counts[editor] / total * 100:.0f}%")


class Bar(QtWidgets.QWidget):
    """A thin horizontal bar: a fraction of the width in a colour, over a dark track."""

    def __init__(self, fraction: float = 0.0, color: str = theme.GRAPH_SELECT,
                 parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._fraction = max(0.0, min(1.0, fraction))
        self._color = color
        self.setFixedHeight(4)

    def fraction(self) -> float:
        return self._fraction

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QColor(theme.GRAPH_BACKGROUND))
        painter.drawRoundedRect(QtCore.QRectF(self.rect()), 2.0, 2.0)
        painter.setBrush(QtGui.QColor(self._color))
        painter.drawRoundedRect(QtCore.QRectF(0, 0, self.width() * self._fraction, self.height()), 2.0, 2.0)


class PillRow(QtWidgets.QWidget):
    """Short labels with a muted figure, wrapped to the width."""

    HEIGHT = 24
    GAP = 8

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._items: list[tuple[str, str]] = []
        self.setMinimumHeight(self.HEIGHT)

    def set_items(self, items: list[tuple[str, str]]) -> None:
        self._items = list(items)
        self._relayout()
        self.update()

    def _boxes(self, width: float) -> list[QtCore.QRectF]:
        metrics = QtGui.QFontMetricsF(_font(self, 9))
        boxes, x, y = [], 0.0, 0.0
        for label, figure in self._items:
            box_width = metrics.horizontalAdvance(f"{label}  {figure}") + 20.0
            if x and x + box_width > width:
                x, y = 0.0, y + self.HEIGHT + 6.0
            boxes.append(QtCore.QRectF(x, y, box_width, self.HEIGHT))
            x += box_width + self.GAP
        return boxes

    def _relayout(self) -> None:
        boxes = self._boxes(max(self.width(), 200))
        self.setMinimumHeight(int(boxes[-1].bottom()) + 1 if boxes else self.HEIGHT)

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        self._relayout()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setFont(_font(self, 9))
        if not self._items:
            _empty_text(painter, QtCore.QRectF(self.rect()), "Nothing yet")
            return
        for (label, figure), box in zip(self._items, self._boxes(self.width())):
            painter.setPen(QtGui.QPen(QtGui.QColor(PANEL_LINE), 1.0))
            painter.setBrush(QtGui.QColor(theme.GRAPH_NODE_BODY))
            painter.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), box.height() / 2.0, box.height() / 2.0)
            painter.setPen(QtGui.QColor(theme.GRAPH_TEXT))
            text_width = QtGui.QFontMetricsF(painter.font()).horizontalAdvance(label)
            painter.drawText(box.adjusted(10, 0, 0, 0), QtCore.Qt.AlignmentFlag.AlignVCenter, label)
            painter.setPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED))
            painter.drawText(box.adjusted(10 + text_width + 6, 0, 0, 0), QtCore.Qt.AlignmentFlag.AlignVCenter, figure)
