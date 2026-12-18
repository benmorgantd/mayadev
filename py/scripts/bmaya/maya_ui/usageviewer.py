"""The Data Metrics Viewer: a window onto the local usage data (bmaya.core.usage, queried by bmaya.core.usage_report).

A search bar over a sidebar of every tool people ran, with its count; and four tabs beside it: Overview (what the
time was spent on and what a session starts with), Pain points (what is slow, repeated, retried or recurs as a
sequence, with the log warnings and errors people hit), Tool detail and Sessions (a lane for each session).

Qt only: it imports no Maya module, so it also runs on its own (python -m bmaya.maya_ui.usageviewer, which needs
PySide6). The file is opened read-only, and it is never created here.
"""

from __future__ import annotations

import datetime
import os
import pathlib
import sqlite3
import sys

from PySide6 import QtCore, QtGui, QtWidgets

from bmaya.core import textfilter, usage, usage_report
from bmaya.maya_ui import host, theme, usagecharts

OBJECT_NAME = "bmayaUsageViewer"
DEFAULT_SIZE = (1100, 720)
RANGES = (("7d", 7), ("30d", 30), ("All", None))
DEFAULT_DAYS = 30
SIDEBAR_WIDTH = 230
SIDEBAR_MINIMUM = 140
ROLE_ACTION = QtCore.Qt.ItemDataRole.UserRole.value
ROLE_COUNT = ROLE_ACTION + 1
ROLE_TAGS = ROLE_ACTION + 2
PAIN_FILTERS = (("All", ""), ("Slow", "slow"), ("Repeated", "repeated"), ("Retried", "retried"),
                ("Sequences", "sequence"))
TAG_STYLES = {   # tag: (fill, text, bar and edge)
    "slow": (theme.DARK.warning_fill, theme.DARK.warning_text, theme.DARK.warning),
    "repeated": ("#1f3047", "#7fb0ee", theme.GRAPH_SELECT),
    "sequence": ("#1f3047", "#7fb0ee", theme.GRAPH_SELECT),
    "retried": (theme.DARK.error_fill, theme.DARK.error_text, theme.DARK.error),
}
NOTE_REPEATED = "The ids don't record which file, so this can't tell the same asset from different ones."
NOTE_SEQUENCE = "Candidate for one button."
LOG_LIMIT = 15
DETAIL_GRAPH_MAX_HEIGHT = 260
GAPS_SHOWN = 2

_SHEET = f"""
QFrame#usagePanel {{ background: {usagecharts.PANEL}; border: 1px solid {usagecharts.PANEL_LINE}; border-radius: 6px; }}
QFrame#usageTile {{ background: {usagecharts.PANEL}; border: 1px solid {usagecharts.PANEL_LINE}; border-radius: 6px; }}
QLabel#panelTitle, QLabel#tileLabel, QLabel#muted {{ color: {theme.GRAPH_TEXT_MUTED}; }}
QLabel#tileValue {{ font-size: 15pt; font-weight: 500; }}
QLabel#heading {{ font-size: 11pt; font-weight: 500; }}
QPushButton#chip, QPushButton#range {{ border-radius: 9px; padding: 2px 9px; background: #2b2d31; color: {theme.GRAPH_TEXT_MUTED};
    border: none; }}
QPushButton#chip:checked {{ background: #1f3047; color: {theme.GRAPH_SELECT}; }}
QPushButton#range {{ border-radius: 4px; padding: 4px 10px; }}
QPushButton#range:checked {{ background: {theme.GRAPH_SELECT}; color: #ffffff; }}
QFrame#sidebar {{ background: {theme.SIDEBAR_BACKGROUND}; border-right: 1px solid {usagecharts.PANEL_LINE}; }}
QFrame#topBar {{ background: {theme.SIDEBAR_BACKGROUND}; border-bottom: 1px solid {usagecharts.PANEL_LINE}; }}
QListWidget#actionList {{ background: transparent; border: none; }}
QLabel#pill {{ border-radius: 9px; padding: 1px 8px; }}
"""


def open_database(path: str) -> sqlite3.Connection | None:
    """The usage file opened read-only, or None when it does not exist. Never creates it."""
    if not os.path.isfile(path):
        return None
    try:
        return sqlite3.connect(pathlib.Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=1.0)
    except sqlite3.Error:
        return None


def highlight_ranges(text: str, query: str) -> list[tuple[int, int]]:
    """The (start, end) spans of text that the words of query match, merged, for the sidebar's highlight."""
    spans = []
    lowered = text.lower()
    for word in textfilter.tokens(query):
        start = lowered.find(word)
        if start >= 0:
            spans.append((start, start + len(word)))
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


