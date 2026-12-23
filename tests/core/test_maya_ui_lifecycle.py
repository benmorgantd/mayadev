"""Window lifetime rules of bmaya.maya_ui, offscreen in mayapy: what outlives a window or runs after it is gone.

A GUI Maya is still needed for the real exit and docking (marked below); these check the wiring that causes those crashes.

Run with tests/core/run.bat (the Maya half), or: mayapy -m unittest discover -s tests/core -p "test_maya_*.py"
"""

import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from support import mayaenv  # noqa: E402  (also adds py/scripts)


def setUpModule():
    mayaenv.qapp()
    mayaenv.standalone()
    mayaenv.require_rigmodules()


class DockedWindowsExitTest(unittest.TestCase):
    """A window docked in Maya must call host.delete_at_maya_exit, or Maya crashes at exit (.claude/rules/ui.md). The
    callback itself is a no-op in mayapy, so this checks each window registers; the exit is checked in a GUI Maya."""

    def check(self, make):
        import bmaya.maya_ui.host
        with mock.patch.object(bmaya.maya_ui.host, "delete_at_maya_exit") as registered:
            window = make()
            self.addCleanup(window.deleteLater)
        self.assertEqual(registered.call_count, 1)
        self.assertIs(registered.call_args.args[0], window)

    def test_skin_brush_panel(self):
        import test_maya_skinbrush_view as view
        import bmaya.maya.skinbrush
        import bmaya.maya_ui.skinbrushpanel
        session = bmaya.maya.skinbrush.SkinBrushSession(view.FakeCommands())
        self.check(lambda: bmaya.maya_ui.skinbrushpanel.SkinBrushPanel(session))

    def test_rig_panel(self):
        import test_maya_rigpanel_view as view
        import bmaya.maya_ui.rigpanel
        session = view.FakeSession([])
        self.check(lambda: bmaya.maya_ui.rigpanel.RigPanel(session))

    def test_library_browser(self):
        import test_maya_library_view as view
        import bmaya.maya_ui.librarybrowser
        session = view.FakeSession()
        self.check(lambda: bmaya.maya_ui.librarybrowser.LibraryBrowser(session))


class UndoChunkTest(unittest.TestCase):
    """A UI action must not leave an undo chunk open: every later edit would fold into it."""

    def test_hiding_the_shapes_tab_mid_drag_closes_the_chunk(self):
        import bmaya.core.observable
        import bmaya.maya.shapemodel
        model = bmaya.maya.shapemodel.ShapeModel(bmaya.core.observable.Event())
        with mock.patch.object(bmaya.maya.shapemodel, "cmds") as cmds:
            model.begin_scrub()
            model.set_active(False)
            model.set_active(False)   # nothing open the second time
        self.assertFalse(model._scrubbing)
        cmds.undoInfo.assert_has_calls([mock.call(openChunk=True, chunkName="Scrub Control Shapes"), mock.call(closeChunk=True)])
        self.assertEqual(cmds.undoInfo.call_count, 2)

    def test_hiding_the_guides_tab_mid_drag_closes_the_chunk(self):
        import bmaya.core.observable
        import bmaya.maya.guidesmodel
        model = bmaya.maya.guidesmodel.GuidesModel(mock.Mock(), bmaya.core.observable.Event())
        with mock.patch.object(bmaya.maya.guidesmodel, "cmds") as cmds:
            model.begin_scrub()
            model.set_active(False)
        self.assertFalse(model._scrubbing)
        self.assertIn(mock.call(closeChunk=True), cmds.undoInfo.call_args_list)

    def test_a_failed_mirror_of_names_that_is_not_a_runtime_error_closes_the_chunk_and_undoes(self):
        import types
        import bmaya.core.observable
        import bmaya.maya.namingmodel
        module = bmaya.maya.namingmodel
        model = module.NamingModel(bmaya.core.observable.Event())
        model.nodes = ["|a_00_L_JNT", "|b_00_L_JNT"]   # the first is renamed, so there is something to undo
        name = types.SimpleNamespace(base="a", side="Left", index=0)
        with mock.patch.object(module, "cmds") as cmds, mock.patch.object(model, "refresh"), \
                mock.patch.object(model, "_parse", return_value=name), \
                mock.patch.object(module.rigmodules.naming, "rename_nodes", side_effect=[["a_00_R_JNT"], ValueError("boom")]):
            with self.assertRaises(ValueError):
                model.mirror()
        self.assertIn(mock.call(closeChunk=True), cmds.undoInfo.call_args_list)
        cmds.undo.assert_called_once()


class DeferredCallTest(unittest.TestCase):
    """A zero-delay call that names a widget must not run on it after it is deleted ("Internal C++ object already deleted")."""

    def process(self):
        from PySide6 import QtCore, QtWidgets
        QtWidgets.QApplication.sendPostedEvents(None, 0)
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents)

    def run_and_collect(self, action):
        errors = []
        with mock.patch.object(sys, "excepthook", lambda *args: errors.append(args[1])):
            action()
            self.process()
        return errors

    def test_select_number_later_after_the_box_is_deleted(self):
        from PySide6 import QtWidgets
        import bmaya.maya_ui.templatefields
        import shiboken6
        spin = QtWidgets.QDoubleSpinBox()

        def action():
            bmaya.maya_ui.templatefields._select_number_later(spin)
            shiboken6.delete(spin)

        self.assertEqual(self.run_and_collect(action), [])


if __name__ == "__main__":
    unittest.main()
