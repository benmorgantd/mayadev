"""The Asset Editor's tile layout of the Files tab: an info pane on top and, under it, a section for each file type with a tile
for each owner of that type (every skeleton, rig and look the asset has). It is the alternative to the file table, over the same
rows: the window shows one or the other. Qt only, no Maya.

A tile is drawn like a node of the Rig Template Editor (graphview/items.py): the same flat body, border, slim stripe down the
left edge (here the file type's colour, theme.FILE_TYPE_COLORS), blue ring when selected and red dot when the file has a problem.
A bar along the bottom marks the owner the editor works on. The view holds no logic: it emits what was clicked and the window
decides (a menu, make an owner current, load). The tiles and sections are assetfiles.FileTile and TileSection.
"""

from __future__ import annotations

import datetime
import os
import time

from PySide6 import QtCore, QtGui, QtWidgets

from bmaya.maya_ui import theme
from bmaya.maya_ui.widgets import scroll_page

STRIPE_WIDTH = 4
RADIUS = 4
INFO_MAX_HEIGHT = 190
TILE_ICON = 16
HINT = "Select a tile to read about its file. Right-click a tile for what you can do with it."


def age_text(modified: float | None, now: float | None = None) -> str:
    """How long ago a file was saved, in one short phrase: "saved 5 min ago", "saved 2 h ago", "saved 3 d ago"."""
    if modified is None:
        return "Not saved"
    seconds = max(0.0, (time.time() if now is None else now) - modified)
    if seconds < 90:
        return "saved just now"
    for limit, unit, size in ((3600 * 2, "min", 60), (86400 * 2, "h", 3600), (86400 * 60, "d", 86400)):
        if seconds < limit:
            return f"saved {int(seconds // size)} {unit} ago"
    return "saved " + datetime.datetime.fromtimestamp(modified).strftime("%Y-%m-%d")


def tile_problem(tile) -> bool:
    return bool(tile.row is not None and tile.row.problem)


