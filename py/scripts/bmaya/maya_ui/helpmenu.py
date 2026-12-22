"""The menu helpers every editor shares: a Help menu that opens the markdown docs, and `add_menu` / `add_action`, which
build menus and actions explicitly.

Why explicit: `QMenuBar.addMenu(text)` and `QMenu.addAction(text)` make an object whose owner is the call, and in a GUI
Maya it is found deleted. A QMenu and a QAction made here, with a parent, and then added, are not.

A Help link is a label and the path of a `.md` file. Clicking one opens the file in the default app
(QDesktopServices.openUrl on the file path). A link whose file is missing shows, off, with the path in its tip: an
install without the RigModules docs folder still has the menu. `mayadev_doc` and `rigmodules_doc` find the two doc folders."""

from __future__ import annotations

import dataclasses
import importlib.util
import pathlib
from collections.abc import Callable, Sequence

from PySide6 import QtCore, QtGui, QtWidgets

import bmaya.core.usage

MAYADEV_ROOT = pathlib.Path(__file__).resolve().parents[4]   # py/scripts/bmaya/maya_ui/helpmenu.py -> the repo


@dataclasses.dataclass(frozen=True)
class HelpLink:
    label: str
    path: str


def mayadev_doc(name: str) -> str:
    """The path of a page of mayadev's docs folder (`pose-solvers.md`), or '' when it is not there."""
    path = MAYADEV_ROOT / "docs" / name
    return str(path) if path.is_file() else ""


def rigmodules_doc(name: str) -> str:
    """The path of a page of RigModules' docs folder, which sits beside its `python` folder (found without importing the
    package), or '' when this install has no such folder."""
    try:
        spec = importlib.util.find_spec("rigmodules")
    except (ImportError, ValueError):
        return ""
    if spec is None or not spec.origin:
        return ""
    path = pathlib.Path(spec.origin).resolve().parents[2] / "docs" / name
    return str(path) if path.is_file() else ""


def open_path(path: str) -> bool:
    """Opens a file in its default app."""
    return QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))


opener: Callable[[str], bool] = open_path   # a test replaces it


def add_menu(menu_bar: QtWidgets.QMenuBar, title: str) -> QtWidgets.QMenu:
    menu = QtWidgets.QMenu(title, menu_bar)
    menu_bar.addMenu(menu)
    return menu


def add_submenu(menu: QtWidgets.QMenu, title: str) -> QtWidgets.QMenu:
    """A menu inside a menu, made with the parent menu as its parent and then added (never `addMenu(text)`)."""
    submenu = QtWidgets.QMenu(title, menu)
    menu.addMenu(submenu)
    return submenu


def add_action(menu: QtWidgets.QMenu, text: str, callback: Callable[[], object] | None = None, tip: str = "",
               checkable: bool = False, usage_id: str = "") -> QtGui.QAction:
    """A QAction made with the menu as its parent and added to it. callback takes no argument. usage_id is its usage id
    (bmaya.core.usage, "<editor>.<action>"): a menu item or shortcut that has one is counted and timed, one without
    is not."""
    action = QtGui.QAction(text, menu)
    action.setCheckable(checkable)
    if tip:
        action.setToolTip(tip)
        action.setStatusTip(tip)
    if callback is not None:
        action.triggered.connect(lambda checked=False: bmaya.core.usage.call(usage_id, callback, bmaya.core.usage.KIND_MENU))
    menu.addAction(action)
    return action


def add_help_menu(menu_bar: QtWidgets.QMenuBar, links: Sequence[HelpLink], title: str = "Help") -> QtWidgets.QMenu:
    """A Help menu with one action per link. Returns the menu; its actions are `menu.actions()`."""
    menu = add_menu(menu_bar, title)
    for link in links:
        found = bool(link.path)
        action = add_action(menu, link.label, (lambda path=link.path: opener(path)) if found else None,
                            tip=link.path if found else f"{link.label}: this install has no copy of the page.")
        action.setEnabled(found)
    return menu
