"""The dark theme every bmaya window shares: one palette, one Qt style sheet and the few icons the sheet needs. Qt only,
no Maya. It is modelled on Visual Studio Code's Dark+: neutral greys, a single blue accent, flat controls, and a
chevron for every fold and drop-down.

apply(widget) styles a window and everything in it, so a window calls it once on its top-level widget (host.show does
that for every window it shows, and the dialog classes do it themselves). A widget that must look different sets a
property the sheet reads, instead of a style sheet of its own:

    button.setProperty("primary", True)    # the accent-coloured button of a dialog or a panel
    label.setProperty("muted", True)       # secondary text
    label.setProperty("error", True)       # a problem
    label.setProperty("warning", True)     # something to know that doesn't stop the work
"""

from __future__ import annotations

import dataclasses
import hashlib
import math
import pathlib
import string
import tempfile

from PySide6 import QtCore, QtGui, QtWidgets


@dataclasses.dataclass(frozen=True)
class Palette:
    """Every colour of the theme, as a #rrggbb string. The sheet and the icons read nothing else."""

    window: str = "#1e1f22"        # the background of a window or panel
    raised: str = "#232529"        # a section's body: a step above the window
    header: str = "#26282c"        # a section's title bar
    header_hover: str = "#2f3237"
    input: str = "#2b2d31"         # the field of a line edit, spin box, drop-down or list
    border: str = "#3a3d42"
    border_strong: str = "#43464c"  # the edge of a check box or an unfocused control that must be seen
    text: str = "#d6d8dc"
    text_muted: str = "#8b8f97"
    text_disabled: str = "#5f636b"
    button: str = "#2f3237"
    button_hover: str = "#3a3d42"
    button_pressed: str = "#26282c"
    accent: str = "#4d8fe0"
    accent_hover: str = "#6aa3e8"
    accent_pressed: str = "#3a74c0"
    accent_text: str = "#ffffff"
    selection: str = "#2a4468"     # a selected row: the accent, darkened to sit behind text
    row_hover: str = "#2a2c30"
    error: str = "#e5534b"
    warning: str = "#d9a441"
    warning_fill: str = "#3a2f17"  # a warning or error label is a pill: dark fill, coloured outline, light text (the graph's constraint pill)
    warning_line: str = "#b8862a"
    warning_text: str = "#f0c26a"
    error_fill: str = "#3a1c1b"
    error_line: str = "#a64540"
    error_text: str = "#f0928c"


DARK = Palette()

FONT_SIZE_PT = 9
RADIUS = 4

# Node graph colours (the Rig Template Editor). One per module type, constraint, solver and the like, so a type reads at a glance;
# the edge colours say what a connection means. The graph canvas is a step darker than a window.
NODE_COLORS = {
    "Layout": "#3d6fa5", "FkChain": "#1f8a70", "FkHierarchy": "#4f8f3a", "SingleJoint": "#5f6670", "Aim": "#2e9fc4",
    "TwoBoneIk": "#c0613a", "Ribbon": "#6b5bc4", "ReverseFoot": "#b0507a",
    "Constraint": "#b8862a", "PoseSolver": "#a0a838", "Remap": "#4aa3a3", "Unknown": "#8a5a5a",
}
# A module type RigModules adds later has no entry above: it takes one of these by a hash of its name, so it still reads as a module.
MODULE_FALLBACK_COLORS = ("#a5703d", "#3da58f", "#8f3d6f", "#6fa53d", "#3d4fa5")
EDGE_DRIVER = "#d9a441"
GRAPH_BACKGROUND = "#1b1c1f"
GRAPH_GRID_MINOR = "#1e1f22"
GRAPH_GRID_MAJOR = "#232428"
GRAPH_NODE_BODY = "#2b2d31"
GRAPH_NODE_BORDER = "#3f4248"
GRAPH_TEXT = "#e8eaed"         # a node's title
GRAPH_TEXT_MUTED = "#8b8f97"   # port names and the summary lines
GRAPH_SELECT = "#4d8fe0"       # a selected node's outline, the navigator's view rectangle, a matrix edge
GRAPH_EDGE = "#8b8f97"         # a DAG parent edge
GRAPH_EDGE_MATRIX = "#4d8fe0"  # a matrix parent edge (dashed)
GRAPH_MIRROR = "#3d6fa5"       # the bar under a node whose module is mirrored
GRAPH_PORT_FILL = "#1b1c1f"    # a plug is a hollow circle on the left edge, a socket a filled one on the right
GRAPH_PORT_LINE = "#aeb2ba"
# A port's colour says what it is: chain (start, mid, end), control (index_<n>), bind (bind_<n>), ik, aim, matrix (a plug with no control).
PORT_ROLE_COLORS = {"chain": "#aeb2ba", "control": "#4d8fe0", "bind": "#6fbf73", "ik": "#e0875a", "aim": "#2e9fc4", "matrix": "#b07ad9",
                    "other": "#8b8f97"}
