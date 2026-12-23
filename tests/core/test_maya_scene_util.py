"""bmaya.maya.util (bounding boxes, DG metadata, math) in mayapy. No plugin.

Run with tests/core/run.bat (the Maya half), or: mayapy -m unittest discover -s tests/core -p "test_maya_*.py"
"""

import os
import sys
import unittest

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


def clear_scene(cmds):
    """Empties the scene without cmds.file(new=True), which crashes mayapy once test_maya_tool_editors has run in the same process."""
    cameras = {"persp", "top", "front", "side"}
    cmds.delete([node for node in cmds.ls(assemblies=True) if node not in cameras])
    cmds.delete(cmds.ls("axis_*_SHD", "axis_*_SG"))


class SceneBoundingBox(unittest.TestCase):

    def setUp(self):
        import maya.cmds as cmds
        self.cmds = cmds
        clear_scene(cmds)

    def test_the_box_wraps_every_mesh_in_world_space(self):
        import bmaya.maya.util.boundingBoxUtils as boxes
        cube = self.cmds.polyCube(width=2, height=2, depth=2)[0]
        self.cmds.move(10, 0, 0, cube)
        other = self.cmds.polyCube(width=2, height=2, depth=2)[0]
        self.cmds.move(-4, 5, 0, other)
        box = boxes.get_scene_bounding_box()
        self.assertEqual([round(v, 4) for v in (box.min.x, box.min.y, box.min.z)], [-5, -1, -1])
        self.assertEqual([round(v, 4) for v in (box.max.x, box.max.y, box.max.z)], [11, 6, 1])
        self.assertEqual([round(v, 4) for v in boxes.get_bounding_box_center(box)], [3, 2.5, 0])


class MathUtils(unittest.TestCase):

    def setUp(self):
        import maya.cmds as cmds
        import bmaya.maya.util.mathUtils as math_utils
        self.cmds = cmds
        self.math = math_utils
        clear_scene(cmds)

    def chain(self, *positions):
        self.cmds.select(clear=True)
        return [self.cmds.joint(position=position, name=f"j{index}") for index, position in enumerate(positions)]

    def test_the_pole_vector_sits_in_front_of_a_bent_limb(self):
        joints = self.chain((0, 0, 0), (0, 0, 1), (0, 2, 0))
        x, y, z = self.math.find_pole_vector(joints)
        self.assertAlmostEqual(x, 0)
        self.assertAlmostEqual(y, 0)
        self.assertAlmostEqual(z, 1)

    def test_a_straight_limb_has_no_pole_vector_and_says_so(self):
        joints = self.chain((0, 0, 0), (0, 1, 0), (0, 2, 0))
        with self.assertRaisesRegex(ValueError, "straight"):
            self.math.find_pole_vector(joints)

    def test_a_limb_that_starts_and_ends_at_one_point_says_so(self):
        joints = self.chain((0, 0, 0), (0, 1, 0), (0, 0, 0))
        with self.assertRaises(ValueError):
            self.math.find_pole_vector(joints)

    def test_quat_twist_names_keep_the_letters_of_the_joint_name(self):
        """rstrip("_jj") stripped every trailing j and underscore, not the suffix."""
        self.cmds.select(clear=True)
        joint = self.cmds.joint(name="forearmTwistJ")
        extractor = self.math.setup_quat_twist(joint)
        self.assertTrue(extractor.startswith("forearmTwistJ_quatToEuler"), extractor)

    def test_the_axis_visualizer_survives_a_deleted_shading_group(self):
        cmds = self.cmds
        self.math.create_axis_visualizer()
        cmds.delete("axis_green_SG")
        cmds.delete("axis_red_SG")
        mesh = self.math.create_axis_visualizer("again")
        self.assertTrue(cmds.objExists(mesh))
        for colour in ("red", "green"):
            self.assertEqual(cmds.listConnections(f"axis_{colour}_SG.surfaceShader"), [f"axis_{colour}_SHD"])


class Metadata(unittest.TestCase):

    def setUp(self):
        import maya.cmds as cmds
        import bmaya.maya.util.dgUtils as dg_utils
        self.cmds = cmds
        self.dg = dg_utils
        clear_scene(cmds)

    def test_metadata_that_is_not_an_object_reads_as_empty_and_can_be_set(self):
        node = self.cmds.createNode("transform")
        self.dg.set_metadata_value(node, "a", 1)
        self.cmds.setAttr(f"{node}.{self.dg.METADATA_ATTR_NAME}", lock=False)
        self.cmds.setAttr(f"{node}.{self.dg.METADATA_ATTR_NAME}", "[1, 2]", type="string")
        self.assertEqual(self.dg.get_metadata(node), {})
        self.assertFalse(self.dg.has_metadata_key(node, "a"))
        self.dg.set_metadata_value(node, "b", 2)
        self.assertEqual(self.dg.get_metadata(node), {"b": 2})


class SelectionCenter(unittest.TestCase):

    def test_an_empty_selection_is_a_runtime_error_that_says_what_to_select(self):
        import maya.cmds as cmds
        import bmaya.maya.rigging.joint as joint
        clear_scene(cmds)
        with self.assertRaisesRegex(RuntimeError, "Select"):
            joint.create_joint_at_selection_center()


if __name__ == "__main__":
    unittest.main()
