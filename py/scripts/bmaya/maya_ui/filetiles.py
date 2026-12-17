"""The Asset Editor's Files tab, as tiles: one tile for each owner of each file type (every skeleton, rig and look the asset
has), in a grid that wraps to the width of the window. Qt only, no Maya.

A tile is drawn like a node of the Rig Template Editor (graphview/items.py): the same flat body, border, slim stripe down the
left edge (here the file type's colour, theme.FILE_TYPE_COLORS), blue ring when selected and red dot when the file has a problem.
A bar along the bottom marks the owner the editor works on. A narrow window gets two columns, a wide one more, and the tiles
share the width evenly. The views hold no logic: they emit what was clicked and the window decides (a menu, make an owner
current, load). The tiles come from assetfiles.FileTile.

FileTilesView is the grid, SelectionBar names the selected tile and offers what can be done with it, and InfoPane lists its facts.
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
BIG_ICON = 32   # a tile's icon
TILE_PAD = 8
ASPECT = 1.25    # a tile's width over its height, when its text needs less height: taller than wide
TILE_SPACING = 8
WIDEST_TITLE = "Skin weights"   # the longest file type's name: a tile is at least as wide as this, in bold, and its icon and dot
INFO_LINES = 7    # the info pane is this many lines tall, and scrolls
HINT = "Select a tile to read about its file. Right-click a tile for what you can do with it."
ACTION_TEXTS = (("save", "Save"), ("load", "Load"), ("build", "Build Rig"), ("make_current", "Make Current"))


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


def tile_state(tile) -> str:
    """"Problem", "Saved" or "Not saved": the one word that says how a tile's file stands."""
    if tile_problem(tile):
        return "Problem"
    row = tile.row
    return "Saved" if tile.exists or (row is not None and row.opens_folder and row.file_count is not None) else "Not saved"


