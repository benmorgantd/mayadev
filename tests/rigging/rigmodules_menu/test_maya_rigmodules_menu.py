"""The RigModules menu: toolsets/rigmodules_menu.json and its tools in master_tool_registry.json.

The layout tests need only Python. The tool tests run each registry tool the way ToolMenu does (run_tool),
in mayapy against RIGMODULES_PLUGIN, the path of a RigModules.mll (copy it first if a Maya session
has the build loaded, because a loaded plugin locks the file). They skip without it. The call checks import
every tool module, so they need mayapy but not the plugin. Run with run.bat.
"""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "py", "scripts"))

from bmaya.core import tool_registry  # noqa: E402

try:
    import maya.standalone
except ImportError:
    maya = None

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "toolsets")
PLUGIN = os.environ.get("RIGMODULES_PLUGIN", "")
TEMPLATE = {
    "rigVersion": 1,
    "rigTemplateName": "MenuTest",
    "rigName": "game",
    "rigAuthor": "tests",
    "rigModules": [
        {"moduleType": "FkChain", "name": "spine_00_M_MOD", "shapeType": "Box",
         "moduleArgs": {"joints": [["Center", "spine1"]]}},
        {"moduleType": "FkChain", "name": "arm_00_L_MOD", "side": "Left", "shapeType": "Circle", "mirror": True,
         "moduleArgs": {"joints": [["Left", "arm"]]}, "parentStructure": {"start": "spine_00_M_MOD.end"}},
    ],
}


def _registry():
    return tool_registry.read_registry(os.path.join(TOOLS, "master_tool_registry.json"))


def _layout(name="rigmodules_menu.json"):
    return tool_registry.read_layout(os.path.join(TOOLS, name), _registry().tools)


def _menu_tools():
    """The registry's tools that the RigModules menu lists, by name, in menu order."""
    registry = _registry()
    return {registry.tools[item.tool].name: registry.tools[item.tool] for item in _layout().tool_items()}


class MenuLayout(unittest.TestCase):

    def test_every_menu_tool_is_in_the_registry(self):
        # read_layout refuses a layout that names a tool the registry doesn't have
        self.assertTrue(list(_layout().tool_items()))

    def test_top_level_is_submenus_in_order(self):
        items = _layout().items
        self.assertEqual([type(i) for i in items], [tool_registry.Submenu] * len(items))
        self.assertEqual([i.label for i in items],
                         ["panels", "asset", "mesh", "joints", "markers", "weights", "shapes", "control", "pose", "pose solvers", "clip", "debug"])

    def test_every_tool_is_in_the_menu_once(self):
        ids = [item.tool for item in _layout().tool_items()]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 75)

    def test_the_pose_solvers_submenu_has_a_tool_for_every_solver_command(self):
        # RigModules D98: authoring, then files, then queries and creation, then edit and delete.
        submenu = next(item for item in _layout().items if item.label == "pose solvers")
        groups, current = [], []
        for item in submenu.items:
            if isinstance(item, tool_registry.Separator):
                groups.append(current)
                current = []
            else:
                current.append(item.tool.split(".")[-1])
        groups.append(current)
        self.assertEqual(groups, [["add_pose", "capture_pose", "remove_pose", "rename_pose", "mirror_solver_pose", "show", "hide"],
                                  ["save_poses", "load_poses"],
                                  ["print_solver", "print_remap", "create_solvers"],
                                  ["edit_solver", "delete_solver"]])

    def test_the_pose_solver_tools_call_the_commands_the_tools_module_wraps(self):
        tools = _registry().tools
        calls = {tool_id: (tool.call.function, tool.call.kwargs) for tool_id, tool in tools.items()
                 if tool_id.startswith("rigmodules.pose_solver.")}
        self.assertEqual(len(calls), 14)
        self.assertEqual(calls["rigmodules.pose_solver.add_pose"], ("add_pose_interactive", {"capture": False}))
        self.assertEqual(calls["rigmodules.pose_solver.capture_pose"], ("add_pose_interactive", {"capture": True}))
        for tool_id in calls:
            self.assertEqual(tools[tool_id].call.module, "bmaya.maya.posesolvertools", tool_id)

    def test_the_markers_submenu(self):
        # RigModules D73: make a foot's six markers, mirror them, and save and load the asset's markers file.
        markers = next(item for item in _layout().items if item.label == "markers")
        self.assertEqual([item.tool for item in markers.items],
                         ["rigmodules.markers.add_foot_markers", "rigmodules.markers.mirror_markers",
                          "rigmodules.markers.save_markers", "rigmodules.markers.load_markers"])

    def test_the_asset_submenu_adds_rigs_looks_and_skeletons(self):
        # A variant became a rig and a look (RigModules D54), and a skeleton is saved and loaded as its skeleton file.
        asset = next(item for item in _layout().items if item.label == "asset")
        self.assertEqual([item.tool.split(".")[-1] for item in asset.items if hasattr(item, "tool")],
                         ["new_project", "new_asset", "new_rig", "new_look", "save_skeleton", "load_skeleton", "save_model",
                          "build_rig", "load_published", "save_rig"])

    def test_the_dev_tools_are_in_the_bmaya_menu(self):
        ids = [item.tool for item in _layout("bmaya_menu.json").tool_items()]
        for tool_id in ("bmaya.dev.reload_rigmodules", "bmaya.dev.unload_rigmodules", "bmaya.dev.reload_menu"):
            self.assertIn(tool_id, ids)


class RegistryCalls(unittest.TestCase):
    """Imports every tool module, so it needs mayapy and the rigmodules package, but not the plugin."""

    @classmethod
    def setUpClass(cls):
        if maya is None:
            raise unittest.SkipTest("needs mayapy")
        maya.standalone.initialize(name="python")

    def test_every_registry_call_resolves_and_binds_to_its_function(self):
        issues = tool_registry.check_calls(_registry())
        self.assertEqual([f"{i.where}: {i.message}" for i in issues], [])