class FileTileWidget(QtWidgets.QWidget):
    """One tile. Emits clicked(tile) on a press, activated(tile) on a double click and menu_requested(tile, global position)
    on a right click."""

    clicked = QtCore.Signal(object)
    activated = QtCore.Signal(object)
    menu_requested = QtCore.Signal(object, QtCore.QPoint)

    def __init__(self, tile, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.tile = tile
        self.selected = False
        self.setFixedSize(theme.TILE_WIDTH, theme.TILE_HEIGHT)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tile.path or tile.label)
        self.setAccessibleName(f"{tile.label} {tile.owner or ''}".strip())
        self.color = QtGui.QColor(theme.FILE_TYPE_COLORS.get(tile.key, theme.GRAPH_MAP_NODE))

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self.update()

    def title(self) -> str:
        return self.tile.owner or (self.tile.label if self.tile.owner_kind is None else "none")

    def lines(self) -> tuple[str, str]:
        """The two small lines under the title: when it was saved (or what a several-file row says), and the versions."""
        tile = self.tile
        row = tile.row
        first = row.summary if row is not None and row.summary else age_text(tile.modified)
        second = f"{tile.versions} local version" + ("" if tile.versions == 1 else "s") if tile.versions else ""
        if row is not None and row.opens_folder:
            second = "No folder" if row.file_count is None else f"{row.file_count} file" + ("" if row.file_count == 1 else "s")
        return first, second

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        tile = self.tile
        problem = tile_problem(tile)
        empty = not tile.exists and (tile.row is None or not tile.row.opens_folder or tile.row.file_count is None)
        rect = QtCore.QRectF(1, 1, self.width() - 2, self.height() - 2)
        edge = QtGui.QColor(theme.GRAPH_SELECT if self.selected else (theme.GRAPH_ERROR if problem else theme.GRAPH_NODE_BORDER))
        pen = QtGui.QPen(edge, 2 if self.selected or problem else 1)
        if empty and not self.selected and not problem:
            pen.setStyle(QtCore.Qt.PenStyle.DashLine)   # no file yet: a dashed outline, as a plug waiting for a connection
        painter.setPen(pen)
        painter.setBrush(QtGui.QColor(theme.Palette.raised if empty else theme.GRAPH_NODE_BODY))
        painter.drawRoundedRect(rect, RADIUS, RADIUS)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(self.color if not empty else self.color.darker(170))
        painter.drawRoundedRect(QtCore.QRectF(1, 1, STRIPE_WIDTH, self.height() - 2), 2, 2)
        if tile.current and tile.owner_kind is not None:
            painter.setBrush(QtGui.QColor(theme.GRAPH_MIRROR))   # the bar a mirrored node carries: here, "the owner you work on"
            painter.drawRect(QtCore.QRectF(STRIPE_WIDTH + 3, self.height() - 6, self.width() - STRIPE_WIDTH - 8, 3))
        text = QtGui.QColor(theme.GRAPH_TEXT_MUTED if empty else theme.GRAPH_TEXT)
        muted = QtGui.QColor(theme.GRAPH_TEXT_MUTED)
        left = STRIPE_WIDTH + 10
        icon = theme.icon(theme.FILE_TYPE_ICONS.get(tile.key, "dot")).pixmap(TILE_ICON, TILE_ICON)
        painter.drawPixmap(left, 8, icon)
        title_font = QtGui.QFont(self.font())
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(text)
        title_width = self.width() - left - TILE_ICON - 14 - (16 if problem else 0)
        painter.drawText(QtCore.QRectF(left + TILE_ICON + 5, 6, title_width, 20), QtCore.Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(self.title(), QtCore.Qt.TextElideMode.ElideRight, int(title_width)))
        painter.setFont(self.font())
        painter.setPen(muted)
        first, second = self.lines()
        width = self.width() - left - 8
        for number, line in enumerate((first, second)):
            painter.drawText(QtCore.QRectF(left, 30 + 16 * number, width, 16), QtCore.Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(line, QtCore.Qt.TextElideMode.ElideRight, int(width)))
        if problem:
            painter.setBrush(QtGui.QColor(theme.GRAPH_ERROR))
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.drawEllipse(QtCore.QPointF(self.width() - 14, 15), 6, 6)
            painter.setPen(QtGui.QColor(theme.Palette.accent_text))
            painter.drawText(QtCore.QRectF(self.width() - 20, 6, 12, 18), QtCore.Qt.AlignmentFlag.AlignCenter, "!")

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.clicked.emit(self.tile)
        elif event.button() == QtCore.Qt.MouseButton.RightButton:
            self.clicked.emit(self.tile)
            self.menu_requested.emit(self.tile, event.globalPosition().toPoint())

    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.activated.emit(self.tile)