class FileTileWidget(QtWidgets.QWidget):
    """One tile: the file type's icon and name, the owner, and when it was saved. Emits clicked(tile) on a press, activated(tile)
    on a double click and menu_requested(tile, global position) on a right click. Its height follows the font, so a large
    font or a high-DPI screen does not cut the text; its width is set by the grid."""

    clicked = QtCore.Signal(object)
    activated = QtCore.Signal(object)
    menu_requested = QtCore.Signal(object, QtCore.QPoint)

    def __init__(self, tile, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.tile = tile
        self.selected = False
        metrics = self.fontMetrics()
        bold = QtGui.QFont(self.font())
        bold.setBold(True)
        title_width = QtGui.QFontMetrics(bold).horizontalAdvance(WIDEST_TITLE)
        self.line = metrics.height() + 2
        # Wide enough for the longest file type's title, and tall enough for the large icon over three lines of this font, with
        # the padding and the bar under them. The grid makes a tile taller still, to ASPECT of its width.
        self.cell = QtCore.QSize(max(theme.TILE_MIN_WIDTH, title_width + STRIPE_WIDTH + 66),   # as wide as before the large icon: the title, a 16 px icon's room and the dot's
                                 TILE_PAD + BIG_ICON + 4 + 3 * self.line + TILE_PAD + 8)
        self.setMinimumSize(self.cell)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tile.path or tile.label)
        self.setAccessibleName(f"{tile.label} {tile.owner or ''}".strip())
        self.color = QtGui.QColor(theme.FILE_TYPE_COLORS.get(tile.key, theme.GRAPH_MAP_NODE))

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self.update()

    def title(self) -> str:
        return self.tile.label

    def lines(self) -> tuple[str, str]:
        """The two small lines under the title. The owner and then when it was saved; a file type with no owner (poses, markers)
        says when it was saved and then its versions. A several-file row says its summary, and a folder how many files."""
        tile = self.tile
        row = tile.row
        saved = row.summary if row is not None and row.summary else age_text(tile.modified)
        versions = f"{tile.versions} local version" + ("" if tile.versions == 1 else "s") if tile.versions else ""
        if row is not None and row.opens_folder:   # a folder has files, not a save time or versions
            saved, versions = "No folder" if row.file_count is None else f"{row.file_count} file" + ("" if row.file_count == 1 else "s"), ""
        if tile.owner:
            return tile.owner, saved + (f", {versions}" if versions and not saved.startswith("Not") else "")
        return saved, versions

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
            painter.drawRect(QtCore.QRectF(STRIPE_WIDTH + 3, self.height() - 7, self.width() - STRIPE_WIDTH - 8, 3))
        text = QtGui.QColor(theme.GRAPH_TEXT_MUTED if empty else theme.GRAPH_TEXT)
        muted = QtGui.QColor(theme.GRAPH_TEXT_MUTED)

        left = STRIPE_WIDTH + 10
        top = TILE_PAD
        icon = theme.sized_icon(theme.FILE_TYPE_ICONS.get(tile.key, "dot"), BIG_ICON).pixmap(BIG_ICON, BIG_ICON)
        painter.drawPixmap(left, top, icon)   # the file type's icon, large, so a tile reads at a glance
        if problem:
            painter.setBrush(QtGui.QColor(theme.GRAPH_ERROR))
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.drawEllipse(QtCore.QPointF(self.width() - 16, top + 8), 8, 8)
            painter.setPen(QtGui.QColor(theme.Palette.accent_text))
            painter.drawText(QtCore.QRectF(self.width() - 24, top, 16, 16), QtCore.Qt.AlignmentFlag.AlignCenter, "!")
        width = self.width() - left - 8
        title_font = QtGui.QFont(self.font())
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(text)
        y = top + BIG_ICON + 4
        painter.drawText(QtCore.QRectF(left, y, width, self.line), QtCore.Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(self.title(), QtCore.Qt.TextElideMode.ElideRight, int(width)))
        painter.setFont(self.font())
        first, second = self.lines()
        for number, line in enumerate((first, second)):
            painter.setPen(text if number == 0 and tile.owner else muted)   # the owner reads as text, the rest is quiet
            painter.drawText(QtCore.QRectF(left, y + self.line * (number + 1), width, self.line), QtCore.Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(line, QtCore.Qt.TextElideMode.ElideRight, int(width)))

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
    """Tiles in a grid that wraps to the width, left to right. It places them itself and sets its own height to the rows it
    needs (no height-for-width, which a scroll area does not honour). The columns are as many as fit at the tiles' least width,
    and the tiles share the width evenly, so a narrow dock gets two columns and a wide one more."""

    def __init__(self, spacing: int = TILE_SPACING, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.spacing = spacing
        self.tiles: list[FileTileWidget] = []
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)

    def set_tiles(self, tiles: list[FileTileWidget]) -> None:
        for old in self.tiles:
            old.setParent(None)
            old.deleteLater()
        self.tiles = list(tiles)
        for tile in self.tiles:
            tile.setParent(self)
            tile.show()
        self.place()

    def columns(self) -> int:
        """How many tiles fit across at their least width. One when there are no tiles to measure."""
        if not self.tiles:
            return 1
        return max(1, (self.width() + self.spacing) // (self.tiles[0].cell.width() + self.spacing))

    def place(self) -> None:
        if not self.tiles:
            self.setFixedHeight(0)
            return
        columns = self.columns()
        width = (self.width() - (columns - 1) * self.spacing) // columns
        height = max(self.tiles[0].cell.height(), int(width / ASPECT))
        for number, tile in enumerate(self.tiles):
            row, column = divmod(number, columns)
            tile.setGeometry(column * (width + self.spacing), row * (height + self.spacing), width, height)
        rows = -(-len(self.tiles) // columns)
        self.setFixedHeight(rows * height + (rows - 1) * self.spacing)

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self.place()


class SelectionBar(QtWidgets.QWidget):
    """One line under the tiles: the selected tile's name, how its file stands, and the buttons that act on it (Save, Load,
    Build Rig, Make Current). The window says which buttons the tile has and whether each can run now. action_requested emits the
    button's name ("save", "load", "build", "make_current")."""

    action_requested = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.color = QtGui.QColor(theme.GRAPH_NODE_BORDER)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(STRIPE_WIDTH + 8, 2, 0, 2)
        self.title = QtWidgets.QLabel()
        self.title.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)   # a long name never widens the window
        font = QtGui.QFont(self.title.font())
        font.setBold(True)
        self.title.setFont(font)
        self.pill = QtWidgets.QLabel()
        layout.addWidget(self.title, 1)
        layout.addWidget(self.pill)
        self.buttons: dict[str, QtWidgets.QPushButton] = {}
        for name, text in ACTION_TEXTS:
            button = QtWidgets.QPushButton(text)
            button.clicked.connect(lambda checked=False, name=name: self.action_requested.emit(name))
            layout.addWidget(button)
            self.buttons[name] = button
        self.show_tile(None, {})

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(self.color)
        painter.drawRoundedRect(QtCore.QRectF(0, 0, STRIPE_WIDTH, self.height()), 2, 2)

    def show_tile(self, tile, actions: dict[str, tuple[bool, str]]) -> None:
        """Names the tile (None: nothing selected). `actions` maps a button's name to (enabled, tool tip). A button not in it is hidden."""
        self.color = QtGui.QColor(theme.FILE_TYPE_COLORS.get(tile.key, theme.GRAPH_MAP_NODE) if tile is not None else theme.GRAPH_NODE_BORDER)
        self.title.setText("Select a tile" if tile is None else (f"{tile.label}: {tile.owner}" if tile.owner else tile.label))
        theme.set_flag(self.title, "muted", tile is None)
        state = tile_state(tile) if tile is not None else ""
        self.pill.setText(state)
        self.pill.setVisible(bool(state))
        theme.set_flag(self.pill, "error", state == "Problem")
        theme.set_flag(self.pill, "warning", state == "Not saved")
        for name, button in self.buttons.items():
            shown = name in actions
            button.setVisible(shown)
            if shown:
                enabled, tip = actions[name]
                button.setEnabled(enabled)
                button.setToolTip(tip)
        self.update()


class InfoPane(QtWidgets.QScrollArea):
    """What the selected tile's file says, laid out to read: the facts in two columns and the long text below. It is a few lines
    tall and scrolls, so a long text cannot push the tiles away."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFixedHeight(INFO_LINES * self.fontMetrics().lineSpacing() + 12)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.body = QtWidgets.QWidget()
        self.body.setObjectName("transparentScrollContents")
        self.viewport().setObjectName("transparentScrollViewport")
        self.setObjectName("transparentScroll")
        layout = QtWidgets.QVBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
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

    def facts_of(self, tile) -> list[tuple[str, str]]:
        """(name, text) of what the pane says of a tile: what its file is, when it was saved, and what Save and Load would say."""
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
            widget = item.widget()
            if widget is not None:
                widget.hide()   # gone at once; deleteLater alone leaves it painted over the new facts until the event loop runs
                widget.setParent(None)
                widget.deleteLater()
        self.values = {}
        self.facts.setVisible(tile is not None)
        self.hint.setVisible(tile is None)
        if tile is None:
            self.more.setText("")
            self.more.setVisible(False)
            return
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


class FileTilesView(QtWidgets.QWidget):
    """The scrolling grid of tiles. set_sections shows assetfiles.TileSection, in order, as one grid; the selected tile (by file
    type and owner) stays selected across a refill when it is still there. tile_selected(tile or None) says the selection
    changed or was refilled; tile_activated(tile) and tile_menu_requested(tile, global position) say what else the user did."""

    tile_selected = QtCore.Signal(object)
    tile_activated = QtCore.Signal(object)
    tile_menu_requested = QtCore.Signal(object, QtCore.QPoint)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.flow = TileFlow()
        layout.addWidget(scroll_page(self.flow), 1)
        self.tiles: dict[tuple[str, str | None], FileTileWidget] = {}
        self.selected: tuple[str, str | None] | None = None

    def set_sections(self, sections: list) -> None:
        """Replaces the tiles. The selected tile is kept (and announced again, for it may have changed) when it is still there."""
        self.tiles = {}
        widgets = []
        for section in sections:
            for tile in section.tiles:
                widget = FileTileWidget(tile)
                widget.clicked.connect(self.select)
                widget.activated.connect(self.tile_activated)
                widget.menu_requested.connect(self.tile_menu_requested)
                widgets.append(widget)
                self.tiles[(tile.key, tile.owner)] = widget
        self.flow.set_tiles(widgets)
        if self.selected in self.tiles:
            widget = self.tiles[self.selected]
            widget.set_selected(True)
            self.tile_selected.emit(widget.tile)
        else:
            self.selected = None
            self.tile_selected.emit(None)

    def select(self, tile) -> None:
        """Selects a tile."""
        if self.selected in self.tiles:
            self.tiles[self.selected].set_selected(False)
        self.selected = (tile.key, tile.owner)
        if self.selected in self.tiles:
            self.tiles[self.selected].set_selected(True)
        self.tile_selected.emit(tile)
