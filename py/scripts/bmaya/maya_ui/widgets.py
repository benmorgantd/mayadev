"""Editors built from type hints, and the two forms made of them: a dataclass's fields (DataclassForm) and a
function's arguments (SignatureForm). Qt only, no Maya (RigModules design/mayadev-ui.md, D49).

field_widget makes one value's widget from its type hint, and show_value and read_value put a value in it and take
it out. A bool is a check box, an int or float a spin box, a str a line edit, a Literal or Enum a drop-down, and
anything else is JSON text.
"""

from __future__ import annotations

import dataclasses
import enum
import inspect
import json
import typing
from collections.abc import Callable

import shiboken6
from PySide6 import QtCore, QtGui, QtWidgets

import bmaya.core.log
import bmaya.core.usage
from bmaya.core.asset.textures import IMAGE_EXTENSIONS
from bmaya.core.prompts import ImagePath
from bmaya.core.tool_registry import unwrap_optional
from bmaya.maya_ui import theme

SPIN_LIMIT = 1_000_000_000
ICON_BUTTON_SIZE = 32   # a NoticeBar's icon button, in pixels
LIST_POPUP_MIN_WIDTH = 260   # a ListPopup's list, in pixels
LIST_POPUP_MIN_HEIGHT = 120


def show_message(label: QtWidgets.QLabel, text: str, error: bool) -> None:
    """Sets a label's text, as the error pill when it reports a problem. An empty label never shows a pill."""
    label.setText(text)
    theme.set_flag(label, "error", error and bool(text))


class StatusLine(QtWidgets.QLabel):
    """A window's line for what its last action did: say() a result, show_error() a problem (the error pill), clear()
    it. With hide_when_empty it takes no room while it has nothing to say, so add it to its layout before it says
    anything."""

    def __init__(self, parent: QtWidgets.QWidget | None = None, hide_when_empty: bool = False) -> None:
        super().__init__(parent)
        self.hide_when_empty = hide_when_empty
        self.setWordWrap(True)
        if hide_when_empty:
            self.setVisible(False)

    def say(self, text: str) -> None:
        self._set(text, False)

    def show_error(self, text: str) -> None:
        self._set(text, True)

    def clear(self) -> None:
        self._set("", False)

    def _set(self, text: str, error: bool) -> None:
        show_message(self, text, error)
        if self.hide_when_empty:
            self.setVisible(bool(text))


def run_command(action: str, command: Callable[[], object], errors: tuple[type[Exception], ...], status) -> bool:
    """command(), recorded as the usage id `action` (bmaya.core.usage; "" for a run that is not a person's, which is
    not recorded). One of `errors` goes to the log, where every tool's errors go, and to status.show_error, and never
    reaches Qt; anything else is raised. True when it ran. status is a StatusLine, or a window with its own
    show_error. It is not cleared here: the window says when a line is out of date."""
    try:
        bmaya.core.usage.call(action, command)
    except errors as error:
        bmaya.core.log.error(str(error))
        status.show_error(str(error))
        return False
    return True


def show_text_dialog(parent: QtWidgets.QWidget | None, title: str, text: str) -> QtWidgets.QDialog:
    """Opens a read-only dialog (scrolls) with a long text, and returns it. It deletes itself when it closes, so a
    dialog opened again and again does not pile up under its parent."""
    dialog = QtWidgets.QDialog(parent)
    dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, True)
    dialog.setWindowTitle(title)
    theme.apply(dialog)
    dialog.resize(560, 360)
    layout = QtWidgets.QVBoxLayout(dialog)
    view = QtWidgets.QPlainTextEdit(text)
    view.setReadOnly(True)
    layout.addWidget(view, 1)
    buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.open()
    return dialog


