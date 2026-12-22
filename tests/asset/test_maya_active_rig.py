"""bmaya.maya.activerig in mayapy: the rig the RigModules menu tools act on (RigModules D30).

Needs RIGMODULES_PLUGIN, the path of a RigModules.mll (copy it first if a Maya session has the build
loaded), and the rigmodules package on the path (RigModules.mod puts it there). Skipped without them.
Run with tests/asset/run.bat.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from support import mayaenv, projects, rigs  # noqa: E402  (also adds py/scripts)

TEMPLATE = rigs.spine_template("ActiveRigTest")


def setUpModule():
    mayaenv.load_plugin()
    mayaenv.require_rigmodules()


class ActiveRig(unittest.TestCase):

    def setUp(self):
        from maya import cmds
        import bmaya.maya.activerig

        self.cmds = cmds
        self.activerig = bmaya.maya.activerig
        temp = projects.temp_dir(self, "bmaya_active_rig_")
        self.template = rigs.write_json(os.path.join(temp, "template.json").replace("\\", "/"), TEMPLATE)
        cmds.file(new=True, force=True)

    def tearDown(self):
        tracker = self.activerig.ActiveRigTracker.current()
        if tracker is not None:
            tracker.stop()

    def build(self, asset_id):
        """Builds the template on a new two-joint skeleton. Returns the rig root and the joints."""
        cmds = self.cmds
        name = asset_id.split("\\")[-1]
        joints = rigs.spine_skeleton(cmds)
        cmds.createRigFromTemplate(*joints, template=self.template, asset=asset_id, namespace=name)
        import rigmodules.query
        rig_root = rigmodules.query.get_rigs(name)[0].rig_root
        return rig_root, [f"{name}:{joint}" for joint in joints]

    def test_selected_control_joint_or_root_finds_the_rig(self):
        rig_root, joints = self.build("shooter\\hero")
        for node in ("hero:spine1_00_M_CTRL", joints[1], rig_root):
            with self.subTest(node=node):
                self.cmds.select(node, replace=True)
                self.assertEqual(self.activerig.rig_from_selection().rig_root, rig_root)

    def test_last_selected_rig_node_wins(self):
        hero, _ = self.build("shooter\\hero")
        villain, _ = self.build("shooter\\villain")
        self.cmds.select(["hero:spine1_00_M_CTRL", "villain:spine1_00_M_CTRL"], replace=True)
        self.assertEqual(self.activerig.rig_from_selection().rig_root, villain)
        cube = self.cmds.polyCube()[0]
        self.cmds.select(["hero:spine1_00_M_CTRL", cube], replace=True)
        self.assertEqual(self.activerig.rig_from_selection().rig_root, hero)

    def test_components_and_other_nodes_find_no_rig(self):
        cube = self.cmds.polyCube()[0]
        self.cmds.select(cube + ".vtx[0]", replace=True)
        self.assertIsNone(self.activerig.rig_from_selection())

    def test_without_a_tracker_falls_back_to_the_first_rig(self):
        hero, _ = self.build("shooter\\hero")
        self.build("shooter\\villain")
        self.cmds.select(clear=True)
        self.assertEqual(self.activerig.get_active_rig().rig_root, hero)

    def test_no_rig_in_the_scene_is_an_error(self):
        with self.assertRaisesRegex(RuntimeError, "no RigModules rig"):
            self.activerig.get_active_rig()

    def test_tracker_keeps_the_last_selected_rig(self):
        """Drives the real SelectionChanged callback, which mayapy fires on cmds.select."""
        hero, _ = self.build("shooter\\hero")
        villain, _ = self.build("shooter\\villain")
        tracker = self.activerig.ActiveRigTracker()
        self.cmds.select("villain:spine1_00_M_CTRL", replace=True)
        self.cmds.select(self.cmds.polyCube()[0], replace=True)
        self.assertEqual(tracker.rig_root, villain)
        self.cmds.select("hero:spine2_00_M_CTRL", replace=True)
        self.assertEqual(tracker.rig_root, hero)

    def test_tracker_resets_on_a_new_scene(self):
        self.build("shooter\\hero")
        tracker = self.activerig.ActiveRigTracker()
        self.cmds.file(new=True, force=True)
        self.assertIsNone(tracker.rig_root)

    def test_deleted_active_rig_falls_back(self):
        hero, _ = self.build("shooter\\hero")
        villain, _ = self.build("shooter\\villain")
        tracker = self.activerig.ActiveRigTracker()
        tracker.set_rig_root(villain)
        self.cmds.delete(villain)
        self.cmds.select(clear=True)
        self.assertEqual(self.activerig.get_active_rig().rig_root, hero)
        self.assertEqual(tracker.rig_root, hero)

    def test_tracker_registers_and_stops_its_callbacks(self):
        import bmaya.maya.eventsregistry
        registry = bmaya.maya.eventsregistry.EventsRegistry()
        tracker = self.activerig.ActiveRigTracker()
        self.assertIs(self.activerig.ActiveRigTracker(), tracker)
        keys = {self.activerig.SELECTION_CALLBACK, self.activerig.SCENE_NEW_CALLBACK, self.activerig.SCENE_OPEN_CALLBACK}
        self.assertTrue(keys <= set(registry.active_callbacks))
        tracker.stop()
        self.assertFalse(keys & set(registry.active_callbacks))
        self.assertIsNone(self.activerig.ActiveRigTracker.current())


if __name__ == "__main__":
    unittest.main()