class FlowLayout(QtWidgets.QLayout):
    """Widgets in rows, wrapped to the width."""

    def __init__(self, parent: QtWidgets.QWidget | None = None, spacing: int = 4) -> None:
        super().__init__(parent)
        self._items: list[QtWidgets.QLayoutItem] = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QtWidgets.QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QtWidgets.QLayoutItem | None:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QtWidgets.QLayoutItem | None:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(QtCore.QRect(0, 0, width, 0), False)

    def setGeometry(self, rect: QtCore.QRect) -> None:
        super().setGeometry(rect)
        self._place(rect, True)

    def sizeHint(self) -> QtCore.QSize:
        return self.minimumSize()

    def minimumSize(self) -> QtCore.QSize:
        size = QtCore.QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _place(self, rect: QtCore.QRect, apply: bool) -> int:
        x, y, row = rect.x(), rect.y(), 0
        for item in self._items:
            size = item.sizeHint()
            if x > rect.x() and x + size.width() > rect.right():
                x, y, row = rect.x(), y + row + self.spacing(), 0
            if apply:
                item.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), size))
            x += size.width() + self.spacing()
            row = max(row, size.height())
        return y + row - rect.y()


class ActionDelegate(QtWidgets.QStyledItemDelegate):
    """A sidebar row: the id with the search words lit, its count, a tag, and a bar of its share of the busiest."""

    ROW_HEIGHT = 36

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self.query = ""
        self.maximum = 1

    def _font(self, base: QtGui.QFont) -> QtGui.QFont:
        font = QtGui.QFont(base)
        font.setPointSize(9)
        return font

    def sizeHint(self, option: QtWidgets.QStyleOptionViewItem, index: QtCore.QModelIndex) -> QtCore.QSize:
        """A row is the text line plus the bar under it, so a large font grows the row instead of clipping."""
        line = QtGui.QFontMetricsF(self._font(option.font)).height()
        return QtCore.QSize(option.rect.width(), max(self.ROW_HEIGHT, round(line + 18.0)))

    def paint(self, painter: QtGui.QPainter, option: QtWidgets.QStyleOptionViewItem, index: QtCore.QModelIndex) -> None:
        painter.save()
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        rect = QtCore.QRectF(option.rect)
        selected = bool(option.state & QtWidgets.QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QtWidgets.QStyle.StateFlag.State_MouseOver)
        if selected or hovered:
            painter.fillRect(rect, QtGui.QColor(theme.GRAPH_NODE_BODY if selected else theme.DARK.row_hover))
        if selected:
            painter.fillRect(QtCore.QRectF(rect.left(), rect.top(), 3.0, rect.height()), QtGui.QColor(theme.GRAPH_SELECT))
        action, count = index.data(ROLE_ACTION), int(index.data(ROLE_COUNT) or 0)
        tags = index.data(ROLE_TAGS) or []
        font = self._font(painter.font())
        painter.setFont(font)
        metrics = QtGui.QFontMetricsF(font)
        line = metrics.height()
        count_text = f"{count:,}"
        count_width = metrics.horizontalAdvance(count_text) + 2.0
        right = rect.right() - 10.0
        painter.setPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED))
        painter.drawText(QtCore.QRectF(right - count_width, rect.top() + 4.0, count_width, line),
                         QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter, count_text)
        right -= count_width + 8.0
        for tag in tags:
            small = QtGui.QFont(font)
            small.setPointSize(7)
            painter.setFont(small)
            small_metrics = QtGui.QFontMetricsF(small)
            width = small_metrics.horizontalAdvance(tag) + 10.0
            painter.setPen(QtGui.QPen(QtGui.QColor(usagecharts.PANEL_LINE), 1.0))
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            tag_height = small_metrics.height() + 2.0
            tag_rect = QtCore.QRectF(right - width, rect.top() + 4.0 + (line - tag_height) / 2.0, width, tag_height)
            painter.drawRoundedRect(tag_rect, 6.0, 6.0)
            painter.setPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED))
            painter.drawText(tag_rect, QtCore.Qt.AlignmentFlag.AlignCenter, tag)
            right -= width + 6.0
        painter.setFont(font)
        left = rect.left() + 12.0
        shown = metrics.elidedText(action, QtCore.Qt.TextElideMode.ElideMiddle, max(20.0, right - left))
        lit = highlight_ranges(shown, self.query)
        x, baseline = left, QtCore.QRectF(left, rect.top() + 4.0, right - left, line)
        position = 0
        for start, end in lit + [(len(shown), len(shown))]:
            for text, color in ((shown[position:start], theme.GRAPH_TEXT if selected else "#c9ccd2"),
                                (shown[start:end], theme.GRAPH_PILL_SELECT)):
                if text:
                    painter.setPen(QtGui.QColor(color))
                    painter.drawText(QtCore.QRectF(x, baseline.top(), baseline.width(), baseline.height()),
                                     QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter, text)
                    x += metrics.horizontalAdvance(text)
            position = end
        track = QtCore.QRectF(left, rect.bottom() - 9.0, rect.width() - 22.0, 3.0)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QColor(theme.GRAPH_BACKGROUND))
        painter.drawRoundedRect(track, 1.5, 1.5)
        painter.setBrush(QtGui.QColor(theme.GRAPH_SELECT if selected else theme.GRAPH_MIRROR))
        painter.drawRoundedRect(QtCore.QRectF(track.left(), track.top(), track.width() * count / max(1, self.maximum),
                                              track.height()), 1.5, 1.5)
        painter.restore()


