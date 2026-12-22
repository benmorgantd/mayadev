"""GuidesModel's property edits over a fake cmds, in mayapy (no plugin): the commands a field edit calls, the placement preview
as a query, one undo chunk for an edit, and the selection kept (under the new name after a rename).

Run with tests\\core\\run.bat.
"""

import json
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
    import maya.cmds as cmds
    if not hasattr(cmds, "about"):
        maya.standalone.initialize(name="python")
    try:
        import rigmodules.query  # noqa: F401
    except ImportError:
        raise unittest.SkipTest("put RigModules' python folder on the path (RigModules.mod)")
    global bmaya
    import bmaya.core.asset.context
    import bmaya.core.asset.guidepresets
    import bmaya.core.observable
    import bmaya.maya.guidesmodel
    import bmaya.maya.util.undo


class FakeCmds:
    """Records every call and answers getRigGuides from a list."""

    def __init__(self, guides):
        self.guides = guides
        self.calls = []
        self.selection = []
        self.refused = {}
        self.tree = {}
        self.gone = set()   # nodes a command removed
        self.hidden = {}

    def getRigGuides(self):
        return [json.dumps(guide) for guide in self.guides]

    def ls(self, selection=False, long=False):
        return list(self.selection)

    def objExists(self, name):
        return name not in self.gone

    def select(self, names=None, replace=False, clear=False):
        self.selection = [] if clear else list(names)
        self.calls.append(("select", tuple(self.selection)))

    def setRigGuideDisplaySize(self, displaySize=None):
        return 2.0

    def undoInfo(self, **flags):
        if "stateWithoutFlush" not in flags:
            self.calls.append(("undoInfo", tuple(sorted(flags))))

    def listRelatives(self, node, children=False, type=None, fullPath=False):
        short = node.rsplit("|", 1)[-1]
        return [node + "|" + child for child in self.tree.get(short, [])]

    def getAttr(self, plug):
        return self.hidden.get(plug.rsplit(".", 1)[0].rsplit("|", 1)[-1], False)

    def setAttr(self, plug, value):
        self.hidden[plug.rsplit(".", 1)[0].rsplit("|", 1)[-1]] = value

    def deleteRigGuide(self, guide):
        self.calls.append(("deleteRigGuide", guide))
        return [guide]

    def _command(self, name):
        def call(guide, **flags):
            if guide in self.refused:
                raise RuntimeError(self.refused[guide])
            self.calls.append((name, guide, flags))
            if name == "setRigGuidePlacement" and flags.get("query"):
                return json.dumps({"guide": guide, "placement": flags.get("placement", "pins"), "changed": True, "errors": [0.0],
                                   "averageError": 0.0, "maxError": 0.0, "chainLength": 1.0, "jointCount": 1})
            if name == "setRigGuideStartIndex":
                return guide.replace("_00_", "_%02d_" % flags["startIndex"])
            return flags.get("name", guide)
        return call

    def __getattr__(self, name):
        if name.startswith(("set", "rename", "delete")):
            return self._command(name)
        raise AttributeError(name)


def chain(name, count=5, placement="pins"):
    return {"name": name, "kind": "chain", "side": "Center", "jointCount": count, "placement": placement, "warnings": [], "parent": None}


