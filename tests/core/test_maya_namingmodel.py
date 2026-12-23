"""bmaya.maya.namingmodel in mayapy against the real undo queue, with RigModules' renaming faked. No plugin.

Run with tests/core/run.bat (the Maya half), or: mayapy -m unittest discover -s tests/core -p "test_maya_*.py"
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

try:
    import maya.standalone
except ImportError:
    maya = None


def setUpModule():
    if maya is None:
        raise unittest.SkipTest("needs mayapy")
    from PySide6 import QtWidgets
    global _APP
    _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])   # before standalone, or a later window test aborts
    import maya.cmds as cmds
    if not hasattr(cmds, "about"):
        maya.standalone.initialize(name="python")
    try:
        import rigmodules.naming  # noqa: F401
    except ImportError:
        raise unittest.SkipTest("put RigModules' python folder on the path (RigModules.mod)")


def clear_scene(cmds):
    """Empties the scene without cmds.file(new=True), which crashes mayapy once test_maya_tool_editors has run in the same process."""
    cameras = {"persp", "top", "front", "side"}
    cmds.delete([node for node in cmds.ls(assemblies=True) if node not in cameras])


class MirrorUndoTests(unittest.TestCase):

    def setUp(self):
        import maya.cmds as cmds
        import bmaya.core.observable
        import bmaya.maya.namingmodel
        import rigmodules.naming
        self.cmds = cmds
        self.naming = rigmodules.naming
        clear_scene(cmds)
        cmds.undoInfo(state=True, infinity=True)
        self.selection_changed = bmaya.core.observable.Event()
        self.model = bmaya.maya.namingmodel.NamingModel(self.selection_changed)

    def test_a_mirror_that_fails_on_the_first_node_undoes_nothing(self):
        """Nothing was renamed, so the chunk is empty and an undo would take back the user's own last edit."""
        cmds = self.cmds
        node = cmds.createNode("transform", name="arm_00_L_JNT")
        cmds.select(node)
        parsed = self.naming.RigName("arm", 0, "Left", "Joint")
        with mock.patch.object(self.naming, "parse", return_value=parsed), \
                mock.patch.object(self.naming, "rename_nodes", side_effect=RuntimeError("arm_00_R_JNT is taken")), \
                mock.patch.object(cmds, "undo", wraps=cmds.undo) as undo:
            with self.assertRaises(RuntimeError):
                self.model.mirror()
        undo.assert_not_called()

    def test_a_mirror_that_fails_midway_takes_back_the_renamed_nodes_only(self):
        cmds = self.cmds
        first = cmds.createNode("transform", name="arm_00_L_JNT")
        second = cmds.createNode("transform", name="leg_00_L_JNT")
        cmds.setAttr(first + ".translateX", 5)
        cmds.selectPref(trackSelectionOrder=True)
        cmds.select(first, second)
        parsed = {"arm_00_L_JNT": self.naming.RigName("arm", 0, "Left", "Joint"),
                  "leg_00_L_JNT": self.naming.RigName("leg", 0, "Left", "Joint")}

        def rename(nodes, base, side, start_index):
            if base == "leg":
                raise RuntimeError("taken")
            return [cmds.rename(nodes[0], "arm_00_R_JNT")]

        with mock.patch.object(self.naming, "parse", side_effect=lambda name: parsed[name]), \
                mock.patch.object(self.naming, "rename_nodes", side_effect=rename):
            with self.assertRaises(RuntimeError):
                self.model.mirror()
        self.assertTrue(cmds.objExists("arm_00_L_JNT"))
        self.assertEqual(cmds.getAttr("arm_00_L_JNT.translateX"), 5)

    def test_a_mirror_that_fails_with_another_error_closes_its_undo_chunk(self):
        cmds = self.cmds
        node = cmds.createNode("transform", name="arm_00_L_JNT")
        cmds.select(node)
        parsed = self.naming.RigName("arm", 0, "Left", "Joint")
        with mock.patch.object(self.naming, "parse", return_value=parsed), \
                mock.patch.object(self.naming, "rename_nodes", side_effect=TypeError("bad")), \
                mock.patch.object(cmds, "undoInfo", wraps=cmds.undoInfo) as undo_info:
            with self.assertRaises(TypeError):
                self.model.mirror()
        opened = sum(1 for call in undo_info.call_args_list if call.kwargs.get("openChunk"))
        closed = sum(1 for call in undo_info.call_args_list if call.kwargs.get("closeChunk"))
        self.assertEqual((opened, closed), (1, 1))


if __name__ == "__main__":
    unittest.main()