def build_report_dialog(parent: QtWidgets.QWidget, title: str, text: str, accept_text: str) -> QtWidgets.QDialog:
    """A confirm that shows a long report in a scrolling, resizable box, so its buttons are always reachable."""
    dialog = QtWidgets.QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setSizeGripEnabled(True)
    dialog.resize(560, 420)
    layout = QtWidgets.QVBoxLayout(dialog)
    report = QtWidgets.QPlainTextEdit(text)
    report.setReadOnly(True)
    layout.addWidget(report)
    buttons = QtWidgets.QDialogButtonBox()
    buttons.addButton(accept_text, QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
    buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return dialog


def confirm_report(parent: QtWidgets.QWidget, title: str, text: str, accept_text: str) -> bool:
    """Asks with the report in view. True to go ahead."""
    return build_report_dialog(parent, title, text, accept_text).exec() == QtWidgets.QDialog.DialogCode.Accepted


class NoticeBar(QtWidgets.QWidget):
    """A one-line note with an icon, for text that can be long: the line is a short summary, the icon opens the whole text in
    a dialog (read-only, scrolls). The bar never grows with the text, so a long list cannot push the rest of a window out of
    view. It is hidden while there is no text. `kind` is "info" (a blue circle with an i, for what was left out or done for the
    user) or "warning" (a yellow triangle, for something that may need their attention)."""

    def __init__(self, title: str, kind: str = "info", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.title = title
        self.details = ""
        self.details_dialog: QtWidgets.QDialog | None = None
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.button = QtWidgets.QToolButton()
        self.button.setAutoRaise(True)
        self.button.setProperty("iconOnly", True)   # the theme drops the button's padding, so the icon is the whole button
        self.button.setFixedSize(ICON_BUTTON_SIZE, ICON_BUTTON_SIZE)
        self.button.setIconSize(QtCore.QSize(ICON_BUTTON_SIZE, ICON_BUTTON_SIZE))
        self.button.setIcon(theme.sized_icon(kind, ICON_BUTTON_SIZE))   # drawn at 2x for this size: sharp, not a small icon stretched
        self.button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(self.show_details)
        self.label = QtWidgets.QLabel()
        self.label.setProperty("muted", True)
        self.label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)   # one line, whatever it says
        layout.addWidget(self.button)
        layout.addWidget(self.label, 1)
        self.setVisible(False)

    def set_notice(self, summary: str, details: str) -> None:
        """The summary line and the full text. Empty details hide the bar."""
        self.details = details
        self.label.setText(summary)
        self.button.setToolTip(f"{summary}\nClick for details.")
        self.setVisible(bool(details))

    def show_details(self) -> None:
        self.details_dialog = show_text_dialog(self.window(), self.title, self.details)   # kept for a test to inspect


ISSUE_ICON_SIZE = 16
ISSUE_POPUP_WIDTH = 460
ISSUE_POPUP_HEIGHT = 240


class IssueIndicators(QtWidgets.QWidget):
    """Two small badges for a window's problems: a yellow triangle with the number of warnings and a red square with the number
    of errors. A badge shows only while it has something to say. Clicking one opens its lines in a popup that scrolls and
    never grows past ISSUE_POPUP_HEIGHT, so twenty errors cost the window no more room than one. The popup closes when the
    mouse goes elsewhere. The whole widget is hidden while there is nothing to show. Qt only."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.lines: dict[str, list[str]] = {"warning": [], "error": []}
        self.buttons: dict[str, QtWidgets.QToolButton] = {}
        self.popup: QtWidgets.QFrame | None = None   # kept for a test to inspect
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for kind, icon_name in (("warning", "warning"), ("error", "error_square")):
            button = QtWidgets.QToolButton()
            button.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setIcon(theme.sized_icon(icon_name, ISSUE_ICON_SIZE))
            button.setIconSize(QtCore.QSize(ISSUE_ICON_SIZE, ISSUE_ICON_SIZE))
            button.setAutoRaise(True)
            button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            button.setAccessibleName(f"{kind.capitalize()}s")
            button.clicked.connect(lambda checked=False, kind=kind: self.show_popup(kind))
            button.setVisible(False)
            layout.addWidget(button)
            self.buttons[kind] = button
        self.setVisible(False)

    def set_issues(self, warnings: list[str], errors: list[str]) -> None:
        """Shows the counts of the two lists. An empty list hides its badge."""
        for kind, lines in (("warning", warnings), ("error", errors)):
            self.lines[kind] = list(lines)
            button = self.buttons[kind]
            button.setText(str(len(lines)))
            noun = kind if len(lines) == 1 else kind + "s"
            button.setToolTip(f"{len(lines)} {noun}. Click to read them.")
            button.setVisible(bool(lines))
        self.setVisible(bool(warnings or errors))

    def show_popup(self, kind: str) -> None:
        """Opens the lines of `kind` under its badge, in a list that scrolls."""
        if self.popup is not None:
            self.popup.close()
        popup = QtWidgets.QFrame(self, QtCore.Qt.WindowType.Popup)
        popup.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, True)
        theme.apply(popup)
        layout = QtWidgets.QVBoxLayout(popup)
        layout.setContentsMargins(4, 4, 4, 4)
        view = QtWidgets.QListWidget()
        view.setWordWrap(True)
        view.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        view.addItems(self.lines[kind])
        layout.addWidget(view)
        popup.setFixedSize(ISSUE_POPUP_WIDTH, ISSUE_POPUP_HEIGHT)
        button = self.buttons[kind]
        popup.move(button.mapToGlobal(QtCore.QPoint(0, button.height())))
        popup.show()
        self.popup = popup


class FlowBox(QtWidgets.QWidget):
    """A row of widgets that wraps onto more rows when the window is narrow, so a button keeps its own size hint instead
    of being squeezed. Its minimum width is its widest child. It is a plain widget that places its children itself, with no
    layout items to go stale, so add it with layout.addWidget(box) and fill it with box.addWidget(child)."""

    def __init__(self, parent: QtWidgets.QWidget | None = None, spacing: int = 6) -> None:
        super().__init__(parent)
        self._children: list[QtWidgets.QWidget] = []
        self._spacing = spacing
        policy = QtWidgets.QSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def addWidget(self, child: QtWidgets.QWidget) -> None:
        child.setParent(self)
        child.installEventFilter(self)   # a child that shows, hides or changes its text re-flows the row
        self._children.append(child)
        child.show()
        self.updateGeometry()
        self._place(self.width(), apply=True)

    def removeWidget(self, child: QtWidgets.QWidget) -> None:
        """Takes a child out of the row. The caller deletes it or keeps it."""
        if child in self._children:
            self._children.remove(child)
            child.removeEventFilter(self)
        self.updateGeometry()
        self._place(self.width(), apply=True)

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if event.type() in (QtCore.QEvent.Type.Show, QtCore.QEvent.Type.Hide, QtCore.QEvent.Type.LayoutRequest,
                            QtCore.QEvent.Type.FontChange):
            QtCore.QTimer.singleShot(0, self._reflow)
        return False

    def _reflow(self) -> None:
        self.updateGeometry()
        self._place(self.width(), apply=True)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(width, apply=False)

    def minimumSizeHint(self) -> QtCore.QSize:
        widest = max((child.minimumSizeHint().width() for child in self._shown()), default=0)
        return QtCore.QSize(widest, self._place(max(widest, 1), apply=False))

    def sizeHint(self) -> QtCore.QSize:
        width = sum(child.sizeHint().width() + self._spacing for child in self._shown())
        return QtCore.QSize(width, self._place(max(width, 1), apply=False))

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._place(event.size().width(), apply=True)

    def _shown(self) -> list[QtWidgets.QWidget]:
        # A widget is out of the row only when it was hidden on purpose: one never shown yet reads as hidden too.
        alive = [child for child in self._children if shiboken6.isValid(child)]
        self._children = alive
        return [child for child in alive
                if not (child.isHidden() and child.testAttribute(QtCore.Qt.WidgetAttribute.WA_WState_ExplicitShowHide))]

    def _place(self, width: int, apply: bool) -> int:
        """Lays the children out in rows no wider than width and returns the height they need."""
        x, y, row_height = 0, 0, 0
        for child in self._shown():
            hint = child.sizeHint().expandedTo(child.minimumSizeHint())
            if x > 0 and x + hint.width() > width:
                x = 0
                y += row_height + self._spacing
                row_height = 0
            if apply:
                child.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), hint))
            x += hint.width() + self._spacing
            row_height = max(row_height, hint.height())
        return y + row_height


def scroll_page(contents: QtWidgets.QWidget) -> QtWidgets.QScrollArea:
    """Puts a page in a scroll area that keeps the page at its size hint: a window smaller than the page scrolls it, and
    never squeezes its fields. The area paints transparent (theme.py), so the page keeps the window's colour, and there is
    no horizontal bar, since a page wraps to the width."""
    scroll = QtWidgets.QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    scroll.setObjectName("transparentScroll")
    scroll.viewport().setObjectName("transparentScrollViewport")
    contents.setObjectName("transparentScrollContents")
    scroll.setWidget(contents)
    return scroll


def command_button(text: str, icon: str | None, tip: str, on_click: Callable[[], object] | None = None) -> QtWidgets.QPushButton:
    """A push button with a tool tip, a theme icon (theme.icon's names; None or "" for none) and what a click runs. on_click takes
    no argument, so a caller binds what it runs, such as its own run() that logs a problem."""
    button = QtWidgets.QPushButton(text)
    if icon:
        button.setIcon(theme.icon(icon))
    button.setToolTip(tip)
    if on_click is not None:
        button.clicked.connect(lambda checked=False: on_click())
    return button


def search_edit(placeholder: str, parent: QtWidgets.QWidget | None = None) -> QtWidgets.QLineEdit:
    """A search box's line: a hint of what to type and a clear button. What matches is the caller's, with
    bmaya.core.textfilter (every word, any order, ignoring case) unless it says otherwise."""
    line = QtWidgets.QLineEdit(parent)
    line.setPlaceholderText(placeholder)
    line.setClearButtonEnabled(True)
    return line


class PathEdit(QtWidgets.QWidget):
    """A line for a file's path with a Browse button, for an ImagePath field. line is the editable text."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.line = QtWidgets.QLineEdit()
        self.line.setPlaceholderText("none")
        self.browse_button = QtWidgets.QPushButton("Browse...")
        self.browse_button.clicked.connect(self.browse)
        layout.addWidget(self.line, 1)
        layout.addWidget(self.browse_button)

    def browse(self) -> None:
        """Asks for an image file, starting beside the current one. Cancel changes nothing."""
        patterns = " ".join("*" + extension for extension in IMAGE_EXTENSIONS)
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Pick an image", self.line.text(), f"Images ({patterns})")
        if path:
            self.line.setText(path)


def _is_enum(hint: object) -> bool:
    return inspect.isclass(hint) and issubclass(hint, enum.Enum)


def field_widget(hint: object, on_change: Callable[[], None] | None = None) -> QtWidgets.QWidget:
    """The editor for a value of this type. on_change is called, with no arguments, when the user edits it."""
    hint = unwrap_optional(hint)
    if hint is bool:
        widget = QtWidgets.QCheckBox()
        signal = widget.toggled
    elif hint is int:
        widget = QtWidgets.QSpinBox()
        widget.setRange(-SPIN_LIMIT, SPIN_LIMIT)
        signal = widget.valueChanged
    elif hint is float:
        widget = QtWidgets.QDoubleSpinBox()
        widget.setRange(-float(SPIN_LIMIT), float(SPIN_LIMIT))
        widget.setDecimals(6)
        signal = widget.valueChanged
    elif hint is ImagePath:
        widget = PathEdit()
        signal = widget.line.textChanged
    elif hint is str:
        widget = QtWidgets.QLineEdit()
        signal = widget.textChanged
    elif typing.get_origin(hint) is typing.Literal:
        widget = QtWidgets.QComboBox()
        for option in typing.get_args(hint):
            widget.addItem(str(option), option)
        signal = widget.currentIndexChanged
    elif _is_enum(hint):
        widget = QtWidgets.QComboBox()
        for member in hint:
            widget.addItem(member.name, member.value)
        signal = widget.currentIndexChanged
    else:
        widget = QtWidgets.QLineEdit()
        widget.setPlaceholderText("JSON value")
        signal = widget.textChanged
    if on_change is not None:
        signal.connect(lambda *_: on_change())
    return widget


def show_value(widget: QtWidgets.QWidget, hint: object, value: object) -> None:
    """Shows value in a widget made by field_widget for the same hint. An Enum field takes a member or a member's
    value."""
    hint = unwrap_optional(hint)
    if _is_enum(hint) and isinstance(value, hint):
        value = value.value
    if isinstance(widget, QtWidgets.QCheckBox):
        widget.setChecked(bool(value))
    elif isinstance(widget, (QtWidgets.QSpinBox, QtWidgets.QDoubleSpinBox)):
        widget.setValue(value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0)
    elif isinstance(widget, QtWidgets.QComboBox):
        widget.setCurrentIndex(max(widget.findData(value), 0))
    elif isinstance(widget, PathEdit):
        widget.line.setText("" if value is None else str(value))
    elif hint is str:
        widget.setText("" if value is None else str(value))
    else:
        widget.setText("" if value is None or value is inspect.Parameter.empty else json.dumps(value))


def read_value(widget: QtWidgets.QWidget, hint: object) -> object:
    """The widget's value: an Enum field's member, not its value. Raises ValueError for JSON text that isn't
    JSON."""
    hint = unwrap_optional(hint)
    if isinstance(widget, QtWidgets.QCheckBox):
        return widget.isChecked()
    if isinstance(widget, (QtWidgets.QSpinBox, QtWidgets.QDoubleSpinBox)):
        return widget.value()
    if isinstance(widget, QtWidgets.QComboBox):
        return hint(widget.currentData()) if _is_enum(hint) else widget.currentData()
    if isinstance(widget, PathEdit):
        return ImagePath(widget.line.text().strip())
    if hint is str:
        return widget.text()
    try:
        return json.loads(widget.text())
    except json.JSONDecodeError as err:
        raise ValueError(f"not valid JSON: {err}") from None


class DataclassForm(QtWidgets.QWidget):
    """A form for a dataclass instance: one labelled editor per field, in field order. value() returns a copy with
    the edited fields."""

    changed = QtCore.Signal()

    def __init__(self, value: object, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        if not dataclasses.is_dataclass(value) or isinstance(value, type):
            raise TypeError(f"DataclassForm needs a dataclass instance, not {value!r}")
        self._value = value
        hints = typing.get_type_hints(type(value))
        layout = QtWidgets.QFormLayout(self)
        self.hints: dict[str, object] = {}
        self.widgets: dict[str, QtWidgets.QWidget] = {}
        for field in dataclasses.fields(value):
            hint = hints.get(field.name, field.type)
            widget = field_widget(hint, self.changed.emit)
            show_value(widget, hint, getattr(value, field.name))
            layout.addRow(field.name.replace("_", " ").capitalize() + ":", widget)
            self.hints[field.name] = hint
            self.widgets[field.name] = widget

    def value(self) -> object:
        """The edited copy. Raises ValueError naming the field whose JSON text isn't JSON."""
        changes = {}
        for name, widget in self.widgets.items():
            try:
                changes[name] = read_value(widget, self.hints[name])
            except ValueError as err:
                raise ValueError(f"{name}: {err}") from None
        return dataclasses.replace(self._value, **changes)


@dataclasses.dataclass
class ArgumentRow:
    """One parameter of a SignatureForm: its editor and a Set box. An unset row shows the default greyed, and it
    is not saved."""

    name: str
    hint: object
    widget: QtWidgets.QWidget
    set_check: QtWidgets.QCheckBox

    @property
    def is_set(self) -> bool:
        return self.set_check.isChecked()

    def value(self) -> object:
        """The editor's value as the registry's JSON keeps it: an Enum member's value. Raises ValueError for JSON
        text that isn't JSON."""
        try:
            value = read_value(self.widget, self.hint)
        except ValueError as err:
            raise ValueError(f"argument '{self.name}' is {err}") from None
        return value.value if isinstance(value, enum.Enum) else value


class SignatureForm(QtWidgets.QWidget):
    """The arguments of a function, as one row per parameter, filled from the saved kwargs. A required parameter is
    always set. A kwarg the function no longer has gets a red row with a Remove button. Build a new form when the
    function changes."""

    changed = QtCore.Signal()

    def __init__(self, function: Callable | None = None, kwargs: dict[str, object] | None = None,
                 parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        kwargs = kwargs or {}
        self._layout = QtWidgets.QGridLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self.rows: list[ArgumentRow] = []
        self._stale: dict[str, tuple[object, QtWidgets.QLabel, QtWidgets.QPushButton]] = {}

        parameters, hints = self._read_signature(function)
        for name, parameter in parameters.items():
            if parameter.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD,
                                  inspect.Parameter.POSITIONAL_ONLY):
                continue
            self._add_row(name, parameter, hints.get(name), kwargs)
        for name, value in kwargs.items():
            if name not in parameters:
                self._add_stale_row(name, value)

    @staticmethod
    def _read_signature(function: Callable | None) -> tuple[dict[str, inspect.Parameter], dict[str, object]]:
        if function is None:
            return {}, {}
        try:
            parameters = dict(inspect.signature(function).parameters)
        except (TypeError, ValueError):
            parameters = {}
        try:
            hints = typing.get_type_hints(function)
        except Exception:  # an annotation that can't be evaluated gives JSON text
            hints = {}
        return parameters, hints

    def _add_row(self, name: str, parameter: inspect.Parameter, hint: object, kwargs: dict[str, object]) -> None:
        has_default = parameter.default is not inspect.Parameter.empty
        widget = field_widget(hint, self.changed.emit)
        set_check = QtWidgets.QCheckBox("Set")
        set_check.setEnabled(has_default)
        show_value(widget, hint, parameter.default if has_default else None)
        row = ArgumentRow(name, hint, widget, set_check)
        if name in kwargs:
            show_value(widget, hint, kwargs[name])
        set_check.setChecked(not has_default or name in kwargs)
        widget.setEnabled(set_check.isChecked())
        set_check.toggled.connect(lambda checked, widget=widget: self._on_set_toggled(widget, checked))
        self.rows.append(row)
        index = len(self.rows) + len(self._stale) - 1
        default = f"  (default {parameter.default!r})" if has_default else ""
        self._layout.addWidget(QtWidgets.QLabel(f"{name}{default}"), index, 0)
        self._layout.addWidget(widget, index, 1)
        self._layout.addWidget(set_check, index, 2)

    def _on_set_toggled(self, widget: QtWidgets.QWidget, checked: bool) -> None:
        widget.setEnabled(checked)
        self.changed.emit()

    def _add_stale_row(self, name: str, value: object) -> None:
        label = QtWidgets.QLabel(f"{name} = {json.dumps(value)}  (not a parameter any more)")
        theme.set_flag(label, "error", True)
        remove = QtWidgets.QPushButton("Remove")
        remove.clicked.connect(lambda: self.remove_stale(name))
        self._stale[name] = (value, label, remove)
        index = len(self.rows) + len(self._stale) - 1
        self._layout.addWidget(label, index, 0, 1, 2)
        self._layout.addWidget(remove, index, 2)

    @property
    def stale(self) -> dict[str, object]:
        """The saved kwargs the function no longer has, which are kept until removed."""
        return {name: entry[0] for name, entry in self._stale.items()}

    def remove_stale(self, name: str) -> None:
        _, label, button = self._stale.pop(name)
        label.deleteLater()
        button.deleteLater()
        self.changed.emit()

    def kwargs(self) -> dict[str, object]:
        """Only what was chosen: the set rows, and the stale kwargs not yet removed. Raises ValueError for JSON text
        that isn't JSON."""
        result = {row.name: row.value() for row in self.rows if row.is_set}
        result.update(self.stale)
        return result


class CollapsibleSection(QtWidgets.QFrame):
    """A framed section with a title bar that folds it: a down chevron when open, a right chevron when folded. Put
    the section's widgets in content_layout. The whole title bar is the button. theme.py styles it by its object
    names."""

    toggled = QtCore.Signal(bool)   # True when the section is now open

    def __init__(self, title: str, expanded: bool = True, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("collapsibleSection")
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)   # theme.py draws the frame
        self.header = QtWidgets.QPushButton()
        self.header.setObjectName("sectionHeader")
        self.header.setText(title)
        self.header.setCheckable(True)
        self.header.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.header.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.header.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.body = QtWidgets.QWidget()
        self.body.setObjectName("collapsibleBody")
        self.content_layout = QtWidgets.QVBoxLayout(self.body)
        self.content_layout.setContentsMargins(8, 8, 8, 8)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        layout.addWidget(self.header)
        layout.addWidget(self.body)

        self.header.toggled.connect(self._on_toggled)
        self.header.setChecked(expanded)
        self._on_toggled(expanded)

    @property
    def is_expanded(self) -> bool:
        return self.header.isChecked()

    def set_expanded(self, expanded: bool) -> None:
        self.header.setChecked(expanded)

    def remember(self, settings: QtCore.QSettings | None, key: str) -> None:
        """Opens or folds the section as `settings` last had it under `key`, and keeps it there from now on. A section with no
        settings (a test window) is left as it is."""
        if settings is None:
            return
        stored = settings.value(key)
        if stored is not None:
            self.set_expanded(str(stored).lower() == "true")   # an ini file gives back the text "true", not a bool
        self.toggled.connect(lambda expanded: settings.setValue(key, expanded))

    def _on_toggled(self, expanded: bool) -> None:
        self.header.setIcon(theme.icon("chevron_down" if expanded else "chevron_right"))
        self.body.setVisible(expanded)
        # A folded section is as tall as its title bar and no taller, however much spare height its layout has.
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred,
                           QtWidgets.QSizePolicy.Policy.Preferred if expanded else QtWidgets.QSizePolicy.Policy.Fixed)
        self.toggled.emit(expanded)


class ListPopup(QtWidgets.QFrame):
    """A small popup that lists items and has a row of buttons that act on the picked one. It opens under a widget (show_below),
    stays on the screen, and closes on Escape, on a click outside, and when a button or a double click has acted.

        popup = ListPopup(parent)
        load = popup.add_button("Load", lambda item: ..., "tip", enabled=lambda item: item is not None)
        popup.set_items([("finger  (shipped)", finger, "tool tip")])
        popup.item_activated.connect(...)        # a double click or Enter on an item
        popup.show_below(button)

    A button's callback takes the picked item's data (None when nothing is picked) and runs after the popup has closed, so a
    prompt it opens is not under the popup. enabled(item) says whether the button works for the pick, and is asked again
    on each pick, each set_items and each show_below. Qt only, no knowledge of what the items are."""

    item_activated = QtCore.Signal(object)   # the data of the item that was double clicked or entered

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent, QtCore.Qt.WindowType.Popup)
        self.setObjectName("listPopup")   # theme.py styles it by this name
        self._enabled: list[tuple[QtWidgets.QPushButton, Callable[[object], bool]]] = []
        self.list = QtWidgets.QListWidget()
        self.list.setMinimumWidth(LIST_POPUP_MIN_WIDTH)
        self.list.setMinimumHeight(LIST_POPUP_MIN_HEIGHT)
        self.list.itemSelectionChanged.connect(self.update_buttons)
        self.list.itemDoubleClicked.connect(lambda item: self._activate(item.data(QtCore.Qt.ItemDataRole.UserRole)))
        self.list.itemActivated.connect(lambda item: self._activate(item.data(QtCore.Qt.ItemDataRole.UserRole)))   # Enter
        self.button_row = QtWidgets.QHBoxLayout()
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(self.list)
        layout.addLayout(self.button_row)
        theme.apply(self)

    def add_button(self, text: str, callback: Callable[[object], object], tip: str = "",
                   enabled: Callable[[object], bool] | None = None) -> QtWidgets.QPushButton:
        button = QtWidgets.QPushButton(text, self)
        button.setToolTip(tip)
        button.clicked.connect(lambda checked=False: self._run(callback))
        self.button_row.addWidget(button)
        self._enabled.append((button, enabled or (lambda item: True)))
        return button

    def set_items(self, items: list[tuple[str, object, str]]) -> None:
        """Lists (text, data, tool tip) rows. The picked row stays picked when its data is still listed."""
        picked = self.picked()
        self.list.blockSignals(True)
        self.list.clear()
        for text, data, tip in items:
            item = QtWidgets.QListWidgetItem(text, self.list)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, data)
            item.setToolTip(tip)
            if picked is not None and data == picked:
                item.setSelected(True)
        self.list.blockSignals(False)
        self.update_buttons()

    def picked(self) -> object | None:
        items = self.list.selectedItems()
        return items[0].data(QtCore.Qt.ItemDataRole.UserRole) if items else None

    def update_buttons(self) -> None:
        item = self.picked()
        for button, enabled in self._enabled:
            button.setEnabled(bool(enabled(item)))

    def show_below(self, widget: QtWidgets.QWidget) -> None:
        """Opens under `widget`, moved left or above it as far as it takes to stay on the widget's screen."""
        self.update_buttons()
        self.adjustSize()
        self._place_below(widget)
        self.show()
        self.adjustSize()   # the styled size is known only once it shows
        self._place_below(widget)
        self.list.setFocus()

    def _place_below(self, widget: QtWidgets.QWidget) -> None:
        area = widget.screen().availableGeometry()
        below = widget.mapToGlobal(QtCore.QPoint(0, widget.height()))
        x = max(area.left(), min(below.x(), area.right() - self.width() + 1))
        y = below.y()
        if y + self.height() > area.bottom() + 1:
            y = max(area.top(), widget.mapToGlobal(QtCore.QPoint(0, 0)).y() - self.height())
        self.move(x, y)

    def _run(self, callback: Callable[[object], object]) -> None:
        item = self.picked()
        self.close()
        callback(item)

    def _activate(self, data: object) -> None:
        self.close()
        self.item_activated.emit(data)