def make_panel(title: str = "", expanding: bool = False) -> tuple[QtWidgets.QFrame, QtWidgets.QVBoxLayout]:
    """A bordered panel with a title. Returns it and the layout to fill. An expanding panel gives all its spare height
    to what is in it (a graph); another keeps its rows at the top."""
    frame = QtWidgets.QFrame()
    frame.setObjectName("usagePanel")
    outer = QtWidgets.QVBoxLayout(frame)
    outer.setContentsMargins(10, 8, 10, 8)
    outer.setSpacing(6)
    if title:
        label = QtWidgets.QLabel(title)
        label.setObjectName("panelTitle")
        outer.addWidget(label, 0)
    body = QtWidgets.QVBoxLayout()
    body.setContentsMargins(0, 0, 0, 0)
    body.setSpacing(6)
    outer.addLayout(body, 1 if expanding else 0)
    if not expanding:
        outer.addStretch(1)
    return frame, body


def make_label(text: str = "", name: str = "", color: str = "", wrap: bool = False) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel(text)
    if name:
        label.setObjectName(name)
    if color:
        label.setStyleSheet(f"color: {color};")
    label.setWordWrap(wrap)
    return label


def make_pill(text: str, tag: str = "") -> QtWidgets.QLabel:
    fill, color, _ = TAG_STYLES.get(tag, ("#2b2d31", theme.GRAPH_TEXT_MUTED, ""))
    label = make_label(text, "pill")
    label.setStyleSheet(f"QLabel#pill {{ background: {fill}; color: {color}; }}")
    return label


class Tile(QtWidgets.QFrame):
    """A number with its label above and a note beside it."""

    def __init__(self, label: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("usageTile")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(0)
        self.label = make_label(label, "tileLabel")
        self.value = make_label("", "tileValue")
        self.note = make_label("", "muted")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.value)
        row.addWidget(self.note)
        row.addStretch(1)
        layout.addWidget(self.label)
        layout.addLayout(row)

    def set(self, value: str, note: str = "", color: str = "") -> None:
        self.value.setText(value)
        self.value.setStyleSheet(f"color: {color};" if color else "")
        self.note.setText(note)


def tiles_row(tiles: list[Tile]) -> QtWidgets.QHBoxLayout:
    row = QtWidgets.QHBoxLayout()
    row.setSpacing(8)
    for tile in tiles:
        row.addWidget(tile, 1)
    return row


def scrolling(content: QtWidgets.QWidget) -> QtWidgets.QScrollArea:
    area = QtWidgets.QScrollArea()
    area.setObjectName("transparentScroll")
    area.setWidgetResizable(True)
    area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    area.viewport().setObjectName("transparentScrollViewport")
    content.setObjectName("transparentScrollContents")
    area.setWidget(content)
    return area