class TileFlow(QtWidgets.QWidget):
    """Tiles in rows that wrap to the width, left to right. It places them itself and sets its own height to the rows it needs
    (no height-for-width, which a scroll area does not honour), so a narrow dock gets more rows and a wide one fewer."""

    def __init__(self, spacing: int = 8, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.spacing = spacing
        self.tiles: list[QtWidgets.QWidget] = []
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setFixedHeight(theme.TILE_HEIGHT)

    def add_tile(self, tile: QtWidgets.QWidget) -> None:
        tile.setParent(self)
        self.tiles.append(tile)
        tile.show()
        self.place()

    def columns(self) -> int:
        return max(1, (self.width() + self.spacing) // (theme.TILE_WIDTH + self.spacing))

    def place(self) -> None:
        columns = self.columns()
        for number, tile in enumerate(self.tiles):
            row, column = divmod(number, columns)
            tile.move(column * (theme.TILE_WIDTH + self.spacing), row * (theme.TILE_HEIGHT + self.spacing))
        rows = max(1, -(-len(self.tiles) // columns))
        self.setFixedHeight(rows * theme.TILE_HEIGHT + (rows - 1) * self.spacing)

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self.place()


class SectionHeader(QtWidgets.QWidget):
    """A file type's title: its icon, its name, how many tiles it has, and a thin line in its colour."""

    def __init__(self, section, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.section = section
        self.setFixedHeight(26)
        self.color = QtGui.QColor(theme.FILE_TYPE_COLORS.get(section.key, theme.GRAPH_MAP_NODE))

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        icon = theme.icon(theme.FILE_TYPE_ICONS.get(self.section.key, "dot")).pixmap(TILE_ICON, TILE_ICON)
        painter.drawPixmap(2, 3, icon)
        font = QtGui.QFont(self.font())
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QtGui.QColor(theme.GRAPH_TEXT))
        title = self.section.label
        painter.drawText(QtCore.QPointF(2 + TILE_ICON + 6, 16), title)
        width = painter.fontMetrics().horizontalAdvance(title)
        painter.setFont(self.font())
        painter.setPen(QtGui.QColor(theme.GRAPH_TEXT_MUTED))
        painter.drawText(QtCore.QPointF(2 + TILE_ICON + 12 + width, 16), str(len(self.section.tiles)))
        line = QtGui.QColor(self.color)
        line.setAlpha(150)
        painter.setPen(QtGui.QPen(line, 2))
        painter.drawLine(0, self.height() - 2, self.width(), self.height() - 2)


class InfoPane(QtWidgets.QScrollArea):
    """What the table's columns say about the selected tile, laid out to read: the type and owner as a title, a status pill,
    then the facts in two columns and the long text below. It scrolls, and never takes more than INFO_MAX_HEIGHT."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setMaximumHeight(INFO_MAX_HEIGHT)
        self.setMinimumHeight(175)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.color = QtGui.QColor(theme.GRAPH_NODE_BORDER)
        self.body = QtWidgets.QWidget()
        self.body.setObjectName("transparentScrollContents")
        self.viewport().setObjectName("transparentScrollViewport")
        self.setObjectName("transparentScroll")
        layout = QtWidgets.QVBoxLayout(self.body)
        layout.setContentsMargins(STRIPE_WIDTH + 10, 6, 8, 6)
        head = QtWidgets.QHBoxLayout()
        self.title = QtWidgets.QLabel()
        title_font = QtGui.QFont(self.title.font())
        title_font.setBold(True)
        if title_font.pointSizeF() > 0:   # a font sized in pixels has no point size: adding to its -1 would make the title 1 pt
            title_font.setPointSizeF(title_font.pointSizeF() + 2)
        self.title.setFont(title_font)
        self.pill = QtWidgets.QLabel()
        head.addWidget(self.title)
        head.addWidget(self.pill)
        head.addStretch(1)
        layout.addLayout(head)
        self.hint = QtWidgets.QLabel(HINT)
        self.hint.setProperty("muted", True)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.facts = QtWidgets.QWidget()
        self.grid = QtWidgets.QGridLayout(self.facts)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(2)
        layout.addWidget(self.facts)
        self.more = QtWidgets.QLabel()
        self.more.setWordWrap(True)
        self.more.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.more)
        layout.addStretch(1)
        self.setWidget(self.body)
        self.values: dict[str, QtWidgets.QLabel] = {}
        self.show_tile(None)

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QtGui.QPainter(self.viewport())
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setPen(QtGui.QPen(QtGui.QColor(theme.GRAPH_NODE_BORDER), 1))
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QtCore.QRectF(0.5, 0.5, self.viewport().width() - 1, self.viewport().height() - 1), RADIUS, RADIUS)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(self.color)
        painter.drawRoundedRect(QtCore.QRectF(0, 0, STRIPE_WIDTH, self.viewport().height()), 2, 2)

    def facts_of(self, tile) -> list[tuple[str, str]]:
        """(name, text) of what the pane says of a tile. The same facts as the table's columns, and what its buttons would say."""
        row = tile.row
        modified = datetime.datetime.fromtimestamp(tile.modified).strftime("%Y-%m-%d %H:%M") if tile.modified else "Not saved yet"
        facts = [("Type", tile.label), ("Owner", (tile.owner or "none") + (" (the one you work on)" if tile.current and tile.owner_kind else "")),
                 ("Saved", modified), ("File", os.path.basename(tile.path) if tile.path else "none"),
                 ("Local versions", str(tile.versions)), ("Folder", os.path.dirname(tile.path) if tile.path else "none")]
        if row is None:
            facts.append(("Status", f"Not the {tile.owner_kind} you work on. Right-click it and choose Make Current."))
            return facts
        if row.summary:
            facts.append(("Status", row.summary))
        if row.opens_folder:
            facts.append(("Files", "No folder" if row.file_count is None else str(row.file_count)))
        if row.note:
            facts.append(("Note", row.note))
        if row.saves:
            facts.append(("Save", row.save_blocked or "Ready"))
        if row.loads:
            facts.append(("Load", row.load_blocked or "Ready"))
        if row.detail:
            facts.append(("Details", row.detail))
        return facts

    def show_tile(self, tile) -> None:
        """Shows a tile's facts, or the hint for None."""
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.values = {}
        self.facts.setVisible(tile is not None)
        self.hint.setVisible(tile is None)
        if tile is None:
            self.title.setText("Files")
            self.pill.setVisible(False)
            self.more.setText("")
            self.more.setVisible(False)
            self.color = QtGui.QColor(theme.GRAPH_NODE_BORDER)
            self.viewport().update()
            return
        self.color = QtGui.QColor(theme.FILE_TYPE_COLORS.get(tile.key, theme.GRAPH_MAP_NODE))
        self.title.setText(f"{tile.label}: {tile.owner}" if tile.owner else tile.label)
        problem = tile_problem(tile)
        text = "Problem" if problem else ("Saved" if tile.exists or (tile.row is not None and tile.row.opens_folder and tile.row.file_count is not None) else "Not saved")
        self.pill.setText(text)
        self.pill.setVisible(True)
        theme.set_flag(self.pill, "error", problem)
        theme.set_flag(self.pill, "warning", text == "Not saved")
        for number, (name, value) in enumerate(self.facts_of(tile)):
            key = QtWidgets.QLabel(name)
            key.setProperty("muted", True)
            label = QtWidgets.QLabel(value)
            label.setWordWrap(True)
            label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            column = (number % 2) * 2
            self.grid.addWidget(key, number // 2, column, QtCore.Qt.AlignmentFlag.AlignTop)
            self.grid.addWidget(label, number // 2, column + 1)
            self.values[name] = label
        self.grid.setColumnStretch(1, 1)
        self.grid.setColumnStretch(3, 1)
        more = tile.row.more if tile.row is not None else ""
        self.more.setText(more)
        self.more.setVisible(bool(more))
        self.viewport().update()


class FileTilesView(QtWidgets.QWidget):
    """The info pane over the scrolling sections of tiles. set_sections shows assetfiles.TileSection; the selected tile (by file
    type and owner) stays selected across a refill when it is still there. tile_selected(tile), tile_activated(tile) and
    tile_menu_requested(tile, global position) say what the user did."""

    tile_selected = QtCore.Signal(object)
    tile_activated = QtCore.Signal(object)
    tile_menu_requested = QtCore.Signal(object, QtCore.QPoint)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.info = InfoPane()
        layout.addWidget(self.info)
        self.sections = QtWidgets.QWidget()
        self.sections_layout = QtWidgets.QVBoxLayout(self.sections)
        self.sections_layout.setContentsMargins(0, 0, 0, 0)
        self.sections_layout.setSpacing(4)
        layout.addWidget(scroll_page(self.sections), 1)
        self.tiles: dict[tuple[str, str | None], FileTileWidget] = {}
        self.selected: tuple[str, str | None] | None = None
        self.tile_selected.connect(self.info.show_tile)

    def set_sections(self, sections: list) -> None:
        """Replaces the sections. The selected tile is kept (and its pane refreshed) when it is still there."""
        while self.sections_layout.count():
            item = self.sections_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.tiles = {}
        for section in sections:
            self.sections_layout.addWidget(SectionHeader(section))
            flow = TileFlow()
            for tile in section.tiles:
                widget = FileTileWidget(tile)
                widget.clicked.connect(self.select)
                widget.activated.connect(self.tile_activated)
                widget.menu_requested.connect(self.tile_menu_requested)
                flow.add_tile(widget)
                self.tiles[(tile.key, tile.owner)] = widget
            self.sections_layout.addWidget(flow)
        self.sections_layout.addStretch(1)
        if self.selected in self.tiles:
            widget = self.tiles[self.selected]
            widget.set_selected(True)
            self.info.show_tile(widget.tile)
        else:
            self.selected = None
            self.info.show_tile(None)

    def select(self, tile) -> None:
        """Selects a tile and shows it in the info pane."""
        if self.selected in self.tiles:
            self.tiles[self.selected].set_selected(False)
        self.selected = (tile.key, tile.owner)
        if self.selected in self.tiles:
            self.tiles[self.selected].set_selected(True)
        self.tile_selected.emit(tile)