# What a port can be used for, in the colour of the edge that use draws: a grey square (a DAG parent, and a matrix one with Shift held), a
# blue outlined square (a matrix parent only), an amber diamond (a constraint's driver, or its target). Keys are rigtemplate.graph's DAG, MATRIX, CONSTRAINT.
PORT_USE_COLORS = {"dag": GRAPH_EDGE, "matrix": GRAPH_EDGE_MATRIX, "constraint": EDGE_DRIVER}
GRAPH_PILL_FILL ="#3a2f17"   # a constraint or solver pill on its module
GRAPH_PILL_LINE = "#b8862a"
GRAPH_PILL_SELECT = "#f0b94d"
GRAPH_PILL_TEXT = "#f0c26a"
GRAPH_PANEL = "#232529"        # the navigator
GRAPH_PANEL_LINE = "#43464c"
GRAPH_MAP_NODE = "#6a6e76"
GRAPH_ERROR = "#e5534b"
GRAPH_OK = "#6fbf73"
GRAPH_COMMENT_COLORS = {"yellow": "#d6b84a", "blue": "#4d8fe0", "green": "#6fbf73", "red": "#e5534b", "grey": "#8b8f97"}   # a comment's tint, by the name the sidecar keeps
# The Asset Editor's file tiles: a stripe per file type, taken from the node colours above so a type reads as it does in the
# Rig Template Editor. Skeleton and Guides are the FkHierarchy and Aim colours, the weights the Ribbon's, the template the
# Constraint's amber.
FILE_TYPE_COLORS = {
    "skeleton": "#4f8f3a", "guides": "#2e9fc4", "markers": "#b0507a", "model": "#3d6fa5", "weights": "#6b5bc4",
    "textures": "#a0a838", "rig": "#c0613a", "shapes": "#4aa3a3", "template": "#b8862a", "poses": "#cc5555",
}
FILE_TYPE_ICONS = {   # theme icon names (see icon())
    "skeleton": "bone", "guides": "pins", "markers": "axis", "model": "plane", "weights": "brush", "textures": "checker",
    "rig": "pose", "shapes": "cv_circle", "template": "linked_squares", "poses": "bouncing_ball",
}
TILE_MIN_WIDTH = 150   # a tile is never narrower than this (more when the font is large); the grid shares out the rest of the width
SIDEBAR_BACKGROUND = "#24262a"  # the template editor's properties sidebar: a little lighter than the window, with a fine grain over it
SIDEBAR_GRAIN_LIGHT = "#ffffff"  # the grain is specks of these two, drawn at a few percent opacity
SIDEBAR_GRAIN_DARK = "#000000"

# The Data Metrics Viewer (usageviewer.py and its charts). A line, bar or dot takes its editor's colour by name; an editor with no
# entry takes a fallback by a hash of its name.
USAGE_EDITOR_COLORS = {"asset_editor": "#4d8fe0", "library": "#d9a441", "rig_template_editor": "#6fbf73",
                       "rig_panel": "#b07fd6", "skin_brush": "#e0875a", "tool": "#8b8f97"}
USAGE_FALLBACK_COLORS = ("#2e9fc4", "#d4537e", "#9aa65a", "#c97fa5")
USAGE_PANEL = SIDEBAR_BACKGROUND
USAGE_PANEL_LINE = GRAPH_NODE_BORDER
USAGE_GRID = GRAPH_NODE_BODY
USAGE_AXIS = GRAPH_PANEL_LINE
USAGE_INFO_FILL = "#1f3047"    # a picked chip, and the repeated and sequence tags
USAGE_INFO_TEXT = "#7fb0ee"
USAGE_ROW_TEXT = "#c9ccd2"     # a sidebar row's id when it is not the picked one
# A pain point's tag: (pill fill, text, the card's edge and bar). A label reads in a tag's text colour with tone=<tag>.
USAGE_TAG_STYLES = {
    "slow": (DARK.warning_fill, DARK.warning_text, DARK.warning),
    "repeated": (USAGE_INFO_FILL, USAGE_INFO_TEXT, GRAPH_SELECT),
    "sequence": (USAGE_INFO_FILL, USAGE_INFO_TEXT, GRAPH_SELECT),
    "retried": (DARK.error_fill, DARK.error_text, DARK.error),
}
# The other tones a usage label can take (tone=<name>).
USAGE_TONES = {"error": GRAPH_ERROR, "ok": GRAPH_OK, "warning": DARK.warning_text}

# The Add Driver picker's column bands (driver_picker.py), for a side whose controls have no colour.
SIDE_COLORS = {"Right": "#c0504d", "Center": "#c9a227", "Left": "#3b78c4"}

