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
    import maya.cmds as cmds
    if not hasattr(cmds, "about"):
        maya.standalone.initialize(name="python")


class SceneBoundingBox(unittest.TestCase):

    def setUp(self):
        import maya.cmds as cmds
        self.cmds = cmds
        cmds.file(new=True, force=True)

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


if __name__ == "__main__":
    unittest.main()