class GuidesModelProperties(unittest.TestCase):

    def test_the_outliner_hides_the_helpers_and_the_sockets_no_guide_hangs_from(self):
        fake = FakeCmds([chain("a_00_M_GDE")])
        fake.tree = {"a_00_M_GDE": ["a_00_M_GDE_pin1", "a_00_M_GDE_roll", "a_00_M_GDE_draw", "a_00_M_GDE_socket0", "a_00_M_GDE_socket1"],
                     "a_00_M_GDE_socket1": ["b_00_M_GDE"], "a_00_M_GDE_roll": ["a_00_M_GDE_roll0", "a_00_M_GDE_roll1"]}
        fake.hidden = {"a_00_M_GDE_roll": True, "a_00_M_GDE_roll1": True}   # hidden by an earlier version
        with mock.patch.object(bmaya.maya.guidesmodel, "cmds", fake), \
                mock.patch.object(bmaya.core.asset.guidepresets, "list_presets", return_value=[]):
            model = bmaya.maya.guidesmodel.GuidesModel(bmaya.core.asset.context.AssetContext(os.path.join(os.path.dirname(__file__), "no_projects")),
                                                       bmaya.core.observable.Event())
            model.refresh()
        self.assertEqual(sorted(name for name, hidden in fake.hidden.items() if hidden),
                         ["a_00_M_GDE_draw", "a_00_M_GDE_pin1", "a_00_M_GDE_socket0"])
        self.assertFalse(any(fake.hidden.get(name) for name in ("a_00_M_GDE_roll", "a_00_M_GDE_roll0", "a_00_M_GDE_roll1")), "the roll pins show")
        self.assertFalse(fake.hidden.get("a_00_M_GDE_socket1", False))

    def model(self, guides, selected):
        fake = FakeCmds(guides)
        fake.selection = list(selected)
        for module in (bmaya.maya.guidesmodel, bmaya.maya.util.undo):   # the model's commands, and its undo chunks
            patcher = mock.patch.object(module, "cmds", fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        context = bmaya.core.asset.context.AssetContext(os.path.join(os.path.dirname(__file__), "no_projects"))
        model = bmaya.maya.guidesmodel.GuidesModel(context, bmaya.core.observable.Event())
        with mock.patch.object(bmaya.core.asset.guidepresets, "list_presets", return_value=[]):
            model.refresh()
        self.addCleanup(setattr, model, "refresh", model.refresh)
        return model, fake

    def test_the_selected_guides_are_the_dicts_of_the_selection(self):
        model, _ = self.model([chain("a_00_M_GDE"), chain("b_00_M_GDE")], ["b_00_M_GDE_pin1"])
        self.assertEqual([guide["name"] for guide in model.selected_guides()], ["b_00_M_GDE"])

    def test_apply_runs_the_calls_in_one_undo_chunk_and_selects_the_same_guides_again(self):
        model, fake = self.model([chain("a_00_M_GDE"), chain("b_00_M_GDE")], ["a_00_M_GDE", "b_00_M_GDE"])
        model.apply_calls(model.plan_edit("jointCount", 9))
        self.assertEqual([call[0] for call in fake.calls], ["undoInfo", "setRigGuideJointCount", "setRigGuideJointCount", "select", "undoInfo"],
                         "the selecting is inside the chunk, or the first undo would only undo it")
        self.assertEqual(fake.calls[1][1:], ("a_00_M_GDE", {"jointCount": 9}))
        self.assertEqual(fake.calls[3], ("select", ("a_00_M_GDE", "b_00_M_GDE")))

    def test_a_rename_selects_the_guide_under_its_new_name(self):
        model, fake = self.model([chain("a_00_M_GDE")], ["a_00_M_GDE"])
        model.apply_calls(model.plan_edit("name", "z_00_M_GDE"))
        self.assertEqual(fake.calls[1], ("renameRigGuide", "a_00_M_GDE", {"name": "z_00_M_GDE"}))
        self.assertEqual(fake.calls[2], ("select", ("z_00_M_GDE",)))

    def test_an_edit_selects_again_what_was_selected_and_not_the_guides_handles(self):
        model, fake = self.model([chain("a_00_M_GDE"), chain("b_00_M_GDE")], ["a_00_M_GDE_pin2", "b_00_M_GDE_socket1"])
        model.apply_calls(model.plan_edit("jointCount", 9))
        self.assertEqual(fake.selection, ["a_00_M_GDE_pin2", "b_00_M_GDE_socket1"])

    def test_a_selected_node_the_edit_removed_falls_back_to_its_guide(self):
        model, fake = self.model([chain("a_00_M_GDE"), chain("b_00_M_GDE")], ["a_00_M_GDE_pin4", "b_00_M_GDE_pin1"])
        fake.gone = {"a_00_M_GDE_pin4"}
        model.apply_calls(model.plan_edit("jointCount", 3))
        self.assertEqual(fake.selection, ["a_00_M_GDE", "b_00_M_GDE_pin1"])

    def test_a_start_index_edit_keeps_a_selected_pin_under_the_new_name(self):
        guide = dict(chain("a_00_M_GDE"), startIndex=0)
        model, fake = self.model([guide], ["a_00_M_GDE_pin2", "a_00_M_GDE_socket1"])
        model.apply_calls(model.plan_edit("startIndex", 3))
        self.assertEqual(fake.calls[1], ("setRigGuideStartIndex", "a_00_M_GDE", {"startIndex": 3}))
        self.assertEqual(fake.selection, ["a_03_M_GDE_pin2", "a_03_M_GDE_socket1"])

    def test_a_rename_keeps_a_selected_pin_under_the_new_name(self):
        model, fake = self.model([chain("a_00_M_GDE")], ["a_00_M_GDE_pin2"])
        model.apply_calls(model.plan_edit("name", "z_00_M_GDE"))
        self.assertEqual(fake.selection, ["z_00_M_GDE_pin2"])

    def test_a_refusal_closes_the_undo_chunk_and_raises(self):
        model, fake = self.model([chain("a_00_M_GDE")], ["a_00_M_GDE"])
        fake.refused["a_00_M_GDE"] = "A chain needs at least 2 joints."
        with self.assertRaises(RuntimeError):
            model.apply_calls(model.plan_edit("jointCount", 1))
        self.assertEqual([call for call in fake.calls if call[0] == "undoInfo"], [("undoInfo", ("chunkName", "openChunk")),
                                                                                   ("undoInfo", ("closeChunk",))])

    def test_deleting_several_guides_is_one_undo_chunk(self):
        model, fake = self.model([chain("a_00_M_GDE"), chain("b_00_M_GDE")], ["a_00_M_GDE", "b_00_M_GDE"])
        model.delete_selected()
        self.assertEqual([call[0] for call in fake.calls if call[0] in ("undoInfo", "deleteRigGuide")],
                         ["undoInfo", "deleteRigGuide", "deleteRigGuide", "undoInfo"])


if __name__ == "__main__":
    unittest.main()
