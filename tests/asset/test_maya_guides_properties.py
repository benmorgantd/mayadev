"""GuidesModel's property edits against the real RigModules guide commands (D93, design/guide-pin-types.md): a chain switched to
a curve and back, previewed first, one undo step for a batch, a joint count over several chains, a rename, and a mirror follower
refused.

Needs RIGMODULES_PLUGIN, the path of a RigModules.mll that has setRigGuidePlacement (copy it first if a Maya session has the
build loaded), and RigModules' python folder on the path. Without the command the tests skip. Run with tests/asset/run.bat.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

try:
    import maya.standalone
except ImportError:
    maya = None

PLUGIN = os.environ.get("RIGMODULES_PLUGIN", "")


def setUpModule():
    if maya is None:
        raise unittest.SkipTest("needs mayapy")
    if not os.path.isfile(PLUGIN):
        raise unittest.SkipTest("set RIGMODULES_PLUGIN to a RigModules.mll")
    maya.standalone.initialize(name="python")
    from maya import cmds
    if not cmds.pluginInfo(PLUGIN, query=True, loaded=True):
        cmds.loadPlugin(PLUGIN)
    if not hasattr(cmds, "setRigGuidePlacement"):
        raise unittest.SkipTest("this RigModules.mll has no setRigGuidePlacement")
    try:
        import rigmodules.query  # noqa: F401
    except ImportError:
        raise unittest.SkipTest("put RigModules' python folder on the path (RigModules.mod)")


class GuideProperties(unittest.TestCase):

    def setUp(self):
        from maya import cmds
        import bmaya.core.asset.context
        import bmaya.core.observable
        import bmaya.maya.guidesmodel
        self.cmds = cmds
        cmds.file(new=True, force=True)
        context = bmaya.core.asset.context.AssetContext(os.path.join(os.path.dirname(__file__), "no_projects"))
        self.model = bmaya.maya.guidesmodel.GuidesModel(context, bmaya.core.observable.Event())

    def chain(self, name, count=8, **flags):
        pin = self.cmds.createRigGuide(kind="chain", name=name, side="Center", jointCount=count, **flags)
        for index in range(1, count):   # bend it, so a curve cannot fit it exactly
            if self.cmds.objExists(f"{pin}_pin{index}"):
                self.cmds.move(0, 0.4 * index * (index % 3), 0, f"{pin}_pin{index}", relative=True)
        return pin

    def select(self, *names):
        self.cmds.select(list(names), replace=True)
        self.model.refresh()

    def guide(self, name):
        return next(guide for guide in self.model.guides if guide["name"] == name)

    def test_the_outliner_hides_the_helpers_but_not_a_socket_with_a_guide_under_it(self):
        parent = self.chain("arm", count=4)
        child = self.cmds.createRigGuide(kind="chain", name="hand", side="Center", jointCount=3, parent=f"{parent}.2")
        before = self.cmds.undoInfo(query=True, undoName=True)
        self.model.refresh()
        hidden = lambda node: bool(self.cmds.getAttr(node + ".hiddenInOutliner"))
        self.assertTrue(hidden(f"{parent}_socket0"))
        self.assertFalse(hidden(f"{parent}_socket2"))
        self.assertTrue(hidden(f"{parent}_pin1"))
        self.assertTrue(hidden(f"{parent}_draw"))
        self.assertFalse(hidden(f"{parent}_roll"))
        self.assertFalse(hidden(f"{parent}_roll2"))
        self.assertFalse(hidden(parent))
        self.assertFalse(hidden(child))
        self.assertEqual(self.cmds.undoInfo(query=True, undoName=True), before)   # hiding is not an undo step

    def test_the_selection_is_what_it_was_after_a_count_a_drag_a_placement_change_and_their_undo(self):
        for picked in (["tail_00_M_GDE"], ["tail_00_M_GDE_pin2"], ["tail_00_M_GDE_socket1"],
                       ["tail_00_M_GDE_pin1", "hair_00_M_GDE_pin1"], ["tail_00_M_GDE", "hair_00_M_GDE"]):
            self.cmds.file(new=True, force=True)
            self.chain("tail", 6)
            self.chain("hair", 5)
            self.model.refresh()
            actions = {
                "typed count": lambda: self.model.apply_calls(self.model.plan_edit("jointCount", 8)),
                "drag": lambda: (self.model.begin_scrub(), [self.model.apply_calls(self.model.plan_edit("jointCount", v)) for v in (7, 8)],
                              self.model.end_scrub()),
                "placement": lambda: self.model.apply_calls(self.model.plan_edit("placement", "curve")),
            }
            for label, action in actions.items():
                self.select(*picked)
                action()
                self.assertEqual(sorted(self.cmds.ls(selection=True)), sorted(picked), f"{label} with {picked} selected")
                self.cmds.undo()
                self.assertEqual(sorted(self.cmds.ls(selection=True)), sorted(picked), f"undo of {label} with {picked} selected")
                self.model.refresh()

    def test_the_start_index_renames_the_guide_keeps_the_selection_and_a_clash_warns(self):
        from maya import cmds
        if not hasattr(cmds, "setRigGuideStartIndex"):
            self.skipTest("this RigModules.mll has no setRigGuideStartIndex")
        import bmaya.core.asset.guidefields as fields
        cmds.createRigGuide(kind="chain", name="armRibbon", side="Center", jointCount=3)
        cmds.createRigGuide(kind="chain", name="armRibbon", side="Center", jointCount=3, startIndex=3)
        self.model.refresh()
        self.assertEqual(sorted(guide["name"] for guide in self.model.guides), ["armRibbon_00_M_GDE", "armRibbon_03_M_GDE"])
        self.assertEqual(self.guide("armRibbon_03_M_GDE")["startIndex"], 3)
        self.assertEqual(fields.clashes(self.model.guides), [])
        before = list(self.model.guides)
        self.select("armRibbon_03_M_GDE_pin1")
        self.model.apply_calls(self.model.plan_edit("startIndex", 1))   # joints 1, 2, 3 against 0, 1, 2: they clash
        self.assertEqual(sorted(guide["name"] for guide in self.model.guides), ["armRibbon_00_M_GDE", "armRibbon_01_M_GDE"])
        self.assertEqual(self.cmds.ls(selection=True), ["armRibbon_01_M_GDE_pin1"], "the selected pin follows the rename")
        self.assertTrue(fields.new_clashes(before, self.model.guides), "the clash is reported as new")
        self.cmds.undo()
        self.model.refresh()
        self.assertEqual(sorted(guide["name"] for guide in self.model.guides), ["armRibbon_00_M_GDE", "armRibbon_03_M_GDE"])
        self.assertEqual(self.cmds.ls(selection=True), ["armRibbon_03_M_GDE_pin1"], "undo is one step and selects it again")

    def test_the_panel_state_reads_the_placement_the_scene_holds(self):
        import bmaya.core.asset.guidefields as fields
        self.chain("tail")
        self.chain("arm", 5, placement="curve", curveFit="cv")
        self.select("tail_00_M_GDE", "arm_00_M_GDE")
        views = fields.field_views(self.model.selected_guides())
        self.assertTrue(views["placement"].state.mixed)
        self.assertEqual((views["fit"].state.value, views["shapeCount"].state.value), ("cv", 3))

    def test_several_chains_switch_to_curve_at_once_and_undo_is_one_step(self):
        import json
        import bmaya.core.asset.guidefields as fields
        self.chain("tail")
        self.chain("hair")
        self.select("tail_00_M_GDE", "hair_00_M_GDE")
        calls = self.model.plan_edit("placement", "curve")
        self.assertEqual(len(calls), 2)
        results = self.model.apply_calls(calls)
        self.assertTrue(all(len(json.loads(result)["errors"]) == 8 for result in results), "the command returns each guide's report")
        self.assertIn("Average joint error", fields.placement_summary(results))
        self.assertEqual([self.guide(n)["placement"] for n in ("tail_00_M_GDE", "hair_00_M_GDE")], ["curve", "curve"])
        self.assertEqual(self.guide("tail_00_M_GDE")["fit"], "cv")
        self.assertEqual(self.model.selected, ["hair_00_M_GDE", "tail_00_M_GDE"])
        self.cmds.undo()
        self.model.refresh()
        self.assertEqual([self.guide(n)["placement"] for n in ("tail_00_M_GDE", "hair_00_M_GDE")], ["pins", "pins"],
                         "one undo puts both chains back")
        self.assertTrue(json.loads(self.cmds.getRigGuides()[0]))

    def test_the_shape_count_and_fit_of_a_curve_chain_are_edited_through_the_command(self):
        self.chain("tail", 10, placement="curve", curveFit="through")
        self.select("tail_00_M_GDE")
        self.model.apply_calls(self.model.plan_edit("shapeCount", 5))
        self.assertEqual(self.guide("tail_00_M_GDE")["shapeCount"], 5)
        self.model.apply_calls(self.model.plan_edit("fit", "cv"))
        self.assertEqual(self.guide("tail_00_M_GDE")["fit"], "cv")

    def test_a_joint_count_edit_changes_every_selected_chain_and_a_rename_keeps_the_selection(self):
        self.chain("tail", 6)
        self.chain("hair", 4)
        self.select("tail_00_M_GDE", "hair_00_M_GDE")
        self.model.apply_calls(self.model.plan_edit("jointCount", 7))
        self.assertEqual([self.guide(n)["jointCount"] for n in ("tail_00_M_GDE", "hair_00_M_GDE")], [7, 7])
        self.select("hair_00_M_GDE")
        self.model.apply_calls(self.model.plan_edit("name", "mane_00_M_GDE"))
        self.assertEqual(self.model.selected, ["mane_00_M_GDE"])

    def test_a_follower_is_no_row_and_the_command_refuses_it(self):
        import bmaya.core.asset.guidefields as fields
        self.cmds.createRigGuide(kind="chain", name="wing", side="Left", jointCount=6, mirror=True)
        self.select("wing_00_R_GDE")
        self.assertEqual(self.model.selected, [], "getRigGuides lists the Left guide only, so a follower picks no guide")
        with self.assertRaises(RuntimeError):
            self.model.apply_calls([fields.Call("setRigGuidePlacement", "wing_00_R_GDE", {"placement": "curve"})])
        self.select("wing_00_L_GDE")
        self.model.apply_calls(self.model.plan_edit("placement", "curve"))
        self.assertEqual(self.guide("wing_00_L_GDE")["placement"], "curve", "the Left guide changes and its follower with it")


if __name__ == "__main__":
    unittest.main()