# Qt's QSS has no variables, so the palette is substituted into this with string.Template ($name).
_SHEET = string.Template("""
QWidget
{
    color: $text;
    selection-background-color: $selection;
    selection-color: $accent_text;
}

QWidget:disabled
{
    color: $text_disabled;
}

QMainWindow, QDialog, QMessageBox
{
    background: $window;
}

QMainWindow > QWidget, QDialog > QWidget
{
    background: transparent;
}

QLabel
{
    background: transparent;
}

QLabel[muted="true"]
{
    color: $text_muted;
}

QLabel[error="true"]
{
    color: $error_text;
    background: $error_fill;
    border: 1px solid $error_line;
    border-radius: 9px;
    padding: 1px 9px;
}

QLabel[warning="true"]
{
    color: $warning_text;
    background: $warning_fill;
    border: 1px solid $warning_line;
    border-radius: 9px;
    padding: 1px 9px;
}

QToolTip
{
    background: $header;
    color: $text;
    border: 1px solid $border_strong;
    padding: 3px 5px;
}

/* ---- buttons ---- */

QPushButton, QToolButton
{
    background: $button;
    color: $text;
    border: 1px solid transparent;
    border-radius: ${radius}px;
    padding: 4px 12px;
    min-height: 18px;
}

QPushButton:hover, QToolButton:hover
{
    background: $button_hover;
}

QPushButton:pressed, QToolButton:pressed
{
    background: $button_pressed;
}

QPushButton:disabled, QToolButton:disabled
{
    background: $raised;
    color: $text_disabled;
}

QPushButton:checked, QPushButton[primary="true"], QPushButton:default
{
    background: $accent;
    color: $accent_text;
}

QPushButton:checked:hover, QPushButton[primary="true"]:hover, QPushButton:default:hover
{
    background: $accent_hover;
}

QPushButton:checked:pressed, QPushButton[primary="true"]:pressed, QPushButton:default:pressed
{
    background: $accent_pressed;
}

QPushButton:checked:disabled, QPushButton[primary="true"]:disabled
{
    background: $raised;
    color: $text_disabled;
}

QToolButton
{
    background: transparent;
    padding: 3px;
}

/* A tool button that is only its icon, drawn to the button's whole size (set iconOnly and a fixed size and icon size) */
QToolButton[iconOnly="true"]
{
    padding: 0px;
    border: none;
    min-height: 0px;
}

/* ---- sections (bmaya.maya_ui.widgets.CollapsibleSection) ---- */

QFrame#collapsibleSection
{
    background: $raised;
    border: 1px solid $border;
    border-left: 3px solid $accent;
    border-radius: 6px;
}

QFrame#collapsibleSection QWidget#collapsibleBody
{
    background: transparent;
}

/* the line between the items of a list of multi-line rows (bmaya.maya_ui.templatefields.ListField) */
QFrame#listSeparator
{
    background: $border;
    border: none;
    min-height: 1px;
    max-height: 1px;
}

QPushButton#sectionHeader
{
    background: $header;
    color: $text;
    border: none;
    border-radius: 5px;
    text-align: left;
    padding: 5px 8px;
    font-weight: bold;
}

QPushButton#sectionHeader:hover
{
    background: $header_hover;
}

QPushButton#sectionHeader:checked, QPushButton#sectionHeader:pressed
{
    background: $header;
    color: $text;
}

QPushButton#sectionHeader:checked:hover
{
    background: $header_hover;
}

/* ---- text fields ---- */

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox
{
    background: $input;
    color: $text;
    border: 1px solid $border;
    border-radius: ${radius}px;
    padding: 3px 6px;
    min-height: 18px;
}

QSpinBox[unset="true"], QDoubleSpinBox[unset="true"]
{
    color: $text_muted;
}

QLineEdit:hover, QPlainTextEdit:hover, QTextEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover
{
    border-color: $border_strong;
}

QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus,
QComboBox:on
{
    border-color: $accent;
}

QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QComboBox:disabled
{
    background: $raised;
    border-color: $border;
}

/* the line edit inside a spin box: the spin box draws the frame */
QAbstractSpinBox QLineEdit, QAbstractSpinBox QLineEdit:disabled
{
    background: transparent;
    border: none;
    padding: 0px;
    min-height: 0px;
}

QLineEdit[error="true"]
{
    border-color: $error;
}

QComboBox::drop-down
{
    border: none;
    width: 20px;
}

QComboBox::down-arrow
{
    image: url($icon_chevron_down);
    width: 10px;
    height: 10px;
}

QComboBox QAbstractItemView
{
    background: $input;
    border: 1px solid $border_strong;
    outline: none;
    selection-background-color: $selection;
}

QSlider::groove:horizontal
{
    height: 4px;
    background: $border_strong;
    border-radius: 2px;
}

QSlider::sub-page:horizontal
{
    background: $accent;
    border-radius: 2px;
}

QSlider::handle:horizontal
{
    background: $text;
    width: 12px;
    margin: -4px 0;
    border-radius: 6px;
}

QSlider::handle:horizontal:hover
{
    background: $accent_hover;
}

QSpinBox::up-button, QDoubleSpinBox::up-button
{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 16px;
    border: none;
    background: transparent;
}

QSpinBox::down-button, QDoubleSpinBox::down-button
{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 16px;
    border: none;
    background: transparent;
}

QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::down-button:hover
{
    background: $button_hover;
}

QSpinBox::up-button:off, QDoubleSpinBox::up-button:off, QSpinBox::down-button:off, QDoubleSpinBox::down-button:off,
QSpinBox::up-button:disabled, QDoubleSpinBox::up-button:disabled, QSpinBox::down-button:disabled,
QDoubleSpinBox::down-button:disabled
{
    background: transparent;
}

QSpinBox::up-arrow, QDoubleSpinBox::up-arrow
{
    image: url($icon_chevron_up);
    width: 8px;
    height: 8px;
}

QSpinBox::down-arrow, QDoubleSpinBox::down-arrow
{
    image: url($icon_chevron_down);
    width: 8px;
    height: 8px;
}

QSpinBox::up-arrow:off, QDoubleSpinBox::up-arrow:off, QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled
{
    image: url($icon_chevron_up_off);
}

QSpinBox::down-arrow:off, QDoubleSpinBox::down-arrow:off, QSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:disabled
{
    image: url($icon_chevron_down_off);
}

/* ---- check boxes and radio buttons ---- */

QCheckBox, QRadioButton
{
    background: transparent;
    spacing: 7px;
}

QCheckBox::indicator, QRadioButton::indicator
{
    width: 14px;
    height: 14px;
    background: $input;
    border: 1px solid $border_strong;
}

QCheckBox::indicator
{
    border-radius: ${radius}px;
}

QRadioButton::indicator
{
    border-radius: 8px;
}

QCheckBox::indicator:hover, QRadioButton::indicator:hover
{
    border-color: $accent;
}

QCheckBox::indicator:checked
{
    background: $accent;
    border-color: $accent;
    image: url($icon_check);
}

QRadioButton::indicator:checked
{
    background: $accent;
    border-color: $accent;
    image: url($icon_dot);
}

QCheckBox::indicator:disabled, QRadioButton::indicator:disabled
{
    background: $raised;
    border-color: $border;
}

/* ---- lists, trees, tables ---- */

QListView, QTreeView, QTableView, QListWidget, QTreeWidget, QTableWidget
{
    background: $raised;
    alternate-background-color: $window;
    border: 1px solid $border;
    border-radius: 6px;
    outline: none;
}

QListView::item, QTreeView::item, QTableView::item
{
    padding: 3px 4px;
    border: none;
}

/* the selected row's accent stripe: single-column lists only, because a table or tree would repeat it in every cell */
QListView::item
{
    border-left: 3px solid transparent;
}

QListView::item:hover, QTreeView::item:hover, QTableView::item:hover
{
    background: $row_hover;
}

QListView::item:selected, QTreeView::item:selected, QTableView::item:selected
{
    background: $selection;
    color: $accent_text;
}

QListView::item:selected
{
    border-left: 3px solid $accent;
}

QTreeView::branch:has-children:closed
{
    image: url($icon_chevron_right);
}

QTreeView::branch:has-children:open
{
    image: url($icon_chevron_down);
}

QHeaderView::section
{
    background: $header;
    color: $text;
    border: none;
    border-right: 1px solid $border;
    padding: 4px 6px;
}

/* ---- group boxes, tabs, splitters ---- */

QGroupBox
{
    background: transparent;
    border: 1px solid $border;
    border-left: 3px solid $border_strong;
    border-radius: 6px;
    margin-top: 10px;
    padding-top: 6px;
}

QGroupBox::title
{
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
    color: $text_muted;
}

QScrollArea#transparentScroll, QWidget#transparentScrollViewport, QWidget#transparentScrollContents
{
    background: transparent;
}

QTabWidget::pane
{
    border: 1px solid $border;
    border-radius: 6px;
    background: $raised;
}

QTabBar::tab
{
    background: $window;
    color: $text_muted;
    padding: 5px 12px;
    border: none;
    border-top: 2px solid transparent;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
}

QTabBar::tab:hover
{
    color: $text;
}

QTabBar::tab:selected
{
    background: $raised;
    color: $text;
    border-top: 2px solid $accent;
}

QSplitter::handle
{
    background: $border;
}

/* ---- menus ---- */

QMenuBar#tabMenuBar
{
    background: transparent;
}

QMenuBar#tabMenuBar::item
{
    background: $window;
    border: 1px solid $border;
    border-radius: 4px;
    padding: 4px 10px;
    margin-right: 4px;
}

QMenuBar#tabMenuBar::item:selected, QMenuBar#tabMenuBar::item:pressed
{
    background: $header_hover;
}

QFrame#listPopup
{
    background: $window;
    border: 1px solid $border_strong;
}

QMenu
{
    background: $window;
    border: 1px solid $border_strong;
    padding: 4px 0;
}

QMenu::item
{
    padding: 4px 24px;
}

QMenu::item:selected
{
    background: $accent;
    color: $accent_text;
}

QMenu::separator
{
    height: 1px;
    background: $border;
    margin: 4px 0;
}

/* ---- scroll bars and progress ---- */

QScrollBar:vertical
{
    background: transparent;
    width: 12px;
    margin: 0;
}

QScrollBar:horizontal
{
    background: transparent;
    height: 12px;
    margin: 0;
}

QScrollBar::handle
{
    background: $button;
    border-radius: 4px;
    min-height: 24px;
    min-width: 24px;
    margin: 2px;
}

QScrollBar::handle:hover
{
    background: $button_hover;
}

QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page
{
    background: none;
    border: none;
    width: 0;
    height: 0;
}

QProgressBar
{
    background: $input;
    border: none;
    border-radius: ${radius}px;
    text-align: center;
    min-height: 14px;
}

QProgressBar::chunk
{
    background: $accent;
    border-radius: ${radius}px;
}

/* the Add Driver picker's side bands */
QLabel#sideBand
{
    color: $accent_text;
    padding: 2px 6px;
    border-radius: 2px;
}

/* ---- the Data Metrics Viewer (bmaya.maya_ui.usageviewer) ---- */

QFrame#usagePanel, QFrame#usageTile
{
    background: $usage_panel;
    border: 1px solid $usage_panel_line;
    border-radius: 6px;
}

QFrame#painCard
{
    background: $usage_panel;
    border: 1px solid $usage_panel_line;
    border-left: 3px solid $usage_panel_line;
    border-radius: 6px;
}

QLabel#panelTitle, QLabel#tileLabel, QLabel#muted
{
    color: $usage_muted;
}

QLabel#tileValue
{
    font-size: 15pt;
    font-weight: 500;
}

QLabel#heading
{
    font-size: 11pt;
    font-weight: 500;
}

QLabel#cardTitle
{
    font-weight: 500;
}

QPushButton#chip, QPushButton#range
{
    border-radius: 9px;
    padding: 2px 9px;
    background: $usage_grid;
    color: $usage_muted;
    border: none;
}

QPushButton#chip:checked
{
    background: $usage_info_fill;
    color: $usage_select;
}

QPushButton#range
{
    border-radius: 4px;
    padding: 4px 10px;
}

QPushButton#range:checked
{
    background: $usage_select;
    color: $accent_text;
}

QFrame#sidebar
{
    background: $sidebar;
    border-right: 1px solid $usage_panel_line;
}

QFrame#topBar
{
    background: $sidebar;
    border-bottom: 1px solid $usage_panel_line;
}

QListWidget#actionList
{
    background: transparent;
    border: none;
}

QLabel#pill
{
    border-radius: 9px;
    padding: 1px 8px;
    background: $usage_grid;
    color: $usage_muted;
}

QLabel#pill[tag="kind"]
{
    background: $warning_fill;
    color: $warning_text;
}
""")