class TagsEdit(QtWidgets.QLineEdit):
    """A line of comma-separated tags. While the animator types a tag, a pop-up offers the tags in use that start with
    it (set_tags_in_use), and picking one replaces the word under the cursor, so a library keeps one spelling of a tag.

        edit.set_tags_in_use(["hands", "fist"])
        edit.tags()          # ["hands", "fist"] for the text "hands, fist,"
    """

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._model = QtCore.QStringListModel(self)
        self._completer = QtWidgets.QCompleter(self._model, self)
        self._completer.setWidget(self)
        self._completer.setCaseSensitivity(QtCore.Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setCompletionMode(QtWidgets.QCompleter.CompletionMode.PopupCompletion)
        self._completer.activated[str].connect(self.complete_word)
        self.textEdited.connect(self._offer)

    def set_tags_in_use(self, tags: list[str]) -> None:
        self._model.setStringList(list(tags))

    def tags(self) -> list[str]:
        """The tags in the text, trimmed, with no empty ones and no repeats, in order."""
        return list(dict.fromkeys(tag.strip() for tag in self.text().split(",") if tag.strip()))

    def set_tags(self, tags: list[str]) -> None:
        self.setText(", ".join(tags))

    def word_before_cursor(self) -> str:
        """The part of the tag being typed that is left of the cursor."""
        head = self.text()[:self.cursorPosition()]
        return head[head.rfind(",") + 1:].lstrip()

    def complete_word(self, completion: str) -> None:
        """Replaces the tag under the cursor with completion."""
        text, cursor = self.text(), self.cursorPosition()
        start = text[:cursor].rfind(",") + 1
        head = text[:start] + (" " if start else "") + completion
        self.setText(head + text[cursor:])
        self.setCursorPosition(len(head))

    def _offer(self) -> None:
        word = self.word_before_cursor()
        if not word:
            self._completer.popup().hide()
            return
        self._completer.setCompletionPrefix(word)
        self._completer.complete()


class ListModel(QtCore.QAbstractTableModel):
    """A Qt item model over a Python list: the rows are the items, and each role is a function of an item. It holds no
    logic of the list's owner, so a view-model sets the items and a view shows them, as a QListView (one column), or a
    QTableView (columns). The search box is a QSortFilterProxyModel over it, or the view-model's own filtering.

        model = ListModel({QtCore.Qt.ItemDataRole.DisplayRole: lambda entry: entry.name}, entries)
        model.set_items(new_entries)          # a reset: a view keeps its selection by finding the row again

    columns is a list of (header, display function). With none, there is one column whose text comes from roles.
    A role other than the display one (decoration, tool tip, UserRole) applies to every column.
    """

    def __init__(
        self,
        roles: dict[int, Callable[[object], object]],
        items: list | tuple = (),
        columns: list[tuple[str, Callable[[object], object]]] | None = None,
        parent: QtCore.QObject | None = None,
    ):
        super().__init__(parent)
        self._roles = dict(roles)
        self._columns = list(columns or [])
        self._items = list(items)

    @property
    def items(self) -> list:
        return list(self._items)

    def set_items(self, items: list | tuple) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def item(self, row: int) -> object:
        return self._items[row]

    def row_of(self, matches: Callable[[object], bool]) -> int:
        """The row of the first item for which matches is true, or -1. How a view finds its selection after a reset."""
        return next((row for row, item in enumerate(self._items) if matches(item)), -1)

    def rowCount(self, parent: QtCore.QModelIndex = QtCore.QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent: QtCore.QModelIndex = QtCore.QModelIndex()) -> int:
        return 0 if parent.isValid() else max(1, len(self._columns))

    def data(self, index: QtCore.QModelIndex, role: int = QtCore.Qt.ItemDataRole.DisplayRole) -> object:
        if not index.isValid() or not 0 <= index.row() < len(self._items):
            return None
        item = self._items[index.row()]
        if role == QtCore.Qt.ItemDataRole.DisplayRole and self._columns:
            return self._columns[index.column()][1](item)
        function = self._roles.get(role)
        return function(item) if function else None

    def headerData(self, section: int, orientation: QtCore.Qt.Orientation,
                   role: int = QtCore.Qt.ItemDataRole.DisplayRole) -> object:
        is_header_text = orientation == QtCore.Qt.Orientation.Horizontal and role == QtCore.Qt.ItemDataRole.DisplayRole
        if is_header_text and 0 <= section < len(self._columns):
            return self._columns[section][0]
        return None
