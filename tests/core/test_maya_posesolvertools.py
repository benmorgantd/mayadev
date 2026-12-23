"""bmaya.maya.posesolvertools with maya.cmds replaced: how a tool picks its solver and pose, what it asks, and which command
it calls with which flags. Runs in mayapy without the RigModules plugin (the plugin-backed checks are in
tests/rigging/rigmodules_menu). Run with run.bat."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

import bmaya.core.prompts  # noqa: E402

try:
    import bmaya.maya.posesolvers  # noqa: E402
    import bmaya.maya.posesolvertools as tools  # noqa: E402
except ImportError as error:   # rigmodules (RigModules' python folder) or maya is not on the path: skip, as the other Maya tests do
    raise unittest.SkipTest(f"needs mayapy and RigModules' python folder on the path: {error}")  # noqa: B904

L = "|hero:armPose_00_L_CON"
R = "|hero:armPose_00_R_CON"


def report(*pose_names):
    return json.dumps({"name": "x", "mode": "matrix", "drivers": ["a.start"], "targets": ["b.start"], "status": "",
                       "weights": {name: 0.0 for name in pose_names},
                       "poses": {"version": 1, "poses": [{"name": name} for name in pose_names]}})


class SolverTools(unittest.TestCase):

    def setUp(self):
        patcher = mock.patch.object(tools, "cmds")
        self.cmds = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(bmaya.maya.posesolvers, "cmds", self.cmds)   # create_pose_solvers is there
        patcher.start()
        self.addCleanup(patcher.stop)
        self.selection = []
        self.scene = {"rigPoseSolver": [L, R], "rigRemap": []}
        self.cmds.ls.side_effect = self.ls
        self.cmds.getRigPoseSolver.return_value = report("wave")
        patcher = mock.patch.object(tools.bmaya.maya.activerig, "get_active_rig",
                                    return_value=mock.Mock(namespace="hero"))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.temp = tempfile.mkdtemp(prefix="bmaya_posesolver_")
        self.addCleanup(shutil.rmtree, self.temp, True)

    def ls(self, *args, **kwargs):
        if kwargs.get("selection"):
            return [node for node in self.selection if node in self.scene.get(kwargs.get("type"), [])]
        if args:   # a full name looked up: the opposite solver
            return [node for node in self.scene["rigPoseSolver"] if node.lstrip("|") == args[0]]
        return list(self.scene.get(kwargs.get("type"), []))

    def prompter(self, *answers):
        return bmaya.core.prompts.ScriptedPrompter(answers)

    def test_the_selected_solver_is_the_one_acted_on_without_a_question(self):
        self.selection = [R]
        prompter = self.prompter()
        self.assertEqual(tools.pick_solver("t", prompter), R)
        self.assertEqual(prompter.asked, [])

    def test_the_only_solver_of_the_rig_is_used_without_a_question(self):
        self.scene["rigPoseSolver"] = [L]
        prompter = self.prompter()
        self.assertEqual(tools.pick_solver("t", prompter), L)
        self.assertEqual(prompter.asked, [])

    def test_several_solvers_ask_with_short_names_and_none_chosen_is_a_cancel(self):
        prompter = self.prompter("hero:armPose_00_R_CON")
        self.assertEqual(tools.pick_solver("t", prompter), R)
        self.assertEqual(prompter.asked[0].options, ("hero:armPose_00_L_CON", "hero:armPose_00_R_CON"))
        self.assertIsNone(tools.pick_solver("t", self.prompter(None)))

    def test_no_solver_is_an_error(self):
        self.scene["rigPoseSolver"] = []
        with self.assertRaisesRegex(RuntimeError, "No pose solver"):
            tools.pick_solver("t", self.prompter())

    def test_the_opposite_solver_swaps_the_side_in_the_name(self):
        self.assertEqual(tools.get_opposite_solver(L), R)
        self.assertEqual(tools.get_opposite_solver(R), L)
        self.assertIsNone(tools.get_opposite_solver("|hero:spineFix_00_M_CON"))
        self.scene["rigPoseSolver"] = [L]
        self.assertIsNone(tools.get_opposite_solver(L))

    def test_pose_names_are_read_from_either_shape_of_stored_poses(self):
        self.cmds.getRigPoseSolver.return_value = json.dumps({"poses": [{"name": "a"}, {"name": "b"}]})   # the list itself: no TypeError
        self.assertEqual(tools.get_pose_names(L), ["a", "b"])
        self.cmds.getRigPoseSolver.return_value = report("c")
        self.assertEqual(tools.get_pose_names(L), ["c"])

    def test_a_free_pose_name_counts_up(self):
        self.cmds.getRigPoseSolver.return_value = report("pose", "pose1")
        self.assertEqual(tools.get_free_pose_name(L), "pose2")
        self.cmds.getRigPoseSolver.return_value = report()
        self.assertEqual(tools.get_free_pose_name(L), "pose")

    def test_add_pose_asks_for_a_name_and_adds_an_empty_slot(self):
        self.selection = [L]
        self.cmds.getRigPoseSolver.return_value = report()
        self.cmds.setRigPose.return_value = "wave"
        self.assertEqual(tools.add_pose_interactive(False, self.prompter("wave")), "wave")
        self.cmds.setRigPose.assert_called_once_with(L, pose="wave", capture=False)

    def test_capture_pose_offers_the_existing_poses_and_a_new_one(self):
        self.selection = [L]
        self.cmds.setRigPose.return_value = "wave"
        prompter = self.prompter("wave")
        tools.add_pose_interactive(True, prompter)
        self.assertEqual(prompter.asked[0].options, ("wave", tools.NEW_POSE))
        self.cmds.setRigPose.assert_called_once_with(L, pose="wave", capture=True)

    def test_capture_pose_with_a_new_pose_asks_for_its_name(self):
        self.selection = [L]
        self.cmds.setRigPose.return_value = "fresh"
        tools.add_pose_interactive(True, self.prompter(tools.NEW_POSE, "fresh"))
        self.cmds.setRigPose.assert_called_once_with(L, pose="fresh", capture=True)

    def test_a_cancelled_name_calls_no_command(self):
        self.selection = [L]
        self.assertIsNone(tools.add_pose_interactive(False, self.prompter(None)))
        self.assertIsNone(tools.rename_pose_interactive(self.prompter(None)))
        self.assertIsNone(tools.remove_pose_interactive(self.prompter(None)))
        self.cmds.setRigPose.assert_not_called()
        self.cmds.renameRigPose.assert_not_called()
        self.cmds.removeRigPose.assert_not_called()

    def test_rename_and_remove_pass_the_pose_and_the_new_name(self):
        self.selection = [L]
        self.cmds.renameRigPose.return_value = "raised"
        self.assertEqual(tools.rename_pose_interactive(self.prompter("wave", "raised")), "raised")
        self.cmds.renameRigPose.assert_called_once_with(L, pose="wave", name="raised")
        self.assertEqual(tools.remove_pose_interactive(self.prompter("wave")), "wave")
        self.cmds.removeRigPose.assert_called_once_with(L, pose="wave")

    def test_a_solver_without_poses_cannot_have_one_picked(self):
        self.selection = [L]
        self.cmds.getRigPoseSolver.return_value = report()
        with self.assertRaisesRegex(RuntimeError, "has no poses"):
            tools.remove_pose_interactive(self.prompter())

    def test_mirror_goes_to_the_opposite_solver_without_asking_which(self):
        self.selection = [L]
        self.cmds.mirrorRigSolverPose.return_value = "wave"
        prompter = self.prompter("wave")
        tools.mirror_pose_to_solver_interactive(prompter)
        self.cmds.mirrorRigSolverPose.assert_called_once_with(L, pose="wave", toSolver=R)
        self.assertEqual(len(prompter.asked), 1)

    def test_mirror_asks_for_the_target_when_the_names_do_not_pair(self):
        spine, other = "|hero:spineFix_00_M_CON", "|hero:chestFix_00_M_CON"
        self.scene["rigPoseSolver"] = [spine, other]
        self.selection = [spine]
        self.cmds.mirrorRigSolverPose.return_value = "wave"
        prompter = self.prompter("wave", "hero:chestFix_00_M_CON")
        tools.mirror_pose_to_solver_interactive(prompter)
        self.assertEqual(prompter.asked[1].options, ("hero:chestFix_00_M_CON",))
        self.cmds.mirrorRigSolverPose.assert_called_once_with(spine, pose="wave", toSolver="hero:chestFix_00_M_CON")

    def test_show_and_hide_use_the_selected_solvers_namespace_else_the_active_rigs(self):
        self.cmds.showRigPoseSolvers.return_value = ["a", "b"]
        self.selection = [L]
        self.assertEqual(tools.show_pose_solvers_interactive(), ["a", "b"])
        self.cmds.showRigPoseSolvers.assert_called_once_with(namespace="hero")
        self.selection = []
        tools.hide_pose_solvers_interactive()
        self.cmds.hideRigPoseSolvers.assert_called_once_with(namespace="hero")

    def test_show_needs_a_rig(self):
        with mock.patch.object(tools.bmaya.maya.activerig, "get_active_rig", side_effect=RuntimeError("none")):
            with self.assertRaisesRegex(RuntimeError, "No RigModules rig"):
                tools.show_pose_solvers_interactive()

    def test_save_passes_the_chosen_file_with_forward_slashes(self):
        self.selection = [L]
        self.cmds.saveRigSolverPoses.side_effect = lambda solver, file: file
        saved = tools.save_solver_poses_interactive(self.prompter("C:\\assets\\arm.rigposes.json"))
        self.assertEqual(saved, "C:/assets/arm.rigposes.json")
        self.cmds.saveRigSolverPoses.assert_called_once_with(L, file="C:/assets/arm.rigposes.json")

    def test_load_warns_when_the_ids_differ(self):
        self.selection = [L]
        self.cmds.loadRigSolverPoses.return_value = "idMismatch"
        with self.assertLogs("bmaya", level="WARNING") as logged:
            tools.load_solver_poses_interactive(self.prompter("C:/a.rigposes.json"))
        self.assertIn("idMismatch", logged.output[0])

    def test_print_remap_needs_a_remap_and_prints_the_channels(self):
        with self.assertRaisesRegex(RuntimeError, "No remap"):
            tools.print_remap_interactive(self.prompter())
        self.scene["rigRemap"] = ["|hero:lidRemap_00_M_CON"]
        self.cmds.getRigRemap.return_value = json.dumps([{"name": "blink"}])
        self.assertEqual(tools.print_remap_interactive(self.prompter()), [{"name": "blink"}])

    def test_create_pose_solvers_passes_the_template_file_only_for_a_template(self):
        entry = {"name": "armPose_00_L_CON"}
        self.cmds.createRigPoseSolvers.return_value = ["hero:armPose_00_L_CON"]
        bare = os.path.join(self.temp, "bare.json")
        template = os.path.join(self.temp, "template.json")
        with open(bare, "w", encoding="utf-8") as handle:
            json.dump([entry], handle)
        with open(template, "w", encoding="utf-8") as handle:
            json.dump({"poseSolvers": [entry]}, handle)
        tools.create_pose_solvers_interactive(self.prompter(bare))
        self.cmds.createRigPoseSolvers.assert_called_with(solvers=json.dumps([entry]), namespace="hero")
        tools.create_pose_solvers_interactive(self.prompter(template))
        self.cmds.createRigPoseSolvers.assert_called_with(solvers=json.dumps([entry]), namespace="hero",
                                                          templateFile=template.replace("\\", "/"))
        self.assertIsNone(tools.create_pose_solvers_interactive(self.prompter(None)))


    def test_create_pose_solvers_is_the_shared_call(self):
        self.cmds.createRigPoseSolvers.return_value = ["hero:a_00_M_CON"]
        entry = {"name": "a_00_M_CON"}
        self.assertEqual(bmaya.maya.posesolvers.create_pose_solvers([entry], "hero"), ["hero:a_00_M_CON"])
        self.cmds.createRigPoseSolvers.assert_called_with(solvers=json.dumps([entry]), namespace="hero")


class RigChoices(unittest.TestCase):
    """read_rig_choices over a stand-in for rigmodules.query: drivers are every candidate, controls and sockets, asked once
    per module; channels from every control. Targets are not read here."""

    def test_the_pickers_are_read_from_the_rig(self):
        import bmaya.core.posesolvers as core
        import bmaya.maya.posesolvers as glue

        def control(node, module, module_type):
            return mock.Mock(node=node, module=module, module_type=module_type, side="Left", usage="u")

        controls = [control("hero:armFk_00_L_CTRL", "hero:armFk_00_L_MOD", "FkChain"),
                    control("hero:armFk_01_L_CTRL", "hero:armFk_00_L_MOD", "FkChain"),
                    control("hero:spine_00_M_CTRL", "hero:spine_00_M_MOD", "TwoBoneIk")]
        candidates = {"hero:armFk_00_L_CTRL": ["spine_00_M_MOD.end", "spine_00_M_MOD.spine_00_M"],
                      "hero:spine_00_M_CTRL": ["armFk_00_L_MOD.start"]}
        query = mock.Mock()
        query.get_rigs.return_value = [mock.Mock(rig_root="hero:rigRoot")]
        query.get_rig_controls.return_value = controls
        query.get_constraint_candidates.side_effect = lambda node: [mock.Mock(id=i) for i in candidates[node]]
        channel = mock.Mock()
        channel.name = "rotateZ"
        query.get_channels.return_value = {"hero:armFk_00_L_CTRL": [channel]}
        with mock.patch.object(glue.rigmodules, "query", query):
            choices = glue.read_rig_choices("hero")
        self.assertEqual(query.get_constraint_candidates.call_count, 2)   # one control per module
        self.assertEqual(choices.sockets, ("armFk_00_L_MOD.start", "spine_00_M_MOD.end", "spine_00_M_MOD.spine_00_M"))   # a control is a driver too
        self.assertEqual(choices.targets, ())   # the targets are the session's (getRigPoseSolverCandidates), not the reader's
        self.assertEqual(choices.channels, ("armFk_00_L_CTRL.rotateZ",))
        query.get_rigs.return_value = []
        with mock.patch.object(glue.rigmodules, "query", query):
            self.assertEqual(glue.read_rig_choices("hero"), core.RigChoices())


class DeleteAndEditTools(unittest.TestCase):
    """delete_solver_interactive and edit_solver_interactive: the confirmation, the choices offered, and the command each sends."""

    NODE = "hero:armFix_00_L_CON"

    def setUp(self):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import fake_posesolver_commands
        import bmaya.core.posesolvers
        self.core = bmaya.core.posesolvers
        self.commands = fake_posesolver_commands.FakeCommands()
        self.commands.add_solver(self.NODE, drivers=["armFk_00_L_MOD.start"], targets=["deltoid_00_L_MOD.start"])
        self.session = bmaya.core.posesolvers.PoseSolverSession(self.commands, active_namespace=lambda: "hero",
                                                                rig_choices=lambda namespace: bmaya.core.posesolvers.RigChoices(
                                                                    sockets=("armFk_00_L_MOD.start", "spine_00_M_MOD.end", "spine_00_M_MOD.spine_00_M")))
        for patcher in (mock.patch.object(tools, "pick_solver", return_value=self.NODE), mock.patch.object(tools, "cmds", self.commands)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def prompter(self, *answers):
        return bmaya.core.prompts.ScriptedPrompter(answers)

    def test_delete_asks_first_and_then_deletes(self):
        prompter = self.prompter(True)
        self.assertEqual(tools.delete_solver_interactive(prompter), [self.NODE])
        self.assertEqual(prompter.asked[0].kind, "confirm")
        self.assertEqual(self.commands.called("deleteRigPoseSolver")[0][0], (self.NODE,))

    def test_declining_the_confirmation_deletes_nothing(self):
        self.assertIsNone(tools.delete_solver_interactive(self.prompter(False)))
        self.assertEqual(self.commands.called("deleteRigPoseSolver"), [])

    def test_adding_a_target_offers_the_free_plugs_and_sends_the_edit(self):
        prompter = self.prompter(tools.ADD_TARGET, "deltoidHelper_00_L_MOD.start")
        result = tools.edit_solver_interactive(prompter, self.session)
        self.assertEqual(prompter.asked[0].options, tools.EDIT_ACTIONS)
        self.assertNotIn("deltoid_00_L_MOD.start", prompter.asked[1].options)   # it is already a target
        self.assertEqual(self.commands.called("editRigPoseSolver")[0][1]["target"], ["deltoid_00_L_MOD.start", "deltoidHelper_00_L_MOD.start"])
        self.assertEqual(result.name, self.NODE)

    def test_a_target_a_driver_depends_on_is_not_offered(self):
        self.commands.downstream = {"deltoidHelper_00_L_MOD.start": ["armFk_00_L_MOD.start"]}
        prompter = self.prompter(tools.ADD_TARGET, "elbowHelper_00_L_MOD.start")
        tools.edit_solver_interactive(prompter, self.session)
        self.assertNotIn("deltoidHelper_00_L_MOD.start", prompter.asked[1].options)

    def test_adding_a_driver_offers_the_sockets_that_make_no_cycle(self):
        self.commands.downstream = {"deltoid_00_L_MOD.start": ["spine_00_M_MOD.end"]}
        prompter = self.prompter(tools.ADD_DRIVER, "spine_00_M_MOD.spine_00_M")
        tools.edit_solver_interactive(prompter, self.session)
        self.assertEqual(prompter.asked[1].options, ("spine_00_M_MOD.spine_00_M",))   # the driver it has, and the blocked one, are left out
        sent = json.loads(self.commands.called("editRigPoseSolver")[0][1]["drivers"])
        self.assertEqual([driver["source"] for driver in sent], ["armFk_00_L_MOD.start", "spine_00_M_MOD.spine_00_M"])

    def test_removing_the_only_driver_is_refused_before_the_command(self):
        with self.assertRaisesRegex(RuntimeError, "at least one driver"):
            tools.edit_solver_interactive(self.prompter(tools.REMOVE_DRIVER, "armFk_00_L_MOD.start"), self.session)
        self.assertEqual(self.commands.called("editRigPoseSolver"), [])

    def test_cancelling_a_choice_changes_nothing(self):
        self.assertIsNone(tools.edit_solver_interactive(self.prompter(None), self.session))
        self.assertIsNone(tools.edit_solver_interactive(self.prompter(tools.ADD_TARGET, None), self.session))
        self.assertEqual(self.commands.called("editRigPoseSolver"), [])


if __name__ == "__main__":
    unittest.main()