def _usage_rules() -> str:
    """The rules that follow from the tags and tones: a tag's pill and card edge, and a label in a tone's colour."""
    rules = []
    for tag, (fill, text, edge) in USAGE_TAG_STYLES.items():
        rules.append(f'QLabel#pill[tag="{tag}"] {{ background: {fill}; color: {text}; }}')
        rules.append(f'QFrame#painCard[tag="{tag}"] {{ border-left-color: {edge}; }}')
    tones = USAGE_TONES | {tag: text for tag, (_, text, _) in USAGE_TAG_STYLES.items()}
    rules += [f'QLabel[tone="{tone}"] {{ color: {color}; }}' for tone, color in tones.items()]
    return "\n".join(rules)


def _draw(path: pathlib.Path, size: int, scale: int, color: str, painter_fn) -> None:
    _render(size, scale, color, painter_fn).save(str(path))


def _render(size: int, scale: int, color: str, painter_fn, pen_width: float = 1.6) -> QtGui.QImage:
    image = QtGui.QImage(size * scale, size * scale, QtGui.QImage.Format.Format_ARGB32)
    image.fill(QtCore.Qt.GlobalColor.transparent)
    image.setDevicePixelRatio(scale)
    painter = QtGui.QPainter(image)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
    qcolor = QtGui.QColor(color)
    pen = QtGui.QPen(qcolor, pen_width)
    pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter_fn(painter, size, qcolor)
    painter.end()
    return image