def clear(layout: QtWidgets.QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().deleteLater()
        elif item.layout() is not None:
            clear(item.layout())


def reset_panel(layout: QtWidgets.QVBoxLayout) -> None:
    """Empties a panel's layout."""
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().deleteLater()
        elif item.layout() is not None:
            clear(item.layout())


def list_rows(layout: QtWidgets.QVBoxLayout, rows: list[tuple[str, str, str]], empty: str) -> None:
    """Rows of (left, right, left colour) in a panel, or the empty text."""
    if not rows:
        layout.addWidget(make_label(empty, "muted"))
    for left, right, color in rows:
        line = QtWidgets.QHBoxLayout()
        line.addWidget(make_label(left, color=color), 1)
        line.addWidget(make_label(right, "muted"))
        layout.addLayout(line)


class OverviewTab(QtWidgets.QWidget):
    def __init__(self) -> None:
        super().__init__()
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(8)
        self.tiles = [Tile("Sessions"), Tile("Actions"), Tile("Error rate"), Tile("Median session")]
        outer.addLayout(tiles_row(self.tiles))
        middle = QtWidgets.QHBoxLayout()
        middle.setSpacing(8)
        graph_panel, graph_layout = make_panel("Uses per day", True)
        self.graph = usagecharts.LineGraph()
        graph_layout.addWidget(self.graph)
        share_panel, share_layout = make_panel("Share of actions by editor", True)
        self.treemap = usagecharts.Treemap()
        share_layout.addWidget(self.treemap, 1)
        middle.addWidget(graph_panel, 3)
        middle.addWidget(share_panel, 2)
        outer.addLayout(middle, 1)
        start_panel, start_layout = make_panel("What you start a session with")
        self.starts = usagecharts.PillRow()
        start_layout.addWidget(self.starts)
        outer.addWidget(start_panel)

    def show_data(self, overview: usage_report.Overview, days: list[usage_report.DayCount],
                  shares: list[tuple[str, int]], first: list[tuple[str, int]]) -> None:
        rate = overview.errors / overview.actions * 100.0 if overview.actions else 0.0
        self.tiles[0].set(f"{overview.sessions:,}")
        self.tiles[1].set(f"{overview.actions:,}")
        self.tiles[2].set(f"{rate:.1f}%", color=theme.GRAPH_ERROR if overview.errors else "")
        self.tiles[3].set(usagecharts.format_duration_ms(overview.median_session_s * 1000.0) if overview.sessions else "–")
        self.graph.set_days(days)
        self.treemap.set_shares(shares)
        total = sum(count for _, count in first)
        self.starts.set_items([(action, f"{count / total * 100:.0f}%") for action, count in first[:6]])


class DetailTab(QtWidgets.QWidget):
    def __init__(self) -> None:
        super().__init__()
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(8)
        head = QtWidgets.QHBoxLayout()
        self.title = make_label("Pick a tool in the list", "heading")
        self.kind = make_pill("")
        self.merged = make_label("", "muted")
        head.addWidget(self.title)
        head.addWidget(self.kind)
        head.addWidget(self.merged)
        head.addStretch(1)
        outer.addLayout(head)
        self.tiles = [Tile("Uses"), Tile("Errors"), Tile("Median time"), Tile("First in session")]
        outer.addLayout(tiles_row(self.tiles))
        graph_panel, graph_layout = make_panel("Uses per day", True)
        self.graph = usagecharts.LineGraph()
        self.graph.setMaximumHeight(DETAIL_GRAPH_MAX_HEIGHT)
        graph_layout.addWidget(self.graph)
        outer.addWidget(graph_panel, 1)
        lower = QtWidgets.QHBoxLayout()
        lower.setSpacing(8)
        self.neighbours_panel, self.neighbours = make_panel("Used just before and after")
        self.errors_panel, self.errors = make_panel("Errors")
        lower.addWidget(self.neighbours_panel, 1)
        lower.addWidget(self.errors_panel, 1)
        outer.addLayout(lower)
        self.show_none()

    def show_none(self) -> None:
        self.title.setText("Pick a tool in the list")
        self.kind.hide()
        self.merged.setText("")
        for tile in self.tiles:
            tile.set("–")
        self.graph.set_days([])

    def show_action(self, detail: usage_report.ActionDetail, days: list[usage_report.DayCount]) -> None:
        stats = detail.stats
        self.title.setText(stats.action)
        self.kind.setText(detail.kind)
        self.kind.setStyleSheet(f"QLabel#pill {{ background: #3a2f17; color: {theme.GRAPH_PILL_TEXT}; }}")
        self.kind.show()
        self.merged.setText(f"merged from {detail.merged_from} old id{'s' if detail.merged_from != 1 else ''}"
                            if detail.merged_from else "")
        rate = stats.errors / stats.count * 100.0
        self.tiles[0].set(f"{stats.count:,}")
        self.tiles[1].set(f"{stats.errors:,}", f"{rate:.1f}%", theme.GRAPH_ERROR if stats.errors else "")
        self.tiles[2].set(usagecharts.format_duration_ms(stats.median_ms),
                          f"{usagecharts.format_duration_ms(detail.total_ms)} in all")
        self.tiles[3].set(f"{detail.first_share * 100:.0f}%", color=theme.GRAPH_OK if detail.first_share else "")
        self.graph.set_days(days)
        reset_panel(self.neighbours)
        reset_panel(self.errors)
        list_rows(self.neighbours, [(f"{name}", f"{share * 100:.0f}% before", "") for name, share in detail.before[:3]]
                  + [(f"{name}", f"{share * 100:.0f}% after", "") for name, share in detail.after[:3]],
                  "Never used with another action")
        list_rows(self.errors, [(kind, f"{count} · {message}" if message else str(count), theme.GRAPH_ERROR)
                                for kind, message, count in detail.errors[:5]], "No errors")


class PainTab(QtWidgets.QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._points: list[usage_report.PainPoint] = []
        self._issues: list[usage_report.LogIssue] = []
        self._filter = ""
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QtWidgets.QWidget()
        outer.addWidget(scrolling(content))
        self.body = QtWidgets.QVBoxLayout(content)
        self.body.setContentsMargins(14, 12, 14, 12)
        self.body.setSpacing(6)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(6)
        self.chips = QtWidgets.QButtonGroup(self)
        for label, tag in PAIN_FILTERS:
            button = QtWidgets.QPushButton(label)
            button.setObjectName("chip")
            button.setCheckable(True)
            button.setChecked(not tag)
            button.setProperty("tag", tag)
            self.chips.addButton(button)
            row.addWidget(button)
        row.addStretch(1)
        row.addWidget(make_label("Ranked by minutes a week", "muted"))
        self.body.addLayout(row)
        self.cards = QtWidgets.QVBoxLayout()
        self.cards.setSpacing(6)
        self.body.addLayout(self.cards)
        self.log_panel, self.log_layout = make_panel("Log warnings and errors")
        self.body.addWidget(self.log_panel)
        self.body.addStretch(1)
        self.chips.buttonClicked.connect(self._chosen)

    def _chosen(self, button: QtWidgets.QAbstractButton) -> None:
        self._filter = button.property("tag")
        self._rebuild()

    def shown_points(self) -> list[usage_report.PainPoint]:
        return [point for point in self._points if not self._filter or self._filter in point.tags]

    def show_data(self, points: list[usage_report.PainPoint], issues: list[usage_report.LogIssue]) -> None:
        self._points, self._issues = points, issues
        self._rebuild()

    def _rebuild(self) -> None:
        clear(self.cards)
        shown = self.shown_points()
        if not shown:
            self.cards.addWidget(make_label(
                "Nothing stands out yet. This needs a few sessions of use, and a task has to be slow, repeated, "
                "retried or recur before it shows.", "muted", wrap=True))
        most = max([point.minutes_per_week for point in shown] + [0.001])
        for point in shown:
            self.cards.addWidget(self._card(point, most))
        reset_panel(self.log_layout)
        list_rows(self.log_layout, [(f"{issue.level}  {issue.action}  {issue.message}", f"{issue.count}×",
                                     theme.GRAPH_ERROR if issue.level == "ERROR" else theme.DARK.warning_text)
                                    for issue in self._issues[:LOG_LIMIT]], "No warnings or errors logged")
        self.log_layout.addWidget(make_label(
            f"A message is kept {usage.MAX_LOG_REPEATS} times per session, so a count is a floor.", "muted"))

    def _card(self, point: usage_report.PainPoint, most: float) -> QtWidgets.QFrame:
        edge = TAG_STYLES[point.tags[0]][2]
        frame = QtWidgets.QFrame()
        frame.setObjectName("painCard")
        frame.setStyleSheet(f"QFrame#painCard {{ background: {usagecharts.PANEL}; border: 1px solid "
                            f"{usagecharts.PANEL_LINE}; border-left: 3px solid {edge}; border-radius: 6px; }}")
        layout = QtWidgets.QVBoxLayout(frame)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(4)
        head = QtWidgets.QHBoxLayout()
        title = make_label("  →  ".join(point.actions), wrap=True)
        title.setStyleSheet("font-weight: 500;")
        head.addWidget(title, 1)
        head.addWidget(make_label(f"{usagecharts.format_minutes(point.minutes_per_week)} / week",
                                  color=TAG_STYLES[point.tags[0]][1]))
        layout.addLayout(head)
        pills = QtWidgets.QHBoxLayout()
        pills.setSpacing(6)
        for tag in point.tags:
            pills.addWidget(make_pill(self.tag_text(point, tag), tag))
        pills.addStretch(1)
        layout.addLayout(pills)
        layout.addWidget(usagecharts.Bar(point.minutes_per_week / most, edge))
        note = self.note_for(point)
        if note:
            layout.addWidget(make_label(note, "muted", wrap=True))
        return frame

    @staticmethod
    def tag_text(point: usage_report.PainPoint, tag: str) -> str:
        if tag == "slow":
            return f"slow · median {usagecharts.format_duration_ms(point.median_ms)}"
        if tag == "repeated":
            return f"repeated · {point.per_session:g} per session"
        if tag == "retried":
            return f"retried · {point.retries} times right after an error"
        return f"sequence · {point.count} times in {point.sessions} sessions"

    @staticmethod
    def note_for(point: usage_report.PainPoint) -> str:
        if "retried" in point.tags and point.last_error:
            return point.last_error
        if "repeated" in point.tags:
            return NOTE_REPEATED
        return NOTE_SEQUENCE if "sequence" in point.tags else ""


class SessionsTab(QtWidgets.QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._lanes: list[usage_report.SessionLane] = []
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(8)
        self.legend = make_label("", "muted")
        self.legend.setTextFormat(QtCore.Qt.TextFormat.RichText)
        outer.addWidget(self.legend)
        lanes_panel, lanes_layout = make_panel("", True)
        self.lanes = usagecharts.SessionLanes()
        lanes_layout.addWidget(self.lanes)
        outer.addWidget(scrolling_panel(lanes_panel), 1)
        lower = QtWidgets.QHBoxLayout()
        lower.setSpacing(8)
        self.hover_panel, self.hover_layout = make_panel("Hovered session")
        self.gaps_panel, self.gaps_layout = make_panel("Longest gaps in this session")
        lower.addWidget(self.hover_panel, 1)
        lower.addWidget(self.gaps_panel, 1)
        outer.addLayout(lower)
        self.lanes.hovered.connect(self._hovered)

    def show_data(self, lanes: list[usage_report.SessionLane]) -> None:
        self._lanes = lanes
        self.lanes.set_lanes(lanes)
        editors = sorted({event.action.split(".", 1)[0] for lane in lanes for event in lane.events})
        self.legend.setText("Latest sessions, time since the first action &nbsp;&nbsp; " + " &nbsp;".join(
            f'<span style="color:{usagecharts.editor_color(name)}">&#9679;</span> {usagecharts.editor_label(name)}'
            for name in editors) + f' &nbsp;<span style="color:{theme.GRAPH_ERROR}">&#9675;</span> error')
        self._describe(lanes[0] if lanes else None, None)

    def _hovered(self, lane: usage_report.SessionLane | None, event: usage_report.LaneEvent | None) -> None:
        if lane is not None:
            self._describe(lane, event)

    def _describe(self, lane: usage_report.SessionLane | None, event: usage_report.LaneEvent | None) -> None:
        reset_panel(self.hover_layout)
        reset_panel(self.gaps_layout)
        if lane is None:
            list_rows(self.hover_layout, [], "No sessions in this range")
            return
        started = datetime.datetime.fromtimestamp(lane.start)
        list_rows(self.hover_layout, [(f"{started.strftime('%b')} {started.day}, {started:%H:%M}",
                                       f"{usagecharts.format_duration_ms(lane.length_s * 1000.0)} · "
                                       f"{len(lane.events)} actions", "")], "")
        if event is not None:
            self.hover_layout.addWidget(make_label(
                f"{event.action} · took {usagecharts.format_duration_ms(event.duration_ms)}"
                + ("" if event.ok else " · failed"), "muted", wrap=True))
        else:
            first = lane.events[0]
            second = f", then {lane.events[1].action} after {usagecharts.format_duration_ms((lane.events[1].offset_s - first.offset_s) * 1000.0)}" if len(lane.events) > 1 else ""
            self.hover_layout.addWidget(make_label(f"First: {first.action}{second}", "muted", wrap=True))
        gaps = sorted(((later.offset_s - earlier.offset_s, earlier.action) for earlier, later in
                       zip(lane.events, lane.events[1:])), reverse=True)[:GAPS_SHOWN]
        list_rows(self.gaps_layout, [(f"{action} to next action", usagecharts.format_duration_ms(gap * 1000.0), "")
                                     for gap, action in gaps], "Only one action")


def scrolling_panel(panel: QtWidgets.QFrame) -> QtWidgets.QScrollArea:
    """A panel that scrolls when its content is taller than the room, with no frame of its own."""
    holder = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(panel)
    layout.addStretch(1)
    return scrolling(holder)


class UsageViewerWindow(QtWidgets.QWidget):
    """The window. `path` is the usage file (the user's, by default); the data is read again on show, on a change of
    range and from the refresh button."""

    def __init__(self, path: str | None = None, days: float | None = DEFAULT_DAYS,
                 parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent, QtCore.Qt.WindowType.Window)
        self.path = path or usage.db_path()
        self.days = days
        self._stats: list[usage_report.ActionStats] = []
        self._tags: dict[str, list[str]] = {}
        self._known: set[str] | None = None
        self._editor = ""
        self._selected = ""
        self.setWindowTitle("Data Metrics Viewer")
        self.resize(*DEFAULT_SIZE)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.body = QtWidgets.QWidget()
        self.body.setStyleSheet(_SHEET)
        root.addWidget(self.body)
        layout = QtWidgets.QVBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_top_bar())
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(4)
        self.sidebar = self._build_sidebar()
        self.splitter.addWidget(self.sidebar)
        self.tabs = QtWidgets.QTabWidget()
        self.overview_tab, self.pain_tab = OverviewTab(), PainTab()
        self.detail_tab, self.sessions_tab = DetailTab(), SessionsTab()
        for tab, name in ((self.overview_tab, "Overview"), (self.pain_tab, "Pain points"),
                          (self.detail_tab, "Tool detail"), (self.sessions_tab, "Sessions")):
            self.tabs.addTab(tab, name)
        self.splitter.addWidget(self.tabs)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([self.sidebar_width(), max(1, self.width() - self.sidebar_width())])
        layout.addWidget(self.splitter, 1)
        self.status = make_label("", "muted")
        self.status.setContentsMargins(12, 4, 12, 4)
        layout.addWidget(self.status)
        self._set_range(days)
        self.refresh()

    # ------------------------------------------------------------------------------------------------------------
    # Building

    def _build_top_bar(self) -> QtWidgets.QWidget:
        bar = QtWidgets.QFrame()
        bar.setObjectName("topBar")
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(10)
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Search tools")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._search_changed)
        self.search.returnPressed.connect(self._select_first)
        self.count_label = make_label("", "muted")
        row.addWidget(self.search, 1)
        row.addWidget(self.count_label)
        self.range_group = QtWidgets.QButtonGroup(self)
        self.range_buttons: dict[float | None, QtWidgets.QPushButton] = {}
        for label, days in RANGES:
            button = QtWidgets.QPushButton(label)
            button.setObjectName("range")
            button.setCheckable(True)
            self.range_group.addButton(button)
            self.range_buttons[days] = button
            button.clicked.connect(lambda _checked=False, value=days: self._range_clicked(value))
            row.addWidget(button)
        refresh = QtWidgets.QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        row.addWidget(refresh)
        return bar

    def sidebar_minimum(self) -> int:
        """The narrowest the sidebar goes: room for a count and a few letters, scaled to the font."""
        return max(SIDEBAR_MINIMUM, round(self.fontMetrics().averageCharWidth() * 16))

    def sidebar_width(self) -> int:
        """Where the sidebar starts: SIDEBAR_WIDTH, or wider when the font is large enough to clip a row."""
        return max(SIDEBAR_WIDTH, round(self.fontMetrics().averageCharWidth() * 34))

    def _build_sidebar(self) -> QtWidgets.QWidget:
        side = QtWidgets.QFrame()
        side.setObjectName("sidebar")
        side.setMinimumWidth(self.sidebar_minimum())
        column = QtWidgets.QVBoxLayout(side)
        column.setContentsMargins(0, 8, 0, 4)
        column.setSpacing(4)
        column.addWidget(make_label("Editors", "muted"), 0)
        column.itemAt(0).widget().setContentsMargins(12, 0, 0, 0)
        chip_holder = QtWidgets.QWidget()
        self.chip_layout = FlowLayout(chip_holder, 4)
        chip_holder.setContentsMargins(10, 0, 10, 4)
        column.addWidget(chip_holder)
        self.editor_group = QtWidgets.QButtonGroup(self)
        self.list = QtWidgets.QListWidget()
        self.list.setObjectName("actionList")
        self.delegate = ActionDelegate(self.list)
        self.list.setItemDelegate(self.delegate)
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.currentItemChanged.connect(self._item_changed)
        column.addWidget(self.list, 1)
        return side

    # ------------------------------------------------------------------------------------------------------------
    # Data

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        if getattr(self, "_shown_once", False):
            self.refresh()
        self._shown_once = True

    def _set_range(self, days: float | None) -> None:
        button = self.range_buttons.get(days)
        if button is not None:
            button.setChecked(True)

    def _range_clicked(self, days: float | None) -> None:
        self.days = days
        self.refresh()

    def refresh(self) -> None:
        """Reads everything again for the range and rebuilds the sidebar and the tabs."""
        connection = open_database(self.path)
        if connection is None:
            self._show_empty(f"No usage has been recorded yet ({self.path}).")
            return
        try:
            aliases = usage.load_aliases()
            self._stats = usage_report.top_actions(connection, 1_000_000, self.days, None, aliases)
            if self._known is None:
                self._known = usage_report.source_actions(pathlib.Path(__file__).resolve().parents[1])
            lost = set(usage_report.orphans(connection, self._known, aliases))
            merged: dict[str, int] = {}
            for old in aliases:
                merged[usage.resolve(old, aliases)] = merged.get(usage.resolve(old, aliases), 0) + 1
            self._tags = {item.action: (["no code"] if item.action in lost else [])
                          + ([f"merged {merged[item.action]}"] if item.action in merged else [])
                          for item in self._stats}
            overview = usage_report.overview(connection, self.days, None, aliases)
            self.overview_tab.show_data(
                overview, usage_report.daily_counts(connection, None, self.days, None, aliases),
                usage_report.editor_shares(connection, self.days, aliases),
                usage_report.first_actions(connection, 1, self.days, aliases))
            self.pain_tab.show_data(usage_report.pain_points(connection, self.days, aliases),
                                    usage_report.log_issues(connection, self.days))
            self.sessions_tab.show_data(usage_report.sessions(connection, self.days, 12, aliases))
            self._fill_detail(connection, aliases)
            self.status.setText(f"{overview.actions:,} actions in {overview.sessions:,} sessions · {self.path}")
        except sqlite3.Error as error:
            self._show_empty(f"The usage file could not be read ({error}).")
            return
        finally:
            connection.close()
        self._rebuild_editors()
        self._rebuild_list()

    def _fill_detail(self, connection: sqlite3.Connection, aliases: dict[str, str]) -> None:
        detail = usage_report.action_detail(connection, self._selected, self.days, aliases) if self._selected else None
        if detail is None:
            self.detail_tab.show_none()
            return
        self.detail_tab.show_action(detail, usage_report.daily_counts(connection, self._selected, self.days, None,
                                                                     aliases))

    def _show_empty(self, text: str) -> None:
        self._stats, self._tags = [], {}
        self.overview_tab.show_data(usage_report.Overview(0, 0, 0, 0.0), [], [], [])
        self.pain_tab.show_data([], [])
        self.sessions_tab.show_data([])
        self.detail_tab.show_none()
        self._rebuild_editors()
        self._rebuild_list()
        self.status.setText(text)

    # ------------------------------------------------------------------------------------------------------------
    # Sidebar

    def _rebuild_editors(self) -> None:
        for button in self.editor_group.buttons():
            self.editor_group.removeButton(button)
        while self.chip_layout.count():
            item = self.chip_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        editors = sorted({item.action.split(".", 1)[0] for item in self._stats})
        if self._editor not in editors:
            self._editor = ""
        for editor in [""] + editors:
            button = QtWidgets.QPushButton(usagecharts.editor_label(editor) if editor else "All")
            button.setObjectName("chip")
            button.setCheckable(True)
            button.setChecked(editor == self._editor)
            button.clicked.connect(lambda _checked=False, value=editor: self._editor_clicked(value))
            self.editor_group.addButton(button)
            self.chip_layout.addWidget(button)

    def _editor_clicked(self, editor: str) -> None:
        self._editor = editor
        self._rebuild_list()

    def visible_actions(self) -> list[str]:
        """The ids the sidebar lists: those of the chosen editor that the search words match."""
        names = [item.action for item in self._stats if not self._editor or item.action.split(".", 1)[0] == self._editor]
        return textfilter.filter_items(names, self.search.text()) if self.search.text().strip() else names

    def _rebuild_list(self) -> None:
        counts = {item.action: item.count for item in self._stats}
        names = self.visible_actions()
        self.delegate.query = self.search.text()
        self.delegate.maximum = max([counts[name] for name in names] + [1])
        self.list.blockSignals(True)
        self.list.clear()
        current = None
        for name in names:
            row = QtWidgets.QListWidgetItem()
            row.setData(ROLE_ACTION, name)
            row.setData(ROLE_COUNT, counts[name])
            row.setData(ROLE_TAGS, self._tags.get(name, []))
            row.setToolTip(name)
            self.list.addItem(row)
            if name == self._selected:
                current = row
        if current is not None:
            self.list.setCurrentItem(current)
        self.list.blockSignals(False)
        self.count_label.setText(f"{len(names)} of {len(self._stats)} tools")
        self.list.viewport().update()

    def _search_changed(self, _text: str) -> None:
        self._rebuild_list()

    def _select_first(self) -> None:
        if self.list.count():
            self.list.setCurrentRow(0)

    def _item_changed(self, current: QtWidgets.QListWidgetItem | None, _previous: object) -> None:
        if current is None:
            return
        self.select_action(current.data(ROLE_ACTION))

    def select_action(self, action: str) -> None:
        """Shows one tool's detail and brings its tab forward."""
        self._selected = action
        connection = open_database(self.path)
        if connection is not None:
            try:
                self._fill_detail(connection, usage.load_aliases())
            except sqlite3.Error:
                self.detail_tab.show_none()
            finally:
                connection.close()
        self.tabs.setCurrentWidget(self.detail_tab)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == QtCore.Qt.Key.Key_Escape and self.search.text():
            self.search.clear()
            return
        super().keyPressEvent(event)


def show_window() -> QtWidgets.QWidget:
    """Opens the Data Metrics Viewer (RigModules > Debug > Data Metrics Viewer), a floating window over Maya's."""
    return host.show(UsageViewerWindow(parent=host.parent_window()), object_name=OBJECT_NAME, dock=False)


def main(arguments: list[str] | None = None) -> int:
    """python -m bmaya.maya_ui.usageviewer [usage.sqlite]: the viewer on its own, outside Maya."""
    arguments = sys.argv[1:] if arguments is None else arguments
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    window = UsageViewerWindow(arguments[0] if arguments else None)
    host.show(window, object_name=OBJECT_NAME, dock=False)
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
