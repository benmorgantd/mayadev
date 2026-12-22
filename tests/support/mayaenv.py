"""Starting Maya for the tests that run in mayapy. Each function skips the test (module or class) when what it needs is
missing, so call them from setUpModule or setUpClass.

A test of a Qt window calls qapp() before standalone(): standalone Maya otherwise starts a QCoreApplication, which can't
host widgets, and creating one then aborts the process.
"""

import os
import unittest

_APP = None


def qapp():
    """The process's QApplication, made if there is none."""
    global _APP
    try:
        from PySide6 import QtWidgets
    except ImportError:
        raise unittest.SkipTest("needs PySide6 (mayapy)")
    _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    return _APP


def standalone() -> None:
    """Starts Maya standalone, once per process: a second initialize has crashed Maya 2026."""
    try:
        import maya.cmds as cmds
        import maya.standalone
    except ImportError:
        raise unittest.SkipTest("needs mayapy")
    if not hasattr(cmds, "about"):
        maya.standalone.initialize(name="python")


def load_plugin() -> None:
    """Starts Maya and loads RIGMODULES_PLUGIN, the path of a RigModules.mll."""
    try:
        import maya.standalone  # noqa: F401
    except ImportError:
        raise unittest.SkipTest("needs mayapy")
    plugin = os.environ.get("RIGMODULES_PLUGIN", "")
    if not os.path.isfile(plugin):
        raise unittest.SkipTest("set RIGMODULES_PLUGIN to a RigModules.mll")
    standalone()
    from maya import cmds
    if not cmds.pluginInfo(plugin, query=True, loaded=True):
        cmds.loadPlugin(plugin)


def require_rigmodules() -> None:
    """RigModules' python folder has to be on the path."""
    try:
        import rigmodules.query  # noqa: F401
    except ImportError:
        raise unittest.SkipTest("put RigModules' python folder on the path (RigModules.mod)")