def _strokes(*lines: tuple[tuple[float, float], ...]):
    """A painter function that strokes each polyline given, in a 16 x 16 grid. A closed shape repeats its first
    point at the end."""
    def draw(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
        k = size / 16
        for points in lines:
            painter.drawPolyline([QtCore.QPointF(x * k, y * k) for x, y in points])
    return draw


def _polyline(*points: tuple[float, float]):
    """A painter function that strokes one polyline."""
    return _strokes(points)


def _rotate(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    """Three quarters of a circle that ends in an arrowhead, open at the top right."""
    k = size / 16
    painter.drawArc(QtCore.QRectF(3 * k, 3 * k, 10 * k, 10 * k), 90 * 16, 270 * 16)
    _strokes(((11, 7.5), (13, 5.5), (15, 7.5)))(painter, size, color)


def _dot(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawEllipse(QtCore.QPointF(size / 2, size / 2), size * 0.22, size * 0.22)


def _filled_dot(painter: QtGui.QPainter, size: int, color: QtGui.QColor, x: float, y: float, radius: float) -> None:
    """A small solid dot at (x, y) of the 16 grid, then the pen back (the shapes above stroke with it)."""
    pen = painter.pen()
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawEllipse(QtCore.QPointF(x * size / 16, y * size / 16), radius * size / 16, radius * size / 16)
    painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    painter.setPen(pen)


def _info(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    """A circle with an i: the dot above a short stem."""
    k = size / 16
    painter.drawEllipse(QtCore.QRectF(1.1 * k, 1.1 * k, 13.8 * k, 13.8 * k))   # nearly the whole grid: the icon fills its button
    _strokes(((8, 7), (8, 11.8)))(painter, size, color)
    _filled_dot(painter, size, color, 8, 4.6, 1.1)


def _warning(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    """A triangle with an exclamation mark: the stem above a dot."""
    _strokes(((8, 1.4), (15, 14.2), (1, 14.2), (8, 1.4)), ((8, 6), (8, 10)))(painter, size, color)
    _filled_dot(painter, size, color, 8, 12, 1.1)


def _error_square(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    """A rounded square with an exclamation mark: the error twin of the warning triangle."""
    k = size / 16
    painter.drawRoundedRect(QtCore.QRectF(1.4 * k, 1.4 * k, 13.2 * k, 13.2 * k), 2 * k, 2 * k)
    _strokes(((8, 4.6), (8, 9)))(painter, size, color)
    _filled_dot(painter, size, color, 8, 11.4, 1.1)


def _stroke_path(painter: QtGui.QPainter, size: int, path: QtGui.QPainterPath) -> None:
    """Strokes a path given in the 16 grid with the painter's pen, whose width does not scale."""
    painter.drawPath(QtGui.QTransform.fromScale(size / 16, size / 16).map(path))


def _fill_path(painter: QtGui.QPainter, size: int, color: QtGui.QColor, path: QtGui.QPainterPath) -> None:
    """Fills a path given in the 16 grid, with no outline."""
    painter.fillPath(QtGui.QTransform.fromScale(size / 16, size / 16).map(path), color)


def _bone(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    """A bone on the diagonal: a shaft with two knobs at each end, as one outline."""
    path = QtGui.QPainterPath()   # ten times the grid, so uniting the parts keeps the knobs round
    path.addRect(QtCore.QRectF(-50, -13.5, 100, 27))
    for x in (-52, 52):
        for y in (-17.5, 17.5):
            knob = QtGui.QPainterPath()
            knob.addEllipse(QtCore.QPointF(x, y), 20.5, 20.5)
            path = path.united(knob)
    place = QtGui.QTransform()
    place.translate(8, 8)
    place.rotate(-45)
    place.scale(0.1, 0.1)
    _stroke_path(painter, size, place.map(path.simplified()))


def _pins(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    """Three hollow pins joined by dotted links: joints that are placed and not built."""
    pins = ((3.4, 3.2), (11.6, 7), (6, 13))
    path = QtGui.QPainterPath()
    for x, y in pins:
        path.addEllipse(QtCore.QPointF(x, y), 2, 2)
    _stroke_path(painter, size, path)
    for (ax, ay), (bx, by) in zip(pins, pins[1:]):
        for t in (0.4, 0.6):
            _filled_dot(painter, size, color, ax + (bx - ax) * t, ay + (by - ay) * t, 0.65)


def _plane(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    """A plane seen at an angle, three divisions each way."""
    third_x, third_y = 7 / 3, 5.4 / 3   # one division along an edge; both edges leave the top corner, one each way
    lines = [((8 + i * third_x, 2.6 + i * third_y), (1 + i * third_x, 8 + i * third_y)) for i in range(4)]
    lines += [((8 - i * third_x, 2.6 + i * third_y), (15 - i * third_x, 8 + i * third_y)) for i in range(4)]
    _strokes(*lines)(painter, size, color)


def _brush(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    """A paintbrush: an outlined handle and solid bristles that curl to a tip at the lower left."""
    _strokes(((7.2, 7.4), (13, 1.6), (14.4, 3), (8.6, 8.8)))(painter, size, color)
    bristles = QtGui.QPainterPath(QtCore.QPointF(6.1, 7.7))
    bristles.cubicTo(3.6, 7.6, 2.9, 9.6, 2.9, 11.2)
    bristles.cubicTo(2.9, 12.6, 2.2, 13.4, 1.2, 13.9)
    bristles.cubicTo(4.4, 15.2, 8.6, 14, 8.4, 10)
    bristles.closeSubpath()
    _fill_path(painter, size, color, bristles)


def _checker(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    """A 2 x 2 checkerboard."""
    squares = QtGui.QPainterPath()
    squares.addRect(QtCore.QRectF(2.5, 2.5, 5.5, 5.5))
    squares.addRect(QtCore.QRectF(8, 8, 5.5, 5.5))
    _fill_path(painter, size, color, squares)
    _strokes(((2.5, 2.5), (13.5, 2.5), (13.5, 13.5), (2.5, 13.5), (2.5, 2.5)))(painter, size, color)


def _cv_circle(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    """A control's curve: a circle with a CV at each quarter."""
    circle = QtGui.QPainterPath()
    circle.addEllipse(QtCore.QPointF(8, 8), 5.4, 5.4)
    _stroke_path(painter, size, circle)
    cvs = QtGui.QPainterPath()
    for x, y in ((8, 2.6), (13.4, 8), (8, 13.4), (2.6, 8)):
        cvs.addRect(QtCore.QRectF(x - 1.6, y - 1.6, 3.2, 3.2))
    _fill_path(painter, size, color, cvs)


def _linked_squares(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    """Two squares joined by a curve: two nodes of a graph and their edge."""
    path = QtGui.QPainterPath()
    path.addRect(QtCore.QRectF(1.5, 1.8, 4.6, 4.6))
    path.addRect(QtCore.QRectF(9.9, 9.6, 4.6, 4.6))
    path.moveTo(6.1, 4.1)
    path.cubicTo(11, 4.1, 5, 11.9, 9.9, 11.9)
    _stroke_path(painter, size, path)


def _bouncing_ball(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    """A solid ball over its ghost, a dotted circle."""
    _filled_dot(painter, size, color, 8, 4, 3.3)
    for i in range(8):
        angle = math.radians(22.5 + 45 * i)
        _filled_dot(painter, size, color, 8 + 3 * math.cos(angle), 11.7 + 3 * math.sin(angle), 0.62)


# icon name -> (colour field of the palette, painter function). The shapes are in a 16 x 16 grid.
_ICONS = {
    "chevron_down": ("text", _polyline((3.5, 6), (8, 10.5), (12.5, 6))),
    "chevron_right": ("text", _polyline((6, 3.5), (10.5, 8), (6, 12.5))),
    "chevron_up": ("text", _polyline((3.5, 10), (8, 5.5), (12.5, 10))),
    # the arrows of a spin box that can't step that way
    "chevron_up_off": ("text_disabled", _polyline((3.5, 10), (8, 5.5), (12.5, 10))),
    "chevron_down_off": ("text_disabled", _polyline((3.5, 6), (8, 10.5), (12.5, 6))),
    "check": ("accent_text", _polyline((3.5, 8.5), (6.5, 11.5), (12.5, 4.5))),
    "dot": ("accent_text", _dot),
    "plus": ("text", _strokes(((8, 3), (8, 13)), ((3, 8), (13, 8)))),
    "minus": ("text", _polyline((3, 8), (13, 8))),
    "close": ("text", _strokes(((4, 4), (12, 12)), ((12, 4), (4, 12)))),
    # two triangles facing each other across the centre line
    "mirror": ("text", _strokes(((8, 2), (8, 14)), ((6, 4.5), (6, 11.5), (2, 8), (6, 4.5)),
                                ((10, 4.5), (10, 11.5), (14, 8), (10, 4.5)))),
    "rotate": ("text", _rotate),
    # a diagonal with an arrowhead at each end
    "scale": ("text", _strokes(((3.5, 12.5), (12.5, 3.5)), ((3.5, 8.5), (3.5, 12.5), (7.5, 12.5)),
                               ((8.5, 3.5), (12.5, 3.5), (12.5, 7.5)))),
    # a cross with four arrowheads
    "translate": ("text", _strokes(((8, 2), (8, 14)), ((2, 8), (14, 8)), ((6, 4), (8, 2), (10, 4)),
                                   ((6, 12), (8, 14), (10, 12)), ((4, 6), (2, 8), (4, 10)),
                                   ((12, 6), (14, 8), (12, 10)))),
    # a keyframe: the diamond of Maya's timeline
    "key": ("text", _strokes(((8, 2), (14, 8), (8, 14), (2, 8), (8, 2)))),
    # a pose: a figure with its arms out
    "pose": ("text", _strokes(((6.5, 2), (9.5, 2), (9.5, 5), (6.5, 5), (6.5, 2)), ((8, 5), (8, 9.5)),
                              ((3, 7), (8, 6), (13, 7)), ((5, 14), (8, 9.5), (11, 14)))),
    # a module: a cube, three faces meeting at the centre
    "module": ("text", _strokes(((8, 2), (13.5, 5), (13.5, 11), (8, 14), (2.5, 11), (2.5, 5), (8, 2)),
                                ((2.5, 5), (8, 8), (13.5, 5)), ((8, 8), (8, 14)))),
    # a floppy disk: the body with a cut corner, the shutter and the label
    "save": ("text", _strokes(((2.5, 2.5), (11.5, 2.5), (13.5, 4.5), (13.5, 13.5), (2.5, 13.5), (2.5, 2.5)),
                              ((5, 2.5), (5, 6), (10, 6), (10, 2.5)), ((5, 13.5), (5, 9.5), (11, 9.5), (11, 13.5)))),
    # an arrow up out of a tray
    "load": ("text", _strokes(((8, 10), (8, 2)), ((4.5, 5.5), (8, 2), (11.5, 5.5)),
                              ((2.5, 10.5), (2.5, 13.5), (13.5, 13.5), (13.5, 10.5)))),
    # an eye: the lens and the pupil
    "eye": ("text", _strokes(((1.5, 8), (5, 4.5), (8, 4), (11, 4.5), (14.5, 8), (11, 11.5), (8, 12), (5, 11.5), (1.5, 8)),
                             ((7, 7), (9, 7), (9, 9), (7, 9), (7, 7)))),
    # cross hairs around a square: capture what is under them
    "target": ("text", _strokes(((8, 1.5), (8, 5)), ((8, 11), (8, 14.5)), ((1.5, 8), (5, 8)), ((11, 8), (14.5, 8)),
                                ((5.5, 5.5), (10.5, 5.5), (10.5, 10.5), (5.5, 10.5), (5.5, 5.5)))),
    # a pencil, tip at the lower left
    "pencil": ("text", _strokes(((3, 13), (3.5, 10), (11, 2.5), (13.5, 5), (6, 12.5), (3, 13)), ((9, 4.5), (11.5, 7)))),
    # a folder with its tab
    "folder": ("text", _strokes(((2, 4.5), (6.5, 4.5), (8, 6.5), (14, 6.5), (14, 13), (2, 13), (2, 4.5)))),
    # the Asset Editor's file types (FILE_TYPE_ICONS)
    "bone": ("text", _bone),
    "pins": ("text", _pins),
    # three arrows from one origin
    "axis": ("text", _strokes(((6, 10), (6, 1.8)), ((3.8, 4), (6, 1.8), (8.2, 4)), ((6, 10), (14.2, 10)),
                              ((12, 7.8), (14.2, 10), (12, 12.2)), ((6, 10), (2, 14)), ((2, 11.2), (2, 14), (4.8, 14)))),
    "plane": ("text", _plane),
    "brush": ("text", _brush),
    "checker": ("text", _checker),
    "cv_circle": ("text", _cv_circle),
    "linked_squares": ("text", _linked_squares),
    "bouncing_ball": ("text", _bouncing_ball),
    # a note's icons, in the accent and warning colours: a circle with an i, and a triangle with an exclamation mark
    "info": ("accent_hover", _info),
    "warning": ("warning", _warning),
    "error_square": ("error", _error_square),
}


def _joints(painter: QtGui.QPainter, size: int, color: QtGui.QColor, *points: tuple[float, float], radius: float = 1.5) -> None:
    """A solid dot at each point of the 16 grid."""
    for x, y in points:
        _filled_dot(painter, size, color, x, y, radius)


def _fk_chain(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    _strokes(((3, 13), (8, 8), (13, 3)))(painter, size, color)
    _joints(painter, size, color, (3, 13), (8, 8), (13, 3))


def _fk_hierarchy(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    _strokes(((8, 3), (8, 7), (3.5, 7), (3.5, 12.5)), ((8, 7), (12.5, 7), (12.5, 12.5)), ((8, 7), (8, 12.5)))(painter, size, color)
    _joints(painter, size, color, (8, 3), (3.5, 12.5), (8, 12.5), (12.5, 12.5))


def _single_joint(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    k = size / 16
    painter.drawEllipse(QtCore.QRectF(3.5 * k, 3.5 * k, 9 * k, 9 * k))
    _joints(painter, size, color, (8, 8), radius=1.6)


def _aim(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    _strokes(((2, 8), (13.5, 8)), ((10, 4.5), (13.5, 8), (10, 11.5)))(painter, size, color)
    _joints(painter, size, color, (2.5, 8), radius=1.6)


def _two_bone_ik(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    k = size / 16
    _strokes(((3, 3), (7, 9), (11, 11)))(painter, size, color)
    _joints(painter, size, color, (3, 3), (7, 9))
    painter.drawRect(QtCore.QRectF(10.5 * k, 10 * k, 4 * k, 4 * k))   # the ik handle


def _ribbon(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    _strokes(((1.5, 6), (5, 3.5), (8, 6), (11, 8.5), (14.5, 6)), ((1.5, 11), (5, 8.5), (8, 11), (11, 13.5), (14.5, 11)),
             ((1.5, 6), (1.5, 11)), ((14.5, 6), (14.5, 11)))(painter, size, color)


def _reverse_foot(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    _strokes(((4, 2.5), (4, 9), (2, 12.5), (14, 12.5), (14, 10.5), (8.5, 8.5), (7, 2.5), (4, 2.5)))(painter, size, color)


def _layout_icon(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    _strokes(*[((x, y), (x + 5, y), (x + 5, y + 5), (x, y + 5), (x, y)) for x in (2, 9) for y in (2, 9)])(painter, size, color)


def _remap(painter: QtGui.QPainter, size: int, color: QtGui.QColor) -> None:
    _strokes(((2, 2), (2, 14), (14, 14)), ((3.5, 12.5), (7, 11.5), (9, 7), (11, 4), (14, 3.5)))(painter, size, color)


_NODE_ICONS = {
    "Layout": _layout_icon, "FkChain": _fk_chain, "FkHierarchy": _fk_hierarchy, "SingleJoint": _single_joint, "Aim": _aim,
    "TwoBoneIk": _two_bone_ik, "Ribbon": _ribbon, "ReverseFoot": _reverse_foot, "Remap": _remap,
}


def paint_node_icon(painter: QtGui.QPainter, type_name: str, rect: QtCore.QRectF, color: QtGui.QColor) -> None:
    """The icon of a module (or remap) type, drawn in `rect` in `color`: a chain of joints for an FkChain, a tree for an
    FkHierarchy, a limb ending in a handle for a TwoBoneIk, and so on. A type with no icon of its own gets the module's cube."""
    painter.save()
    painter.translate(rect.topLeft())
    pen = QtGui.QPen(color, max(1.0, 1.3 * rect.width() / 16))
    pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    _NODE_ICONS.get(type_name, _ICONS["module"][1])(painter, rect.width(), color)
    painter.restore()


def icon_folder(palette: Palette = DARK) -> pathlib.Path:
    """The folder of the theme's icon files, drawn on first use and named after the palette, so a changed colour
    never meets a stale file. A style sheet can only name an image by its path, which is why they are files."""
    key = hashlib.sha1(repr(palette).encode()).hexdigest()[:10]
    folder = pathlib.Path(tempfile.gettempdir()) / "bmaya_theme" / key
    if not all((folder / f"{name}.png").exists() for name in _ICONS):
        folder.mkdir(parents=True, exist_ok=True)
        for name, (field, painter_fn) in _ICONS.items():
            color = getattr(palette, field)
            _draw(folder / f"{name}.png", 16, 1, color, painter_fn)
            _draw(folder / f"{name}@2x.png", 16, 2, color, painter_fn)
    return folder


def icon(name: str, palette: Palette = DARK) -> QtGui.QIcon:
    """A theme icon for widgets that set one in code (button.setIcon(theme.icon("key"))). The names are the keys of
    _ICONS: chevron_down, chevron_right, chevron_up, check, dot (the last two are white, for the accent colour), and,
    in the text colour, plus, minus, close, mirror, rotate, scale, translate, key, pose, module, save, load, eye, target, pencil and folder,
    the Asset Editor's file types (bone, pins, axis, plane, brush, checker, cv_circle, linked_squares and bouncing_ball),
    and two coloured ones for a note: info (the accent, a circle with an i) and warning (a triangle with an exclamation mark), and error_square (the same in a red square)."""
    return QtGui.QIcon(str(icon_folder(palette) / f"{name}.png"))


def sized_icon(name: str, size: int, palette: Palette = DARK) -> QtGui.QIcon:
    """A theme icon drawn at size x size pixels (twice that on a 2x screen), for a button that shows only the icon.
    Set the same size with button.setIconSize, so the drawing is sharp, not a 16 pixel file stretched. The pen is
    1.2 px wide in the 16 grid (a quarter thinner than the 16 pixel icons, which a larger icon does not need), and is
    scaled with the icon."""
    field, painter_fn = _ICONS[name]
    pixmap = QtGui.QPixmap.fromImage(_render(size, 2, getattr(palette, field), painter_fn, pen_width=1.2 * size / 16))
    return QtGui.QIcon(pixmap)


def stylesheet(palette: Palette = DARK) -> str:
    """The theme's Qt style sheet."""
    folder = icon_folder(palette)
    values = dataclasses.asdict(palette)
    values.update({f"icon_{name}": (folder / f"{name}.png").as_posix() for name in _ICONS})
    values.update(radius=RADIUS, sidebar=SIDEBAR_BACKGROUND, usage_panel=USAGE_PANEL, usage_panel_line=USAGE_PANEL_LINE,
                  usage_grid=USAGE_GRID, usage_muted=GRAPH_TEXT_MUTED, usage_select=GRAPH_SELECT, usage_info_fill=USAGE_INFO_FILL)
    return _SHEET.substitute(values) + _usage_rules()


def sized_font(base: QtGui.QFont, points: int) -> QtGui.QFont:
    """A copy of a font at another point size, for text that is painted."""
    font = QtGui.QFont(base)
    font.setPointSize(points)
    return font


def paint_error_badge(painter: QtGui.QPainter, center: QtCore.QPointF, radius: float) -> None:
    """The mark of a thing with an error on a painted tile or graph node: a red disc with a white "!" in the painter's
    font. It leaves the painter's pen and brush changed."""
    painter.setBrush(QtGui.QColor(GRAPH_ERROR))
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.drawEllipse(center, radius, radius)
    painter.setPen(QtGui.QColor(DARK.accent_text))
    painter.drawText(QtCore.QRectF(center.x() - radius, center.y() - radius, 2 * radius, 2 * radius),
                     QtCore.Qt.AlignmentFlag.AlignCenter, "!")


def set_flag(widget: QtWidgets.QWidget, name: str, value: bool | str) -> None:
    """Sets a theme property (error, muted, warning, tone) on a widget that is already shown, and applies it. A property
    is only read again by a polish, and widget.style() hands back a deleted object in a GUI Maya, so the widget's
    own style sheet is set again to the same text, which polishes it."""
    widget.setProperty(name, value)
    widget.setStyleSheet(widget.styleSheet())


def apply(widget: QtWidgets.QWidget, palette: Palette = DARK) -> None:
    """Styles a top-level widget and everything inside it. A style sheet and the font are set on the widget itself,
    never on the application, so Maya's own windows keep their look."""
    widget.setFont(sized_font(widget.font(), FONT_SIZE_PT))
    # A plain QWidget paints no background of its own, and a rule for every QWidget would also paint the labels.
    window_palette = widget.palette()
    window_palette.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor(palette.window))
    widget.setPalette(window_palette)
    widget.setAutoFillBackground(True)
    widget.setStyleSheet(stylesheet(palette))
