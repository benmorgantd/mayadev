"""The Asset Editor's Poses row and bmaya.maya.posefiles in mayapy: how a rig's pose solvers stand against their files in the
asset's poses folder, and the row menu's Save Poses and Load Poses (RigModules D98).

The RigModules commands are replaced by the fake the pose solver editor's tests use, which keeps solvers in a dict, so no
plugin is needed. It needs the rigmodules package on the path (RigModules.mod). Run with tests/asset/run.bat.
"""

import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "core"))

try:
    import maya.standalone
except ImportError:
    maya = None

HERO = "shooter\\main\\characters\\hero"
NS = "hero_game"
RAISE = {"name": "raise90", "drivers": {"armFk_00_L_MOD.start": {"rotate": [0, 0, 90]}},
         "fixups": {"deltoid_00_L_MOD.start": {"translate": [0, 0.4, 0]}}}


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


class PosesRow(unittest.TestCase):

    def setUp(self):
        import bmaya.core.asset
        import bmaya.core.asset.handlers
        import bmaya.core.asset.records
        import bmaya.core.prompts
        import bmaya.maya.assetfiles
        import bmaya.maya.assethandlers
        import bmaya.maya.posefiles
        import bmaya.maya.posesolvertools
        from fake_posesolver_commands import FakeCommands

        temp = tempfile.mkdtemp(prefix="bmaya_asset_poses_")
        self.addCleanup(shutil.rmtree, temp, True)
        root = os.path.join(temp, "projects")
        patcher = mock.patch.dict(os.environ, {"RIGGING_PROJECT_DIR": root, "BMAYA_VERSIONS_DIR": os.path.join(temp, "versions")})
        patcher.start()
        self.addCleanup(patcher.stop)
        bmaya.core.asset.Project.create(os.path.join(root, "shooter", "main"))
        self.asset = bmaya.core.asset.Asset.create(HERO, "Character")
        self.asset.add_rig("game", bmaya.core.asset.records.SkeletonRef("default"))
        self.prompts = bmaya.core.prompts
        self.posefiles = bmaya.maya.posefiles

        outer = self

        class Commands(FakeCommands):
            def ls(self, pattern=None, type=None, long=False):
                return super().ls(pattern, type)

            def saveRigSolverPoses(self, node, file=None):
                os.makedirs(os.path.dirname(file), exist_ok=True)
                with open(file, "w", encoding="utf-8") as handle:
                    json.dump({"version": 1, "poses": self.solvers[node].poses}, handle)
                return super().saveRigSolverPoses(node, file=file)

            def loadRigSolverPoses(self, node, file=None):
                with open(file, encoding="utf-8") as handle:
                    self.solvers[node].poses = json.load(handle)["poses"]
                return super().loadRigSolverPoses(node, file=file)

        self.commands = Commands()
        for module in (bmaya.maya.posefiles, bmaya.maya.posesolvertools, bmaya.maya.assethandlers):
            patcher = mock.patch.object(module, "cmds", self.commands)
            patcher.start()
            self.addCleanup(patcher.stop)
        for file_type in ("poses",):
            self.addCleanup(bmaya.core.asset.handlers.unregister, file_type)
        self.solver = self.commands.add_solver(f"{NS}:shoulderFix_00_L_CON")
        self.solver.poses = [dict(RAISE)]
        self.write_template({"rigName": "game", "poseSolvers": [{"name": "shoulderFix_00_L_CON"}]})

        rig = types.SimpleNamespace(rig_root=f"{NS}:rigRootModule1", namespace=NS, asset_id=HERO, rig_name="game")
        patcher = mock.patch.object(bmaya.maya.assetfiles.AssetFilesModel, "_find_rig", return_value=rig)
        patcher.start()
        self.addCleanup(patcher.stop)
        for scene_read in ("guides", "markers", "joints", "meshes"):   # the other rows read the scene with commands this test has not got
            patcher = mock.patch.object(bmaya.maya.assetfiles.AssetFilesModel, scene_read, return_value=[])
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(bmaya.maya.posefiles.rigmodules.query, "get_rigs", return_value=[rig])
        self.get_rigs = patcher.start()
        self.addCleanup(patcher.stop)
        import bmaya.core.asset.context
        self.context = bmaya.core.asset.context.AssetContext.start(HERO)
        self.addCleanup(self.context.stop)
        self.files = bmaya.maya.assetfiles.AssetFilesModel(self.context)
        self.files.opener = mock.Mock()
        self.files.pose_solvers_opener = mock.Mock()
        self.context.set_rig("game")
        self.files.refresh()

    def write_template(self, data):
        path = self.asset.path("template", "game")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def pose_file(self, name="shoulderFix_00_L_CON.rigposes.json"):
        return os.path.join(self.asset.path("poses"), name)

    def tool(self, name):
        return next(tool for tool in self.files.row("poses").tools if tool.name == name)

    def use(self, name, *answers):
        prompter = self.prompts.ScriptedPrompter(answers)
        self.prompts.register_prompter(prompter)
        self.addCleanup(self.prompts.reset_prompter)
        self.files.run_tool("poses", name)
        return prompter

    def test_the_row_is_read_only_and_says_how_the_solvers_stand(self):
        row = self.files.row("poses")
        self.assertEqual((row.label, row.owner, row.saves, row.loads), ("Poses", "game", False, False))
        self.assertEqual(row.path, self.asset.path("poses"))
        self.assertEqual((row.summary, row.problem), ("1 solver: 1 not saved", False))
        self.assertEqual([tool.name for tool in row.tools], ["open_pose_solvers", "save_poses", "load_poses", "open_folder"])
        self.assertEqual(self.tool("save_poses").blocked, "")
        self.assertIn("differs", self.tool("load_poses").blocked)
        self.assertIsInstance(row.detail, str)

    def test_save_poses_writes_the_file_and_the_row_then_says_saved(self):
        self.use("save_poses")
        self.assertTrue(os.path.isfile(self.pose_file()))
        self.assertEqual(self.files.row("poses").summary, "1 solver: 1 saved")
        self.assertTrue(self.tool("save_poses").blocked, "nothing differs now")
        self.assertEqual(self.files.row("poses").versions, 0, "a first save has no old poses folder to keep")
        self.assertEqual(self.commands.called("saveRigSolverPoses")[0][1]["file"], self.pose_file().replace("\\", "/"))

    def test_save_poses_writes_the_solver_list_beside_the_file_and_the_row_ignores_it(self):
        self.use("save_poses")
        sidecar = self.pose_file("shoulderFix_00_L_CON.rigsolver.json")
        with open(sidecar, encoding="utf-8") as handle:
            entries = json.load(handle)
        self.assertEqual([entry["name"] for entry in entries], ["shoulderFix_00_L_CON"])
        self.assertEqual(self.files.row("poses").summary, "1 solver: 1 saved")

    def test_saving_again_asks_first_and_keeps_the_old_folder_as_a_local_version(self):
        self.use("save_poses")
        self.solver.poses.append({"name": "forward90"})
        self.assertEqual(self.files.row("poses").summary, "1 solver: 1 saved", "the row is read on refresh, not on every edit")
        self.files.refresh()
        self.assertEqual(self.files.row("poses").summary, "1 solver: 1 scene differs")
        declined = self.use("save_poses", False)
        self.assertEqual(declined.remaining, 0)
        with open(self.pose_file(), encoding="utf-8") as handle:
            self.assertEqual(len(json.load(handle)["poses"]), 1, "declined: the file is as it was")
        self.use("save_poses", True)
        with open(self.pose_file(), encoding="utf-8") as handle:
            self.assertEqual(len(json.load(handle)["poses"]), 2)
        self.assertEqual(self.files.row("poses").versions, 1)

    def test_load_poses_replaces_the_scene_poses_with_the_file_after_asking_about_unsaved_edits(self):
        self.use("save_poses")
        self.solver.poses = [{"name": "other"}]
        self.files.refresh()
        self.assertEqual(self.files.row("poses").summary, "1 solver: 1 scene differs")
        self.use("load_poses", False)
        self.assertEqual(self.solver.poses, [{"name": "other"}], "declined")
        self.use("load_poses", True)
        self.assertEqual([pose["name"] for pose in self.solver.poses], ["raise90"])
        self.assertEqual(self.files.row("poses").summary, "1 solver: 1 saved")

    def test_a_template_poseFile_that_is_missing_is_red_and_save_fixes_it(self):
        self.write_template({"rigName": "game", "poseSolvers": [{"name": "shoulderFix_00_L_CON", "poseFile": "poses/shoulder.rigposes.json"}]})
        self.files.refresh()
        row = self.files.row("poses")
        self.assertEqual((row.summary, row.problem), ("1 solver: 1 file missing", True))
        self.assertIn("build fails", row.detail)
        self.use("save_poses")
        self.assertTrue(os.path.isfile(self.pose_file("shoulder.rigposes.json")))
        self.assertEqual((self.files.row("poses").summary, self.files.row("poses").problem), ("1 solver: 1 saved", False))

    def test_a_stale_file_is_red_and_loading_it_drops_what_the_solver_lacks_after_asking(self):
        self.use("save_poses")
        self.solver.drivers = ["legFk_00_L_MOD.start"]
        self.files.refresh()
        row = self.files.row("poses")
        self.assertEqual((row.summary, row.problem), ("1 solver: 1 file is stale", True))
        self.use("load_poses", False)
        self.assertEqual(self.commands.called("loadRigSolverPoses"), [])
        self.use("load_poses", True)
        self.assertEqual(len(self.commands.called("loadRigSolverPoses")), 1)

    def test_a_template_mirror_copy_is_never_written(self):
        self.write_template({"rigName": "game", "poseSolvers": [{"name": "shoulderFix_00_L_CON", "mirror": True}]})
        twin = self.commands.add_solver(f"{NS}:shoulderFix_00_R_CON")
        twin.poses = [dict(RAISE)]
        self.files.refresh()
        self.assertEqual(self.files.row("poses").summary, "2 solvers: 1 not saved, 1 mirrored")
        self.use("save_poses")
        self.assertEqual([args[0] for args, flags in self.commands.called("saveRigSolverPoses")], [f"{NS}:shoulderFix_00_L_CON"])

    def test_the_template_is_not_written_by_any_tool(self):
        path = self.asset.path("template", "game")
        with open(path, "rb") as handle:
            before = handle.read()
        self.use("save_poses")
        self.use("open_folder")
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_open_pose_solvers_passes_the_rigs_namespace_and_open_folder_makes_the_folder(self):
        self.use("open_pose_solvers")
        self.files.pose_solvers_opener.assert_called_once_with(NS)
        self.use("open_folder")
        self.files.opener.assert_called_once_with(self.asset.path("poses"))
        self.assertTrue(os.path.isdir(self.asset.path("poses")))

    def test_a_rig_not_in_the_scene_blocks_the_tools_and_says_what_is_on_disk(self):
        self.pose_file_dir = os.makedirs(self.asset.path("poses"), exist_ok=True)
        with open(self.pose_file("a.rigposes.json"), "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "poses": []}, handle)
        import bmaya.maya.assetfiles
        with mock.patch.object(bmaya.maya.assetfiles.AssetFilesModel, "_find_rig", return_value=None):
            self.files.refresh()
        row = self.files.row("poses")
        self.assertEqual(row.summary, "1 pose file. Build the rig to compare them with its solvers")
        for name in ("open_pose_solvers", "save_poses", "load_poses"):
            self.assertTrue(self.tool(name).blocked, name)
        self.assertEqual(self.tool("open_folder").blocked, "")

    def test_a_solver_with_no_poses_is_not_saved(self):
        self.solver.poses = []
        self.files.refresh()
        self.assertTrue(self.tool("save_poses").blocked)

    def test_the_editor_reads_one_solvers_file_and_saves_it_through_the_same_handler(self):
        node = f"{NS}:shoulderFix_00_L_CON"
        file = self.posefiles.solver_file(node)
        self.assertEqual((file.relative, file.state), ("poses/shoulderFix_00_L_CON.rigposes.json", "noFile"))
        self.assertEqual(self.posefiles.save_solver(node), self.pose_file())
        self.assertEqual(self.posefiles.solver_file(node).state, "matches")
        self.solver.poses.append({"name": "forward90"})
        self.assertEqual(self.posefiles.solver_file(node).state, "differs")
        self.posefiles.save_solver(node)
        self.files.refresh()
        self.assertEqual(self.files.row("poses").versions, 1, "the second save kept the first folder")

    def test_a_rig_with_no_asset_has_no_file_and_cannot_save(self):
        self.get_rigs.return_value = [types.SimpleNamespace(rig_root="x", namespace=NS, asset_id="", rig_name="game")]
        node = f"{NS}:shoulderFix_00_L_CON"
        self.assertIsNone(self.posefiles.solver_file(node))
        with self.assertRaises(RuntimeError):
            self.posefiles.save_solver(node)

    def test_a_template_mirror_copy_refuses_to_save_from_the_editor(self):
        self.write_template({"rigName": "game", "poseSolvers": [{"name": "shoulderFix_00_L_CON", "mirror": True}]})
        self.commands.add_solver(f"{NS}:shoulderFix_00_R_CON").poses = [dict(RAISE)]
        with self.assertRaises(RuntimeError) as raised:
            self.posefiles.save_solver(f"{NS}:shoulderFix_00_R_CON")
        self.assertIn("shoulderFix_00_L_CON", str(raised.exception) + self.posefiles.solver_file(f"{NS}:shoulderFix_00_R_CON").detail)


if __name__ == "__main__":
    unittest.main()