class MenuScripts(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if maya is None:
            raise unittest.SkipTest("needs mayapy")
        if not os.path.isfile(PLUGIN):
            raise unittest.SkipTest("set RIGMODULES_PLUGIN to a RigModules.mll")
        maya.standalone.initialize(name="python")
        from maya import cmds
        if not cmds.pluginInfo(PLUGIN, query=True, loaded=True):
            cmds.loadPlugin(PLUGIN)
        cls.cmds = cmds
        cls.tools = _menu_tools()

    def setUp(self):
        self.temp = tempfile.mkdtemp(prefix="bmaya_rigmodules_menu_")
        self.addCleanup(shutil.rmtree, self.temp, True)
        self.cmds.file(new=True, force=True)
        path = os.path.join(self.temp, "template.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(TEMPLATE, handle)
        self.cmds.createRigFromTemplate(*self.make_skeleton(), template=path.replace("\\", "/"), asset="shooter\\hero", namespace="hero")
        # The build moves the joints into the asset's namespace, so look them up afterwards.
        self.joints = self.cmds.ls(type="joint")
        self.root = "hero:rigRootModule1"
        self.left = self.cmds.getRigControls(self.root, side="Left")[0]
        self.right = self.cmds.getRigControls(self.root, side="Right")[0]

    def make_skeleton(self):
        cmds = self.cmds
        cmds.namespace(add=":skel")
        cmds.select(clear=True)
        spine = cmds.joint(name=":skel:spine1_00_M_JNT", position=(0, 10, 0))
        cmds.rigJointMarkup(spine, usage="spine1", side="Center", export=True, skin=True)
        joints = [spine]
        for side, x in (("Left", 2), ("Right", -2)):
            cmds.select(spine, replace=True)
            joint = cmds.joint(name=f":skel:arm_00_{side[0]}_JNT", position=(x, 10, 0))
            cmds.rigJointMarkup(joint, usage="arm", side=side, export=True, skin=True)
            joints.append(joint)
        return joints

    @contextlib.contextmanager
    def answers(self, *answers):
        """Answers the tools' questions in order for the block, through the session's prompter slot, as a GUI
        session's Qt prompter would. Every answer must be used."""
        import bmaya.core.prompts
        prompter = bmaya.core.prompts.ScriptedPrompter(answers)
        bmaya.core.prompts.register_prompter(prompter)
        try:
            yield prompter
        finally:
            bmaya.core.prompts.reset_prompter()
        self.assertEqual(prompter.remaining, 0, f"unused answers; asked: {prompter.asked}")

    def run_tool(self, name, selection):
        """Runs a registry tool as the menu does (run_tool), with the selection set first."""
        if selection:
            self.cmds.select(selection, replace=True)
        else:
            self.cmds.select(clear=True)
        tool_registry.run_tool(self.tools[name])

    def selected(self):
        return [node.lstrip(":") for node in self.cmds.ls(sl=True)]

    def test_print_joint_markup_prints_each_joint(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.run_tool("Print Joint Markup", self.joints)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), len(self.joints))
        self.assertIn("hero:spine1_00_M_JNT: JointMarkup(usage='spine1', side='Center', export=True, skin=True)", lines)

    def test_add_twist_joints_fills_in_the_form_and_adds_joints_between_the_selection(self):
        import bmaya.maya.assettools
        cmds = self.cmds
        cmds.select(clear=True)
        start = cmds.joint(name="up_00_L_JNT", position=(0, 0, 0))
        end = cmds.joint(name="up_01_L_JNT", position=(8, 0, 0))
        settings = bmaya.maya.assettools.TwistJointSettings(name="upTwist", count=5)
        with self.answers(settings):
            self.run_tool("Add Twist Joints...", [start, end])
        self.assertEqual(sorted(j for j in cmds.ls(type="joint") if j.startswith("upTwist")), [f"upTwist_0{i}_L_JNT" for i in range(5)])
        self.assertEqual(len(cmds.listRelatives(start, children=True)), 6)

    def test_mirror_joints_mirrors_the_selected_left_joints(self):
        self.cmds.select(clear=True)
        self.cmds.joint(name="arm_twist_00_L_JNT", position=(3, 10, 0))
        self.run_tool("Mirror Joints (L to R)", ["arm_twist_00_L_JNT"])
        self.assertEqual(self.selected(), ["arm_twist_00_R_JNT"])
        self.assertEqual([round(v, 4) for v in self.cmds.xform("arm_twist_00_R_JNT", query=True, worldSpace=True, translation=True)], [-3, 10, 0])

    def test_add_foot_markers_then_mirror_them(self):
        # Add Foot Markers makes the six ReverseFoot markers at the selected joint on its side (RigModules D73, D74), and
        # Mirror Markers writes the other side's. The arms are at x 2 and -2, so a mirrored marker lands on the right arm.
        self.cmds.file(new=True, force=True)
        self.make_skeleton()
        self.run_tool("Add Foot Markers", ["skel:arm_00_L_JNT"])
        left = self.selected()
        self.assertEqual(sorted(left), sorted(f"skel:{usage}_00_L_MRK" for usage in ("heel", "ball", "bankIn", "bankOut", "toeTip", "toe")))
        self.run_tool("Mirror Markers", left)
        right = self.selected()
        self.assertEqual(sorted(right), sorted(name.replace("_L_MRK", "_R_MRK") for name in left))
        self.assertEqual([round(v, 4) for v in self.cmds.xform("skel:heel_00_R_MRK", query=True, worldSpace=True, translation=True)], [-2, 10, 0])

    def test_marker_tools_need_a_joint_or_markers(self):
        with self.assertRaises(RuntimeError):
            self.run_tool("Add Foot Markers", [])
        with self.assertRaises(RuntimeError):
            self.run_tool("Mirror Markers", self.joints[:1])

    def test_remove_joint_markup(self):
        self.run_tool("Remove Joint Markup", self.joints[:1])
        self.assertEqual(self.cmds.rigJointMarkup(self.joints[0], query=True, usage=True), [""])

    def test_mark_joints_from_names_marks_by_name_and_side(self):
        cmds = self.cmds
        cmds.select(clear=True)
        made = [cmds.joint(name=name, position=(index, 0, 0)) for index, name in
                enumerate(("shoulder_00_L_JNT", "hip_01_R_JNT", "spine_02_M_JNT"))]
        self.run_tool("Mark Joints from Names", made)
        self.assertEqual([cmds.rigJointMarkup(joint, query=True, usage=True)[0] for joint in made],
                         ["shoulder_00", "hip_01", "spine_02"])
        self.assertEqual([cmds.rigJointMarkup(joint, query=True, side=True)[0] for joint in made],
                         ["Left", "Right", "Center"])
        self.assertIn('"export":true', cmds.rigJointMarkup(made[0], query=True)[0])
        self.assertIn('"skin":true', cmds.rigJointMarkup(made[0], query=True)[0])

    def test_mark_joints_from_names_marks_nothing_when_a_name_does_not_fit(self):
        cmds = self.cmds
        cmds.select(clear=True)
        good = cmds.joint(name="knee_00_L_JNT", position=(0, 0, 0))
        bad = cmds.joint(name="odd_JNT", position=(1, 0, 0))
        with self.assertRaisesRegex(RuntimeError, "odd_JNT"):
            self.run_tool("Mark Joints from Names", [good, bad])
        self.assertEqual(cmds.rigJointMarkup(good, query=True, usage=True), [""])

    def test_mark_joints_from_names_replaces_markup_in_one_undo_step(self):
        cmds = self.cmds
        cmds.undoInfo(state=True, infinity=True)
        cmds.select(clear=True)
        marked = cmds.joint(name="shoulder_00_L_JNT", position=(0, 0, 0))
        unmarked = cmds.joint(name="hip_01_R_JNT", position=(1, 0, 0))
        cmds.rigJointMarkup(marked, usage="old", side="Center", export=False, skin=False)
        self.run_tool("Mark Joints from Names", [marked, unmarked])
        self.assertEqual(cmds.rigJointMarkup(marked, unmarked, query=True, usage=True), ["shoulder_00", "hip_01"])
        self.assertIn('"export":true', cmds.rigJointMarkup(marked, query=True)[0])
        cmds.undo()
        self.assertEqual(cmds.rigJointMarkup(marked, unmarked, query=True, usage=True), ["old", ""])

    def test_joint_tools_need_joints(self):
        with self.assertRaises(RuntimeError):
            self.run_tool("Print Joint Markup", self.root)

    def test_select_all_controls(self):
        self.run_tool("Select All Controls", self.root)
        expected = [c.lstrip(":") for c in self.cmds.getRigControls(self.root)]
        self.assertEqual(sorted(self.selected()), sorted(expected))

    def test_rig_tools_act_on_the_active_rig_without_selecting_its_root(self):
        expected = sorted(c.lstrip(":") for c in self.cmds.getRigControls(self.root))
        for selection in ([self.left], [self.joints[0]], []):
            with self.subTest(selection=selection):
                self.run_tool("Select All Controls", selection or None)
                self.assertEqual(sorted(self.selected()), expected)

    def test_rig_tools_need_a_rig_in_the_scene(self):
        self.cmds.file(new=True, force=True)
        with self.assertRaisesRegex(RuntimeError, "no RigModules rig"):
            self.run_tool("Select All Controls", None)

    def test_select_mirror_controls(self):
        self.run_tool("Select Mirror Controls", [self.left])
        self.assertEqual(self.selected(), [self.right.lstrip(":")])

    def test_select_module_controls_selects_every_control_of_the_selected_modules(self):
        self.run_tool("Select Module Controls", [self.left])
        selected = self.selected()
        self.assertIn(self.left.lstrip(":"), selected)
        self.assertGreaterEqual(len(selected), 1)
        self.assertNotIn(self.right.lstrip(":"), selected)   # the Right module is another module

    def test_select_module_controls_needs_rig_controls(self):
        with self.assertRaisesRegex(RuntimeError, "controls set"):
            self.run_tool("Select Module Controls", self.joints[0])

    def test_mirror_shapes_both_directions(self):
        cmds = self.cmds
        cmds.setAttr(self.left + ".shapeType", 1)  # Sphere
        self.run_tool("Mirror Shapes Left to Right", self.root)
        self.assertEqual(cmds.getAttr(self.right + ".shapeType"), 1)

        cmds.setAttr(self.right + ".shapeType", 0)
        self.run_tool("Mirror Shapes Right to Left", self.root)
        self.assertEqual(cmds.getAttr(self.left + ".shapeType"), 0)

    def test_save_and_load_shapes_through_the_file_dialog(self):
        cmds = self.cmds
        path = os.path.join(self.temp, "shapes.json").replace("\\", "/")
        before = cmds.getAttr(self.left + ".shapeType")
        with self.answers(path, path):
            self.run_tool("Save Control Shapes...", self.root)
            self.assertTrue(os.path.isfile(path))
            cmds.setAttr(self.left + ".shapeType", (before + 1) % 2)
            self.run_tool("Load Control Shapes...", self.root)
        self.assertEqual(cmds.getAttr(self.left + ".shapeType"), before)

    def test_mirror_pose_goes_from_the_selected_controls_side(self):
        cmds = self.cmds
        cmds.setAttr(self.left + ".rotateY", 20)
        cmds.setAttr(self.right + ".rotateY", -5)
        self.run_tool("Mirror Pose", [self.left])
        self.assertEqual(cmds.getAttr(self.right + ".rotateY"), 20)

        self.run_tool("Mirror Pose", [self.right])   # the Right control is now the source, and it holds 20 as well
        cmds.setAttr(self.right + ".rotateY", 7)
        self.run_tool("Mirror Pose", [self.right])
        self.assertEqual(cmds.getAttr(self.left + ".rotateY"), 7)

    def test_mirror_pose_both_directions_on_the_whole_rig(self):
        cmds = self.cmds
        cmds.setAttr(self.left + ".rotateY", 20)
        self.run_tool("Mirror Pose Left to Right", None)
        self.assertEqual(cmds.getAttr(self.right + ".rotateY"), 20)
        cmds.setAttr(self.right + ".rotateY", 9)
        self.run_tool("Mirror Pose Right to Left", None)
        self.assertEqual(cmds.getAttr(self.left + ".rotateY"), 9)

    def test_flip_pose_swaps_the_sides(self):
        cmds = self.cmds
        cmds.setAttr(self.left + ".rotateY", 20)
        cmds.setAttr(self.right + ".rotateY", 3)
        self.run_tool("Flip Pose", None)
        self.assertAlmostEqual(cmds.getAttr(self.left + ".rotateY"), 3)
        self.assertAlmostEqual(cmds.getAttr(self.right + ".rotateY"), 20)

    def test_zero_pose_acts_on_the_selection_only(self):
        cmds = self.cmds
        cmds.setAttr(self.left + ".rotateY", 20)
        cmds.setAttr(self.right + ".rotateY", 20)
        self.run_tool("Zero Pose", [self.left])
        self.assertEqual(cmds.getAttr(self.left + ".rotateY"), 0)
        self.assertEqual(cmds.getAttr(self.right + ".rotateY"), 20)

    def test_save_and_load_pose_through_the_file_dialog(self):
        cmds = self.cmds
        path = os.path.join(self.temp, "pose.json").replace("\\", "/")
        cmds.setAttr(self.left + ".rotateY", 20)
        with self.answers(path, path):
            self.run_tool("Save Pose...", None)
            self.assertTrue(os.path.isfile(path))
            cmds.setAttr(self.left + ".rotateY", 0)
            self.run_tool("Load Pose...", None)
        self.assertEqual(cmds.getAttr(self.left + ".rotateY"), 20)

    def read_fbx(self, path):
        import rigmodules.jointclip
        out = os.path.join(self.temp, "read.json")
        rigmodules.jointclip.read_fbx(path, out)
        with open(out, encoding="utf-8") as handle:
            return json.load(handle)

    def test_capture_joint_clip_writes_an_fbx_of_the_export_joints_over_the_playback_range(self):
        cmds = self.cmds
        path = os.path.join(self.temp, "walk.fbx").replace("\\", "/")
        cmds.playbackOptions(minTime=1, maxTime=4)
        with self.answers(path):
            self.run_tool("Capture Joint Clip...", None)
        clip = self.read_fbx(path)
        self.assertEqual(clip["startFrame"], 1)
        self.assertEqual(len(clip["poses"]), 4)
        self.assertEqual(sorted(joint["path"] for joint in clip["joints"]), ["spine1_00_M_JNT", "spine1_00_M_JNT/arm_00_L_JNT", "spine1_00_M_JNT/arm_00_R_JNT"])

    def test_capture_joint_pose_writes_an_fbx_with_one_frame(self):
        cmds = self.cmds
        path = os.path.join(self.temp, "idle.fbx").replace("\\", "/")
        cmds.currentTime(7)
        with self.answers(path):
            self.run_tool("Capture Joint Pose...", None)
        clip = self.read_fbx(path)
        # a pose is a one-frame animation (RigModules D42), so it keeps the frame it was captured on
        self.assertEqual((clip["startFrame"], len(clip["poses"])), (7, 1))

    def test_a_captured_pose_restores_the_controls(self):
        cmds = self.cmds
        path = os.path.join(self.temp, "idle.fbx").replace("\\", "/")
        cmds.setAttr(self.left + ".rotateY", 20)
        with self.answers(path, path):
            self.run_tool("Capture Joint Pose...", None)
            cmds.setAttr(self.left + ".rotateY", 0)
            self.run_tool("Pose From Joint Pose...", None)
        self.assertAlmostEqual(cmds.getAttr(self.left + ".rotateY"), 20, places=2)
        self.assertEqual(cmds.keyframe(self.left, query=True, keyframeCount=True), 0)

    def test_a_captured_clip_keys_the_controls(self):
        cmds = self.cmds
        path = os.path.join(self.temp, "walk.fbx").replace("\\", "/")
        cmds.setKeyframe(self.left + ".rotateY", time=1, value=0, inTangentType="linear", outTangentType="linear")
        cmds.setKeyframe(self.left + ".rotateY", time=3, value=60, inTangentType="linear", outTangentType="linear")
        cmds.playbackOptions(minTime=1, maxTime=3)
        with self.answers(path, path):
            self.run_tool("Capture Joint Clip...", None)
            cmds.cutKey(self.left, attribute="rotateY", clear=True)
            cmds.setAttr(self.left + ".rotateY", 0)
            self.run_tool("Animate From Joint Clip...", None)
        self.assertAlmostEqual(cmds.getAttr(self.left + ".rotateY", time=2), 30, places=2)
        self.assertAlmostEqual(cmds.getAttr(self.left + ".rotateY", time=3), 60, places=2)

    def test_joint_clip_tools_reject_a_file_that_is_not_fbx(self):
        cmds = self.cmds
        path = os.path.join(self.temp, "bad.fbx").replace("\\", "/")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{}")
        with self.answers(path, path):
            for name in ("Pose From Joint Pose...", "Animate From Joint Clip..."):
                with self.subTest(name):
                    with self.assertRaises(Exception):
                        self.run_tool(name, None)

    def test_save_and_load_animation_through_the_file_dialog(self):
        cmds = self.cmds
        path = os.path.join(self.temp, "anim.json").replace("\\", "/")
        cmds.setKeyframe(self.left + ".rotateY", time=1, value=0)
        cmds.setKeyframe(self.left + ".rotateY", time=3, value=60)
        cmds.playbackOptions(minTime=1, maxTime=3)
        with self.answers(path, path):
            self.run_tool("Save Animation...", None)
            self.assertTrue(os.path.isfile(path))
            cmds.cutKey(self.left, attribute="rotateY", clear=True)
            self.run_tool("Load Animation...", None)
        self.assertEqual(cmds.keyframe(self.left + ".rotateY", query=True, timeChange=True), [1, 3])
        self.assertAlmostEqual(cmds.getAttr(self.left + ".rotateY", time=3), 60, places=3)
        self.assertEqual(cmds.keyframe(self.right + ".rotateY", query=True, keyframeCount=True), 0)

    def test_load_animation_mirrored_puts_the_left_keys_on_the_right(self):
        cmds = self.cmds
        path = os.path.join(self.temp, "anim.json").replace("\\", "/")
        cmds.setKeyframe(self.left + ".rotateY", time=1, value=20)
        cmds.playbackOptions(minTime=1, maxTime=1)
        with self.answers(path, path):
            self.run_tool("Save Animation...", None)
            cmds.cutKey(self.left, attribute="rotateY", clear=True)
            self.run_tool("Load Animation Mirrored...", None)
        self.assertEqual(cmds.keyframe(self.right + ".rotateY", query=True, keyframeCount=True), 1)
        self.assertEqual(cmds.keyframe(self.left + ".rotateY", query=True, keyframeCount=True), 0)

    def test_the_skeleton_and_clip_tools_need_the_assets_folder(self):
        import bmaya.core.asset
        import bmaya.maya.assettools
        cmds = self.cmds
        path = os.path.join(self.temp, "walk.fbx").replace("\\", "/")
        with mock.patch.object(bmaya.maya.assettools, "find_asset", return_value=None),                 mock.patch.object(bmaya.core.asset.Asset, "exists", return_value=False),                 self.answers(path):
            for name in ("Save Skeleton Export", "Check Clip Against Skeleton..."):
                with self.subTest(name):
                    with self.assertRaisesRegex(bmaya.core.asset.AssetError, "New Asset"):
                        self.run_tool(name, None)

    def test_edit_clip_properties_writes_the_file_beside_the_fbx(self):
        import bmaya.core.asset.animproperties as animproperties
        import bmaya.maya.assettools
        path = os.path.join(self.temp, "walk.fbx").replace("\\", "/")
        with self.answers(path, bmaya.maya.assettools.ClipSettings(loop=True, root_motion=False, additive="local")) as asked:
            self.run_tool("Edit Clip Properties...", None)
        self.assertEqual(asked.asked[1].default, bmaya.maya.assettools.ClipSettings(), "the form starts at the defaults")
        properties = animproperties.read(animproperties.get_path(path))
        self.assertEqual((properties.loop, properties.root_motion, properties.additive), (True, False, "local"))

    def test_cancelled_joint_pose_dialog_does_nothing(self):
        with self.answers(*[None] * 9):
            self.run_tool("Pose From Joint Pose...", None)
            self.run_tool("Animate From Joint Clip...", None)
            self.run_tool("Capture Joint Clip...", None)
            self.run_tool("Capture Joint Pose...", None)
            self.run_tool("Save Animation...", None)
            self.run_tool("Load Animation...", None)
            self.run_tool("Load Animation Mirrored...", None)
            self.run_tool("Check Clip Against Skeleton...", None)
            self.run_tool("Edit Clip Properties...", None)
        self.assertEqual(os.listdir(self.temp), ["template.json"])

    def test_cancelled_pose_dialog_does_nothing(self):
        with self.answers(None):
            self.run_tool("Save Pose...", None)
        self.assertEqual(os.listdir(self.temp), ["template.json"])

    def test_pose_tools_never_key(self):
        self.cmds.setAttr(self.left + ".rotateY", 20)
        for name in ("Mirror Pose", "Flip Pose", "Zero Pose"):
            self.run_tool(name, None)
        self.assertEqual(self.cmds.ls(type="animCurve"), [])

    def test_key_all_controls_keys_every_control_without_a_selection(self):
        self.run_tool("Key All Controls", None)
        for control in self.cmds.getRigControls(self.root):
            self.assertTrue(self.cmds.keyframe(control, query=True, name=True), control)

    def test_key_selected_modules_keys_the_module_of_a_selected_control(self):
        self.run_tool("Key Selected Modules", [self.left])
        self.assertTrue(self.cmds.keyframe(self.left, query=True, name=True))
        self.assertFalse(self.cmds.keyframe(self.right, query=True, name=True))

    def test_key_selected_modules_accepts_a_module_node(self):
        module = self.cmds.listConnections(self.left + ".rigModule", source=True, destination=False)[0]
        self.run_tool("Key Selected Modules", [module])
        self.assertTrue(self.cmds.keyframe(self.left, query=True, name=True))
        self.assertFalse(self.cmds.keyframe(self.right, query=True, name=True))

    def test_key_selected_modules_needs_a_selection(self):
        with self.assertRaisesRegex(RuntimeError, "Select modules"):
            self.run_tool("Key Selected Modules", None)

    def make_skinned_box(self):
        cmds = self.cmds
        box = cmds.polyCube(name=":hero:box_geo", constructionHistory=False)[0]
        cluster = cmds.skinCluster("hero:spine1_00_M_JNT", "hero:arm_00_L_JNT", box, toSelectedBones=True)[0]
        return box, cluster

    def test_mark_meshes_for_skinning_and_new_ids(self):
        box, _ = self.make_skinned_box()
        self.run_tool("Mark Meshes for Skinning", [box, self.joints[0]])
        first = self.cmds.getAttr(box + ".meshId")
        self.assertTrue(first)
        self.run_tool("Mark Meshes with New Ids", [box])
        self.assertNotEqual(self.cmds.getAttr(box + ".meshId"), first)

    def test_save_and_load_skin_weights_through_the_folder_dialog(self):
        cmds = self.cmds
        box, cluster = self.make_skinned_box()
        self.run_tool("Mark Meshes for Skinning", [box])
        folder = os.path.join(self.temp, "weights")
        with self.answers(folder, folder):
            self.run_tool("Save Skin Weights...", self.root)
            self.assertEqual(os.listdir(folder), ["box_geo.json"])
            cmds.delete(cluster)
            self.run_tool("Load Skin Weights...", self.root)
        self.assertTrue(cmds.ls(cmds.listHistory(box), type="skinCluster"))

    def test_load_skin_weights_by_name_takes_the_files_mesh_id(self):
        cmds = self.cmds
        box, cluster = self.make_skinned_box()
        self.run_tool("Mark Meshes for Skinning", [box])
        saved_id = cmds.getAttr(box + ".meshId")
        folder = os.path.join(self.temp, "weights")
        with self.answers(folder, folder):
            self.run_tool("Save Skin Weights...", self.root)
            cmds.delete(cluster)
            self.run_tool("Mark Meshes with New Ids", [box])
            self.run_tool("Load Skin Weights by Name...", self.root)
        self.assertTrue(cmds.ls(cmds.listHistory(box), type="skinCluster"))
        self.assertEqual(cmds.getAttr(box + ".meshId"), saved_id)

    def test_smooth_skin_weights_smooths_the_selected_vertices_in_one_undo_step(self):
        cmds = self.cmds
        box, cluster = self.make_skinned_box()
        before = [cmds.skinPercent(cluster, f"{box}.vtx[{v}]", query=True, value=True) for v in range(8)]
        self.run_tool("Smooth Skin Weights", [f"{box}.vtx[0:7]"])
        after = [cmds.skinPercent(cluster, f"{box}.vtx[{v}]", query=True, value=True) for v in range(8)]
        for row in after:
            self.assertAlmostEqual(sum(row), 1.0, places=6)
        cmds.undo()
        self.assertEqual([cmds.skinPercent(cluster, f"{box}.vtx[{v}]", query=True, value=True) for v in range(8)], before)

    def test_prune_to_max_influences_limits_the_selected_mesh_in_one_undo_step(self):
        cmds = self.cmds
        box = cmds.polyCube(name=":hero:prune_geo", constructionHistory=False)[0]
        joints = ["hero:spine1_00_M_JNT", "hero:arm_00_L_JNT"]
        cluster = cmds.skinCluster(*joints, box, toSelectedBones=True)[0]
        cmds.skinPercent(cluster, f"{box}.vtx[0]", transformValue=[(joints[0], 0.5), (joints[1], 0.5)])
        before = cmds.skinPercent(cluster, f"{box}.vtx[0]", query=True, value=True)
        self.run_tool("Prune to Max Influences (4)", [box])
        # two influences are already within the limit, so nothing is written
        self.assertEqual(cmds.skinPercent(cluster, f"{box}.vtx[0]", query=True, value=True), before)
        self.assertGreaterEqual(cmds.pruneToMaxInfluences(box, maxInfluences=1), 1)
        row = cmds.skinPercent(cluster, f"{box}.vtx[0]", query=True, value=True)
        self.assertEqual(sorted(row), [0.0, 1.0])
        cmds.undo()
        self.assertEqual(cmds.skinPercent(cluster, f"{box}.vtx[0]", query=True, value=True), before)

    def test_prune_to_max_influences_needs_a_mesh(self):
        with self.assertRaises(RuntimeError):
            self.run_tool("Prune to Max Influences (4)", None)

    def test_bake_delta_mush_rewrites_the_selected_mesh_in_one_undo_step(self):
        cmds = self.cmds
        box, cluster = self.make_skinned_box()
        before = [cmds.skinPercent(cluster, f"{box}.vtx[{v}]", query=True, value=True) for v in range(8)]
        self.run_tool("Bake Delta Mush to Skin Weights", [box])
        for v in range(8):
            row = cmds.skinPercent(cluster, f"{box}.vtx[{v}]", query=True, value=True)
            self.assertAlmostEqual(sum(row), 1.0, places=6)
        cmds.undo()
        self.assertEqual([cmds.skinPercent(cluster, f"{box}.vtx[{v}]", query=True, value=True) for v in range(8)], before)

    def test_bake_delta_mush_needs_a_mesh(self):
        with self.assertRaises(RuntimeError):
            self.run_tool("Bake Delta Mush to Skin Weights", None)

    def test_the_skin_brush_needs_a_gui_maya(self):
        # Maya creates no contexts in batch, so mayapy can only check the refusal. The brush itself is checked by hand.
        with self.assertRaisesRegex(RuntimeError, "needs a GUI Maya"):
            self.run_tool("Skin Brush", None)

    def test_smooth_skin_weights_needs_a_mesh(self):
        with self.assertRaisesRegex(RuntimeError, "needs meshes"):
            self.run_tool("Smooth Skin Weights", None)

    def run_bmaya_tool(self, tool_id, selection):
        """Runs a tool of the bmaya menu, with the selection set first."""
        self.cmds.select(selection, replace=True)
        tool_registry.run_tool(_registry().tools[tool_id])

    def test_zero_transforms_freezes_the_selection_without_moving_it(self):
        cmds = self.cmds
        cube = cmds.polyCube(constructionHistory=False)[0]
        cmds.move(1, 2, 3, cube)
        cmds.rotate(0, 30, 0, cube)
        self.run_bmaya_tool("bmaya.joints.zero_transforms", [cube])
        for channel in ("translate", "rotate"):
            self.assertEqual(cmds.getAttr(f"{cube}.{channel}")[0], (0, 0, 0))
        box = cmds.exactWorldBoundingBox(cube)
        self.assertAlmostEqual((box[0] + box[3]) / 2, 1, places=4)
        self.assertAlmostEqual((box[1] + box[4]) / 2, 2, places=4)

    def test_orient_to_world_clears_the_joints_world_rotation(self):
        cmds = self.cmds
        cmds.select(clear=True)
        joint = cmds.joint(name="orient_test_jnt", position=(0, 0, 0))
        cmds.setAttr(joint + ".jointOrient", 30, 40, 50)
        self.run_bmaya_tool("bmaya.joints.orient_to_world", [joint])
        rotation = cmds.xform(joint, query=True, worldSpace=True, rotation=True)
        for value in rotation:
            self.assertAlmostEqual(value, 0, places=3)

    def test_orient_to_world_keeps_the_local_values_and_the_children_in_place(self):
        cmds = self.cmds
        cmds.select(clear=True)
        group = cmds.group(empty=True, name="orient_keep_grp")
        cmds.rotate(10, 20, 30, group)
        cmds.select(clear=True)
        joint = cmds.joint(name="orient_keep_jnt", position=(1, 2, 3))
        child = cmds.joint(name="orient_keep_child_jnt", position=(2, 4, 3))
        cmds.parent(joint, group)
        cmds.setAttr(joint + ".rotate", 5, -15, 25)
        cmds.setAttr(joint + ".jointOrient", 30, 40, 50)
        cmds.setAttr(joint + ".scale", 1.5, 1.5, 1.5)
        before = {name: cmds.getAttr(f"{joint}.{name}")[0] for name in ("translate", "rotate", "scale")}
        child_world = cmds.xform(child, query=True, worldSpace=True, matrix=True)
        self.run_bmaya_tool("bmaya.joints.orient_to_world", [joint])
        for value in cmds.xform(joint, query=True, worldSpace=True, rotation=True):
            self.assertAlmostEqual(value, 0, places=3)
        for name, value in before.items():
            for actual, expected in zip(cmds.getAttr(f"{joint}.{name}")[0], value):
                self.assertAlmostEqual(actual, expected, places=4, msg=name)
        for actual, expected in zip(cmds.xform(child, query=True, worldSpace=True, matrix=True), child_world):
            self.assertAlmostEqual(actual, expected, places=3)

    def test_match_transforms_moves_the_selection_to_the_last_selected_object(self):
        cmds = self.cmds
        target = cmds.group(empty=True, name="match_target_grp")
        cmds.xform(target, worldSpace=True, translation=(3, 4, 5), rotation=(10, 20, 30))
        parent = cmds.group(empty=True, name="match_parent_grp")
        cmds.xform(parent, worldSpace=True, translation=(-2, 0, 1), rotation=(0, 45, 0))
        mover = cmds.group(empty=True, name="match_mover_grp", parent=parent)
        self.run_bmaya_tool("bmaya.transforms.match_transforms", [mover, target])
        expected = cmds.xform(target, query=True, worldSpace=True, matrix=True)
        for actual, wanted in zip(cmds.xform(mover, query=True, worldSpace=True, matrix=True), expected):
            self.assertAlmostEqual(actual, wanted, places=4)

    def test_match_transforms_needs_an_object_and_a_target(self):
        cmds = self.cmds
        lone = cmds.group(empty=True, name="match_lone_grp")
        with self.assertRaisesRegex(RuntimeError, "Select the objects to move"):
            self.run_bmaya_tool("bmaya.transforms.match_transforms", [lone])

    def test_orient_to_mesh_passes_the_joints_and_the_last_selected_mesh(self):
        import bmaya.maya.rigging.joint
        cmds = self.cmds
        plane = cmds.polyPlane(constructionHistory=False)[0]
        cmds.select(clear=True)
        first = cmds.joint(name="orient_mesh_a_jnt")
        cmds.select(clear=True)
        second = cmds.joint(name="orient_mesh_b_jnt")
        with mock.patch.object(bmaya.maya.rigging.joint, "orient_to_mesh") as orient:
            self.run_bmaya_tool("bmaya.joints.orient_to_mesh", [first, second, plane])
        orient.assert_called_once_with([first, second], plane)

    def test_orient_to_mesh_needs_a_joint_and_a_mesh(self):
        cmds = self.cmds
        cmds.select(clear=True)
        joint = cmds.joint(name="orient_lone_jnt")
        with self.assertRaisesRegex(RuntimeError, "Select the joints, then the mesh"):
            self.run_bmaya_tool("bmaya.joints.orient_to_mesh", [joint])

    def test_the_dev_tools_resolve_to_the_devreload_and_menu_functions(self):
        import bmaya.maya.devreload
        import bmaya.maya_ui.menus
        registry = _registry()
        for tool_id, function in (("bmaya.dev.reload_rigmodules", bmaya.maya.devreload.reload_rigmodules),
                                  ("bmaya.dev.unload_rigmodules", bmaya.maya.devreload.unload_rigmodules),
                                  ("bmaya.dev.reload_menu", bmaya.maya_ui.menus.reload_menus)):
            self.assertIs(tool_registry.resolve_call(registry.tools[tool_id].call), function)

    # ---- the pose solvers submenu (RigModules D98) ----------------------------------------------------

    SOLVER = "hero:armPose_00_L_CON"

    def build_with_solvers(self):
        """Rebuilds the rig with a mirrored pose solver: the arm's start follows the spine's end, and armPose_00_L_CON has
        its _R_ twin. Returns the Left solver. Rotating the spine control moves the driver."""
        template = dict(TEMPLATE, poseSolvers=[{"name": "armPose_00_L_CON", "mirror": True, "kernel": "linear",
                                                "targets": ["arm_00_L_MOD.start"], "drivers": [{"source": "spine_00_M_MOD.end"}]}])
        self.cmds.file(new=True, force=True)
        path = os.path.join(self.temp, "solver_template.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(template, handle)
        self.cmds.createRigFromTemplate(*self.make_skeleton(), template=path.replace("\\", "/"), asset="shooter\\hero", namespace="hero")
        self.spine = self.cmds.getRigControls("hero:rigRootModule1", side="Center")[0]
        return self.SOLVER

    def pose_names(self, solver):
        return [pose["name"] for pose in json.loads(self.cmds.getRigPoseSolver(solver))["poses"]["poses"]]

    def test_add_rename_and_remove_a_pose_on_the_selected_solver(self):
        solver = self.build_with_solvers()
        with self.answers("wave"):
            self.run_tool("Add Pose...", [solver])
        self.assertEqual(self.pose_names(solver), ["wave"])
        with self.answers("wave", "raised"):
            self.run_tool("Rename Pose...", [solver])
        self.assertEqual(self.pose_names(solver), ["raised"])
        with self.answers("raised"):
            self.run_tool("Remove Pose...", [solver])
        self.assertEqual(self.pose_names(solver), [])

    def test_without_a_selection_the_tools_ask_which_of_the_rigs_solvers(self):
        self.build_with_solvers()
        with self.answers("hero:armPose_00_R_CON", "wave") as asked:
            self.run_tool("Add Pose...", None)
        self.assertEqual(asked.asked[0].options, ("hero:armPose_00_L_CON", "hero:armPose_00_R_CON"))
        self.assertEqual(self.pose_names("hero:armPose_00_R_CON"), ["wave"])

    def test_capture_pose_reads_the_posed_drivers_into_an_existing_pose(self):
        solver = self.build_with_solvers()
        with self.answers("wave"):
            self.run_tool("Add Pose...", [solver])
        self.cmds.setAttr(self.spine + ".rotateZ", 40)
        with self.answers("wave"):
            self.run_tool("Capture Pose...", [solver])
        pose = json.loads(self.cmds.getRigPoseSolver(solver))["poses"]["poses"][0]
        self.assertEqual(pose["name"], "wave")
        self.assertEqual(list(pose["drivers"]), ["spine_00_M_MOD.end"])

    def test_capture_pose_while_the_drivers_are_at_rest_is_the_commands_error(self):
        solver = self.build_with_solvers()
        with self.answers("wave"):
            with self.assertRaisesRegex(RuntimeError, "at rest"):
                self.run_tool("Capture Pose...", [solver])

    def test_mirror_solver_pose_copies_the_pose_to_the_opposite_side_solver(self):
        solver = self.build_with_solvers()
        with self.answers("wave"):
            self.run_tool("Add Pose...", [solver])
        self.cmds.setAttr(self.spine + ".rotateZ", 40)
        with self.answers("wave"):
            self.run_tool("Capture Pose...", [solver])
        with self.answers("wave"):
            self.run_tool("Mirror Solver Pose...", [solver])
        self.assertEqual(self.pose_names("hero:armPose_00_R_CON"), ["wave"])

    def test_show_and_hide_pose_solvers_make_and_remove_the_ghosts(self):
        solver = self.build_with_solvers()
        self.run_tool("Show Pose Solvers", [solver])
        self.assertTrue(self.cmds.ls("hero:*_ghost"))
        self.run_tool("Hide Pose Solvers", None)   # no selection: the active rig's namespace
        self.assertFalse(self.cmds.ls("hero:*_ghost"))

    def test_save_and_load_solver_poses_through_the_file_dialog(self):
        solver = self.build_with_solvers()
        path = os.path.join(self.temp, "arm.rigposes.json").replace("\\", "/")
        with self.answers("wave"):
            self.run_tool("Add Pose...", [solver])
        with self.answers(path):
            self.run_tool("Save Solver Poses...", [solver])
        self.assertTrue(os.path.isfile(path))
        with self.answers("wave"):
            self.run_tool("Remove Pose...", [solver])
        self.assertEqual(self.pose_names(solver), [])
        with self.answers(path):
            self.run_tool("Load Solver Poses...", [solver])
        self.assertEqual(self.pose_names(solver), ["wave"])

    def test_print_pose_solver_reports_the_solver_through_the_log(self):
        solver = self.build_with_solvers()
        with self.assertLogs("bmaya", level="INFO") as logged:   # not stdout: a GUI session routes the log to Maya
            self.run_tool("Print Pose Solver", [solver])
        self.assertIn("armPose_00_L_CON", logged.output[0])
        self.assertIn("spine_00_M_MOD.end", logged.output[0])

    def test_print_remap_needs_a_remap_in_the_scene(self):
        with self.assertRaisesRegex(RuntimeError, "No remap"):
            self.run_tool("Print Remap", None)

    def test_create_pose_solvers_builds_them_from_a_template_file(self):
        entry = {"name": "armPose_00_L_CON", "kernel": "linear", "targets": ["arm_00_L_MOD.start"],
                 "drivers": [{"source": "spine_00_M_MOD.end"}]}
        path = os.path.join(self.temp, "solvers.json").replace("\\", "/")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(dict(TEMPLATE, poseSolvers=[entry]), handle)
        with self.answers(path):
            self.run_tool("Create Pose Solvers...", None)
        self.assertEqual(self.cmds.ls("hero:armPose_00_L_CON", type="rigPoseSolver"), ["hero:armPose_00_L_CON"])

    def test_delete_solver_removes_it_after_the_confirmation_and_undo_brings_it_back(self):
        solver = self.build_with_solvers()
        with self.answers(False):
            self.run_tool("Delete Solver...", [solver])
        self.assertEqual(len(self.cmds.ls(type="rigPoseSolver")), 2)
        with self.answers(True):
            self.run_tool("Delete Solver...", [solver])
        self.assertEqual(self.cmds.ls(type="rigPoseSolver"), ["hero:armPose_00_R_CON"])
        self.cmds.undo()
        self.assertEqual(len(self.cmds.ls(type="rigPoseSolver")), 2)

    def test_edit_solver_refuses_to_remove_the_only_driver_and_leaves_the_solver(self):
        solver = self.build_with_solvers()
        with self.answers("Remove driver", "spine_00_M_MOD.end"):
            with self.assertRaisesRegex(RuntimeError, "at least one driver"):
                self.run_tool("Edit Solver Drivers and Targets...", [solver])
        self.assertEqual(json.loads(self.cmds.getRigPoseSolver(solver))["drivers"], ["spine_00_M_MOD.end"])

    def test_the_pose_solver_tools_need_a_solver_in_the_scene(self):
        for name in ("Add Pose...", "Remove Pose...", "Print Pose Solver", "Save Solver Poses..."):
            with self.subTest(name):
                with self.assertRaisesRegex(RuntimeError, "No pose solver"):
                    self.run_tool(name, None)

    def test_cancelled_pose_solver_dialogs_do_nothing(self):
        solver = self.build_with_solvers()
        with self.answers(None, None, None):
            self.run_tool("Add Pose...", [solver])
            self.run_tool("Save Solver Poses...", [solver])
            self.run_tool("Load Solver Poses...", [solver])
        self.assertEqual(self.pose_names(solver), [])
        self.assertFalse([name for name in os.listdir(self.temp) if name.endswith(".rigposes.json")])

    def test_cancelled_file_dialog_does_nothing(self):
        with self.answers(None):
            self.run_tool("Save Control Shapes...", self.root)
        self.assertEqual(os.listdir(self.temp), ["template.json"])


if __name__ == "__main__":
    unittest.main()
