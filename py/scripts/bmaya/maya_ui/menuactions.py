"""Menus and menu actions, built explicitly. Qt only, no Maya.

Why explicit: `QMenuBar.addMenu(text)` and `QMenu.addAction(text)` make an object whose owner is the call, and in a GUI
Maya it is found deleted while the window still holds it. A QMenu and a QAction made here, with a parent, and then added,
are not. Every menu entry in bmaya.maya_ui is made through this module."""

from __future__ import annotations

from collections.abc import Callable

from PySide6 import QtGui, QtWidgets

import bmaya.core.usage


def add_menu(menu_bar: QtWidgets.QMenuBar, title: str) -> QtWidgets.QMenu:
    """A menu of a menu bar, made with the bar as its parent and then added."""
    menu = QtWidgets.QMenu(title, menu_bar)
    menu_bar.addMenu(menu)
    return menu


def add_submenu(menu: QtWidgets.QMenu, title: str) -> QtWidgets.QMenu:
    """A menu inside a menu, made with the parent menu as its parent and then added."""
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
