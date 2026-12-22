"""The Help menu every editor shares, which opens the markdown docs. Its menu and actions are built by menuactions.

A Help link is a label and the path of a `.md` file. Clicking one opens the file in the default app
(QDesktopServices.openUrl on the file path). A link whose file is missing shows, off, with the path in its tip: an
install without the RigModules docs folder still has the menu. `mayadev_doc` and `rigmodules_doc` find the two doc folders."""

from __future__ import annotations

import dataclasses
import importlib.util
import pathlib
from collections.abc import Callable, Sequence

from PySide6 import QtCore, QtGui, QtWidgets

from bmaya.maya_ui import menuactions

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


def add_help_menu(menu_bar: QtWidgets.QMenuBar, links: Sequence[HelpLink], title: str = "Help") -> QtWidgets.QMenu:
    """A Help menu with one action per link. Returns the menu; its actions are `menu.actions()`."""
    menu = menuactions.add_menu(menu_bar, title)
    for link in links:
        found = bool(link.path)
        action = menuactions.add_action(menu, link.label, (lambda path=link.path: opener(path)) if found else None,
                            tip=link.path if found else f"{link.label}: this install has no copy of the page.")
        action.setEnabled(found)
    return menu
