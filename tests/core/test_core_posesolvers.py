"""bmaya.core.posesolvers in plain Python over a fake `cmds`: the solver list and namespaces, the parsed pose kinds, the
edits and the command each sends, one undo chunk per edit with the ghosts shown again inside it, Go to pose, save and
load, and the ghosts hidden on close. Whether the real commands accept these calls is not checked here: that needs the
RigModules plugin in Maya (see docs/pose-solvers.md).

Run with tests/core/run.bat, or: python -m unittest discover -s tests/core -p "test_core_*.py"
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bmaya.core.posesolvers as posesolvers  # noqa: E402
import fake_posesolver_commands  # noqa: E402
from fake_posesolver_commands import FakeCommands  # noqa: E402

LEFT, RIGHT, SPINE = "hero:shoulderFix_00_L_CON", "hero:shoulderFix_00_R_CON", "hero:spineFix_00_M_CON"


def scene(**kwargs):
    commands = FakeCommands()
    commands.add_solver(LEFT)
    commands.add_solver(RIGHT)
    commands.add_solver(SPINE, status="idMismatch")
    commands.add_solver("other:shoulderFix_00_L_CON")
    return commands, posesolvers.PoseSolverSession(commands, **kwargs)


class PoseFileMessage(unittest.TestCase):

    def test_a_pose_file_with_wrong_shaped_drivers_still_gets_its_message(self):
        data = {"poses": [{"name": "a", "drivers": 5, "fixups": ["x"]}, {"name": "b", "drivers": {"m_00_L_MOD.start": {}}}]}
        text = posesolvers.pose_file_message("a.rigposes.json", data)
        self.assertIn("m_00_L_MOD.start", text)


class Names(unittest.TestCase):

    def test_the_twin_name_of_a_solver_is_the_asset_twin_name_with_the_namespace(self):
        import bmaya.core.asset.posefiles
        for name in ("shoulderFix_00_L_CON", "shoulderFix_00_R_CON", "spineFix_00_M_CON"):
            twin = bmaya.core.asset.posefiles.twin_name(name)
            self.assertEqual(posesolvers.twin_name("|g|hero:" + name), f"hero:{twin}" if twin else None)

    def test_twin_swaps_the_side_token_and_keeps_the_namespace(self):
        self.assertEqual(posesolvers.twin_name(LEFT), RIGHT)
        self.assertEqual(posesolvers.twin_name(RIGHT), LEFT)
        self.assertEqual(posesolvers.twin_name("shoulderFix_00_R_CON"), "shoulderFix_00_L_CON")

    def test_a_center_solver_has_no_twin(self):
        self.assertIsNone(posesolvers.twin_name(SPINE))

    def test_format_values(self):
        self.assertEqual(posesolvers.format_values({"translate": [0, 0.4, 0], "rotate": [0, 10.0, 0]}), "translate 0, 0.4, 0  rotate 0, 10, 0")
        self.assertEqual(posesolvers.format_values(0.25), "0.25")


class Reading(unittest.TestCase):

    def test_poses_stored_as_the_list_itself_are_read_and_kept(self):
        poses = [{"name": "a", "drivers": {"d": 1.0}}]
        info = posesolvers.parse_solver(LEFT, json.dumps({"poses": poses}))
        self.assertEqual([pose.name for pose in info.poses], ["a"])
        self.assertEqual(info.stored_poses, tuple(poses))
        self.assertEqual(posesolvers.parse_solver(LEFT, json.dumps({"poses": {"version": 1, "poses": poses}})).stored_poses, tuple(poses))

    def test_a_malformed_pose_is_a_pose_solver_error(self):
        for bad in ([{"drivers": {}}], ["a"], [{"name": "a", "combo": 5}], [{"name": "a"}, None]):
            with self.assertRaises(posesolvers.PoseSolverError, msg=str(bad)):
                posesolvers.parse_solver(LEFT, json.dumps({"poses": {"poses": bad}}))
        with self.assertRaises(posesolvers.PoseSolverError):
            posesolvers.parse_solver(LEFT, json.dumps({"poses": {"poses": [{"name": "a"}]}, "weights": {"a": "heavy"}}))

    def test_a_solver_list_is_a_bare_list_or_a_templates_poseSolvers(self):
        entry = {"name": "armPose_00_L_CON"}
        self.assertEqual(posesolvers.solver_entries([entry], "f.json"), ([entry], False))
        self.assertEqual(posesolvers.solver_entries({"rigModules": [], "poseSolvers": [entry]}, "f.json"), ([entry], True))
        for bad in ({"rigModules": []}, [], ["x"], 5):
            with self.assertRaisesRegex(posesolvers.PoseSolverError, "neither"):
                posesolvers.solver_entries(bad, "f.json")

    def test_kinds_weights_and_status(self):
        commands = FakeCommands()
        solver = commands.add_solver(LEFT, status="idMismatch")
        solver.poses = [{"name": "raise", "drivers": {"d": {"rotate": [0, 0, 90]}}, "controlPose": {"c": {"rotateZ": 90}}},
                        {"name": "fwd", "drivers": {"d": 1.0}},
                        {"name": "both", "combo": ["raise", "fwd"], "fixups": {"t": {"translate": [0, 1, 0]}}},
                        {"name": "slot"}]
        solver.weights = {"raise": 0.5, "both": 0.25}
        info = posesolvers.PoseSolverSession(commands).solver
        self.assertEqual([(p.name, p.kind, p.weight) for p in info.poses],
                         [("raise", "base", 0.5), ("fwd", "base", 0.0), ("both", "combo", 0.25), ("slot", "undefined", 0.0)])
        self.assertEqual(info.pose("both").combo, ("raise", "fwd"))
        self.assertTrue(info.pose("raise").can_go_to)
        self.assertFalse(info.pose("fwd").can_go_to)
        self.assertEqual(info.base_poses, ("raise", "fwd"))
        self.assertEqual((info.mode, info.drivers, info.targets), ("matrix", ("armFk_00_L_MOD.start",), ("deltoid_00_L_MOD.start",)))
        self.assertTrue(info.has_problem)

    def test_ok_and_empty_status_are_healthy(self):
        for status in ("ok", ""):
            commands = FakeCommands()
            commands.add_solver(LEFT, status=status)
            self.assertFalse(posesolvers.PoseSolverSession(commands).solver.has_problem)

    def test_bad_json_is_a_solver_error(self):
        with self.assertRaises(posesolvers.PoseSolverError):
            posesolvers.parse_solver("x", "not json")

    def test_no_solvers(self):
        session = posesolvers.PoseSolverSession(FakeCommands())
        self.assertIsNone(session.solver)
        self.assertEqual(session.namespaces, [])
        with self.assertRaises(posesolvers.PoseSolverError):
            session.add_pose("raise")


class Namespaces(unittest.TestCase):

    def test_namespaces_are_those_with_solvers(self):
        commands, session = scene()
        self.assertEqual(session.namespaces, ["hero", "other"])

    def test_starts_in_the_active_rigs_namespace(self):
        commands, session = scene(active_namespace=lambda: "other")
        self.assertEqual(session.namespace, "other")
        self.assertEqual(session.solver.node, "other:shoulderFix_00_L_CON")

    def test_an_active_rig_with_no_solvers_falls_back_to_the_first_namespace(self):
        commands, session = scene(active_namespace=lambda: "nosolvers")
        self.assertEqual(session.namespace, "hero")
        self.assertEqual(session.solver.node, LEFT)    # sorted: the L solver is first

    def test_a_chosen_namespace_is_kept_until_the_active_rig_changes(self):
        active = ["hero"]
        commands, session = scene(active_namespace=lambda: active[0])
        session.select_namespace("other")
        active[0] = "hero"
        session.poll()
        self.assertEqual(session.namespace, "other")
        session.follow_active_rig()
        self.assertEqual(session.namespace, "hero")

    def test_selecting_a_solver_of_another_namespace_moves_and_pins_the_namespace(self):
        commands, session = scene(active_namespace=lambda: "hero")
        session.select_solver("other:shoulderFix_00_L_CON")
        self.assertEqual(session.namespace, "other")
        self.assertTrue(session.pinned)
        session.poll()   # the scan does not snap back to the active rig's namespace
        self.assertEqual(session.namespace, "other")
        self.assertEqual(session.solver.node, "other:shoulderFix_00_L_CON")

    def test_the_ghosts_follow_a_namespace_change(self):
        commands, session = scene()
        session.show_ghosts()
        session.select_namespace("other")
        self.assertEqual(commands.ghosts, ["other"])

    def test_the_root_namespace(self):
        commands = FakeCommands()
        commands.add_solver("shoulderFix_00_L_CON")
        commands.add_solver("shoulderFix_00_R_CON")
        session = posesolvers.PoseSolverSession(commands)
        self.assertEqual(session.namespace, "")
        self.assertEqual(session.twin(), "shoulderFix_00_R_CON")


class Editing(unittest.TestCase):

    def setUp(self):
        self.commands, self.session = scene()
        self.events = []
        self.session.changed.connect(lambda: self.events.append("changed"))

    def test_add_makes_an_undefined_slot_and_selects_it(self):
        self.assertEqual(self.session.add_pose("raise90"), "raise90")
        self.assertEqual(self.commands.called("setRigPose"), [((LEFT,), {"pose": "raise90", "capture": False, "combo": None, "fixups": None, "controlPose": None, "fromControls": False})])
        self.assertEqual(self.session.selected, ["raise90"])
        self.assertEqual(self.session.pose.kind, "undefined")
        self.assertEqual(self.events, ["changed"])

    def test_capture_sets_the_location_and_the_controls(self):
        self.session.add_pose("raise90")
        self.session.capture()
        self.assertEqual(self.commands.called("setRigPose")[-1][1]["capture"], True)
        self.assertEqual(self.session.pose.kind, "base")
        self.assertTrue(self.session.pose.can_go_to)

    def test_capture_reads_the_targets_own_controls(self):
        self.session.add_pose("a")
        self.session.capture("a")
        self.assertTrue(self.commands.called("setRigPose")[-1][1]["fromControls"])
        self.assertFalse(self.commands.called("setRigPose")[0][1]["fromControls"])   # an undefined slot captures nothing

    def test_capture_needs_no_ghost_shown(self):
        self.session.add_pose("a")
        self.session.capture("a")
        self.assertEqual(self.commands.called("showRigPoseSolvers"), [])
        self.assertFalse(self.session.ghosts_visible)

    def test_a_control_and_ghost_both_moved_says_how_to_fix_it(self):
        self.session.add_pose("a")
        self.commands.fail_with = "setRigPose: 'deltoid_00_L_MOD.start': both its control and its ghost are moved. Put one of them back first."
        with self.assertRaises(posesolvers.PoseSolverError) as caught:
            self.session.capture("a")
        text = str(caught.exception)
        self.assertIn("ghost", text)
        self.assertIn("Put one back", text)
        self.assertIn("both its control and its ghost are moved", text)   # RigModules' own words stay
        self.assertEqual(self.commands.chunks[-1], ("close",))   # the chunk is closed: nothing is left open

    def test_a_moved_control_that_cannot_return_says_to_unkey_or_unlock(self):
        self.session.add_pose("a")
        self.commands.fail_with = ("the control of 'deltoid_00_L_MOD.start' is moved on hero:deltoid_00_L_CTRL.translateY, "
                                   "which is locked, keyed or driven, so it cannot go back to rest after the capture")
        with self.assertRaises(posesolvers.PoseSolverError) as caught:
            self.session.capture("a")
        self.assertIn("Unkey or unlock", str(caught.exception))
        self.assertIn("translateY", str(caught.exception))

    def test_another_capture_error_passes_through_unchanged(self):
        self.session.add_pose("a")
        self.commands.fail_with = "something else"
        with self.assertRaisesRegex(RuntimeError, "^something else$"):
            self.session.capture("a")

    def test_capture_of_a_combo_names_its_parents_again(self):
        for name in ("a", "b"):
            self.session.add_pose(name)
            self.session.capture(name)
        self.session.add_pose("ab", combo=["a", "b"])
        self.session.capture("ab")
        self.assertEqual(self.commands.called("setRigPose")[-1][1]["combo"], ["a", "b"])

    def test_add_a_combo_captures_with_its_parents(self):
        for name in ("a", "b"):
            self.session.add_pose(name)
            self.session.capture(name)
        self.session.add_pose("ab", combo=["a", "b"])
        flags = self.commands.called("setRigPose")[-1][1]
        self.assertEqual((flags["capture"], flags["combo"], flags["fromControls"]), (True, ["a", "b"], True))
        self.assertEqual(self.session.pose.kind, "combo")

    def test_combo_rules_are_checked_before_any_command(self):
        for name in ("a", "b", "c"):
            self.session.add_pose(name)
            self.session.capture(name)
        self.session.add_pose("slot")
        before = len(self.commands.calls)
        for combo in (["a"], ["a", "a"], ["a", "slot"], ["a", "nope"], ["a", "b", "c", "a", "b"]):
            with self.assertRaises(posesolvers.PoseSolverError, msg=combo):
                self.session.add_pose("bad", combo=combo)
        self.assertEqual(len(self.commands.calls), before)

    def test_a_combo_of_a_combo_is_refused(self):
        for name in ("a", "b"):
            self.session.add_pose(name)
            self.session.capture(name)
        self.session.add_pose("ab", combo=["a", "b"])
        with self.assertRaises(posesolvers.PoseSolverError):
            self.session.add_pose("abc", combo=["a", "ab"])

    def test_names_are_checked(self):
        self.session.add_pose("raise90")
        for bad in ("raise90", "  ", ""):
            with self.assertRaises(posesolvers.PoseSolverError):
                self.session.add_pose(bad)
        self.assertEqual(len(self.commands.called("setRigPose")), 1)

    def test_a_name_is_stripped(self):
        self.assertEqual(self.session.add_pose("  raise90 "), "raise90")

    def test_remove(self):
        self.session.add_pose("a")
        self.session.remove_pose("a")
        self.assertEqual(self.commands.called("removeRigPose"), [((LEFT,), {"pose": "a"})])
        self.assertEqual(self.session.solver.poses, ())
        self.assertEqual(self.session.selected, [])

    def test_a_parent_of_a_combo_is_refused_before_the_command(self):
        for name in ("a", "b"):
            self.session.add_pose(name)
            self.session.capture(name)
        self.session.add_pose("ab", combo=["a", "b"])
        with self.assertRaises(posesolvers.PoseSolverError):
            self.session.remove_pose("a")
        self.assertEqual(self.commands.called("removeRigPose"), [])

    def test_remove_several_takes_combos_first_in_one_chunk(self):
        for name in ("a", "b"):
            self.session.add_pose(name)
            self.session.capture(name)
        self.session.add_pose("ab", combo=["a", "b"])
        self.commands.chunks.clear()
        self.assertEqual(self.session.remove_poses(["a", "b", "ab"]), ["ab", "a", "b"])
        self.assertEqual([flags["pose"] for _, flags in self.commands.called("removeRigPose")], ["ab", "a", "b"])
        self.assertEqual(self.commands.chunks, [("open", "Remove poses"), ("close",)])

    def test_removing_a_parent_but_not_its_combo_is_refused(self):
        for name in ("a", "b"):
            self.session.add_pose(name)
            self.session.capture(name)
        self.session.add_pose("ab", combo=["a", "b"])
        with self.assertRaises(posesolvers.PoseSolverError):
            self.session.remove_poses(["a", "b"])

    def test_rename_follows_the_pose_and_its_combos(self):
        for name in ("a", "b"):
            self.session.add_pose(name)
            self.session.capture(name)
        self.session.add_pose("ab", combo=["a", "b"])
        self.assertEqual(self.session.rename_pose("armUp", "a"), "armUp")
        self.assertEqual(self.session.selected, ["armUp"])
        self.assertEqual(self.session.solver.pose("ab").combo, ("armUp", "b"))

    def test_rename_to_a_taken_name_or_the_same_name_sends_nothing(self):
        self.session.add_pose("a")
        self.session.add_pose("b")
        with self.assertRaises(posesolvers.PoseSolverError):
            self.session.rename_pose("b", "a")
        self.assertEqual(self.session.rename_pose("a", "a"), "a")
        self.assertEqual(self.commands.called("renameRigPose"), [])

    def test_mirror_goes_to_the_twin(self):
        self.session.add_pose("a")
        self.session.capture("a")
        self.assertEqual(self.session.twin(), RIGHT)
        self.assertEqual(self.session.mirror_pose("a"), RIGHT)
        self.assertEqual(self.commands.called("mirrorRigSolverPose"), [((LEFT,), {"pose": "a", "toSolver": RIGHT})])
        self.assertEqual([p["name"] for p in self.commands.solvers[RIGHT].poses], ["a"])

    def test_mirror_without_a_twin_in_the_scene_is_refused(self):
        self.session.select_solver(SPINE)
        self.session.add_pose("a")
        with self.assertRaises(posesolvers.PoseSolverError):
            self.session.mirror_pose("a")
        self.session.select_solver("other:shoulderFix_00_L_CON")
        self.assertIsNone(self.session.twin())    # other:..._R_ is not in the scene

    def test_a_command_error_propagates_closes_the_chunk_and_changes_nothing(self):
        self.commands.fail_with = "boom"
        self.commands.chunks.clear()
        with self.assertRaisesRegex(RuntimeError, "boom"):
            self.session.add_pose("a")
        self.assertEqual(self.commands.chunks, [("open", "Add pose"), ("close",)])
        self.assertEqual(self.session.solver.poses, ())
        self.assertEqual(self.events, [])

    def test_a_ghost_that_cannot_be_shown_again_still_rescans_and_emits_then_reports(self):
        self.session.show_ghosts()
        self.events.clear()

        def refuse(namespace=None):
            raise RuntimeError("showRigPoseSolvers failed")

        self.commands.showRigPoseSolvers = refuse
        self.commands.chunks.clear()
        with self.assertRaisesRegex(RuntimeError, "showRigPoseSolvers failed"):
            self.session.add_pose("a")
        self.assertEqual(self.commands.chunks, [("open", "Add pose"), ("close",)])
        self.assertEqual(self.events, ["changed"])
        self.assertEqual(self.session.selected, ["a"])    # the pose was added: the window shows it
        self.assertIsNotNone(self.session.solver.pose("a"))

    def test_no_pose_selected_for_capture(self):
        with self.assertRaises(posesolvers.PoseSolverError):
            self.session.capture()


class Undo(unittest.TestCase):

    def test_an_edit_is_one_chunk_with_the_ghosts_shown_inside_it(self):
        commands, session = scene()
        session.show_ghosts()
        commands.calls.clear()
        commands.chunks.clear()
        session.add_pose("a")
        names = [call[0] for call in commands.calls]
        self.assertEqual(names, ["setRigPose", "showRigPoseSolvers"])
        self.assertEqual(commands.chunks, [("open", "Add pose"), ("close",)])

    def test_with_the_ghosts_hidden_an_edit_does_not_show_them(self):
        commands, session = scene()
        session.add_pose("a")
        self.assertEqual(commands.called("showRigPoseSolvers"), [])

    def test_save_is_not_undoable_and_makes_no_chunk(self):
        commands, session = scene()
        commands.chunks.clear()
        self.assertEqual(session.save("C:\\a\\poses\\x.rigposes.json"), "C:/a/poses/x.rigposes.json")
        self.assertEqual(commands.chunks, [])
        self.assertEqual(commands.called("saveRigSolverPoses"), [((LEFT,), {"file": "C:/a/poses/x.rigposes.json"})])

    def test_load_is_one_chunk_and_returns_the_result(self):
        commands, session = scene()
        commands.chunks.clear()
        self.assertEqual(session.load("C:/a/x.rigposes.json"), "ok")
        self.assertEqual(session.load("C:/a/other.rigposes.json"), "idMismatch")
        self.assertEqual(commands.chunks[:2], [("open", "Load poses"), ("close",)])

    def test_an_undo_outside_the_window_is_picked_up_by_poll(self):
        commands, session = scene()
        session.add_pose("a")
        commands.solvers[LEFT].poses = []      # what Ctrl + Z does
        events = []
        session.changed.connect(lambda: events.append("changed"))
        session.poll()
        self.assertEqual(events, ["changed"])
        self.assertEqual(session.solver.poses, ())
        self.assertEqual(session.selected, [])


class Polling(unittest.TestCase):

    def test_a_weight_change_emits_only_weights_changed(self):
        commands, session = scene()
        session.add_pose("a")
        session.capture("a")
        events = []
        session.changed.connect(lambda: events.append("changed"))
        session.weights_changed.connect(lambda: events.append("weights"))
        session.poll()
        self.assertEqual(events, [])
        commands.solvers[LEFT].weights["a"] = 0.4
        session.poll()
        self.assertEqual(events, ["weights"])
        self.assertEqual(session.solver.pose("a").weight, 0.4)

    def test_a_deleted_solver_is_dropped(self):
        commands, session = scene()
        del commands.solvers[LEFT]
        session.poll()
        self.assertEqual(session.solver.node, RIGHT)
        commands.solvers.clear()
        session.poll()
        self.assertIsNone(session.solver)

    def test_the_selected_solver_stays_selected(self):
        commands, session = scene()
        session.select_solver(RIGHT)
        session.poll()
        self.assertEqual(session.solver.node, RIGHT)

    def test_solver_infos_lists_the_namespace_and_skips_an_unreadable_solver(self):
        commands, session = scene()
        self.assertEqual([info.node for info in session.solver_infos()], [LEFT, RIGHT, SPINE])
        original = commands.getRigPoseSolver
        commands.getRigPoseSolver = lambda node: (_ for _ in ()).throw(RuntimeError("gone")) if node == SPINE else original(node)
        self.assertEqual([info.node for info in session.solver_infos()], [LEFT, RIGHT])


class GoToPose(unittest.TestCase):

    def setUp(self):
        self.commands, self.session = scene()
        self.session.add_pose("a")
        self.session.capture("a")

    def test_writes_the_stored_channels_under_the_namespace_in_one_chunk(self):
        self.commands.attrs["hero:armFk_00_L_CTRL.rotateZ"] = 0
        self.commands.chunks.clear()
        self.assertEqual(self.session.go_to_pose(), 1)
        self.assertEqual(self.commands.attrs["hero:armFk_00_L_CTRL.rotateZ"], 90)
        self.assertEqual(self.commands.chunks, [("open", "Go to pose"), ("close",)])

    def test_a_locked_channel_is_skipped_and_counted(self):
        self.commands.attrs["hero:armFk_00_L_CTRL.rotateZ"] = 0
        self.commands.attrs["hero:armFk_00_L_CTRL.rotateY"] = 0
        self.session.solver.poses[0].control_pose["armFk_00_L_CTRL"]["rotateY"] = 5
        self.commands.locked.add("hero:armFk_00_L_CTRL.rotateY")
        self.assertEqual(self.session.go_to_pose(), 1)
        self.assertEqual(self.session.skipped_plugs, 1)
        self.assertEqual(self.commands.attrs["hero:armFk_00_L_CTRL.rotateZ"], 90)
        self.assertEqual(self.commands.chunks[-1], ("close",))

    def test_all_channels_locked_is_an_error_and_the_chunk_is_closed(self):
        self.commands.attrs["hero:armFk_00_L_CTRL.rotateZ"] = 0
        self.commands.locked.add("hero:armFk_00_L_CTRL.rotateZ")
        self.commands.chunks.clear()
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "locked or driven"):
            self.session.go_to_pose()
        self.assertEqual(self.commands.chunks, [("open", "Go to pose"), ("close",)])

    def test_missing_controls_are_an_error_and_nothing_is_set(self):
        with self.assertRaises(posesolvers.PoseSolverError):
            self.session.go_to_pose()
        self.assertEqual(self.commands.called("setAttr"), [])

    def test_a_pose_with_no_stored_controls_is_refused(self):
        self.session.add_pose("slot")
        with self.assertRaises(posesolvers.PoseSolverError):
            self.session.go_to_pose("slot")


class Ghosts(unittest.TestCase):

    def test_show_hide_and_close(self):
        commands, session = scene()
        self.assertFalse(session.ghosts_visible)
        self.assertEqual(session.show_ghosts(), ["hero:ghost"])
        self.assertTrue(session.ghosts_visible)
        self.assertEqual(commands.ghosts, ["hero"])
        session.hide_ghosts()
        self.assertEqual(commands.ghosts, [])
        session.show_ghosts()
        session.close()
        self.assertEqual(commands.ghosts, [])
        self.assertFalse(session.ghosts_visible)

    def test_close_without_ghosts_calls_nothing(self):
        commands, session = scene()
        session.close()
        self.assertEqual(commands.called("hideRigPoseSolvers"), [])

    def test_show_with_no_solvers_is_refused(self):
        with self.assertRaises(posesolvers.PoseSolverError):
            posesolvers.PoseSolverSession(FakeCommands()).show_ghosts()


class NewSolverEntry(unittest.TestCase):
    """The entry a New Solver makes and the checks that refuse a bad one before any command is sent."""

    D = posesolvers.DriverSpec

    def build(self, name="shoulderFix_00_L_CON", mode="matrix", drivers=None, targets=("deltoidHelper_00_L_MOD.start",), **kwargs):
        drivers = [self.D("armFk_00_L_MOD.start", "spine_00_M_MOD.end")] if drivers is None else drivers
        return posesolvers.build_solver_entry(name, mode, drivers, targets, **kwargs)

    def test_a_matrix_entry_is_the_templates_example_and_leaves_the_default_mode_out(self):
        self.assertEqual(self.build(), {"name": "shoulderFix_00_L_CON",
                                        "drivers": [{"source": "armFk_00_L_MOD.start", "space": "spine_00_M_MOD.end"}],
                                        "targets": ["deltoidHelper_00_L_MOD.start"]})

    def test_a_float_entry_names_its_mode_and_drivers_are_channels(self):
        entry = self.build(mode="float", drivers=[self.D("armFk_00_L_CTRL.rotateZ")])
        self.assertEqual(entry, {"name": "shoulderFix_00_L_CON", "mode": "float", "drivers": [{"source": "armFk_00_L_CTRL.rotateZ"}],
                                 "targets": ["deltoidHelper_00_L_MOD.start"]})

    def test_a_namespace_on_an_id_is_dropped_and_an_empty_space_is_left_out(self):
        entry = self.build(drivers=[self.D("hero:armFk_00_L_MOD.start", " ")], targets=["hero:deltoidHelper_00_L_MOD.start"])
        self.assertEqual(entry["drivers"], [{"source": "armFk_00_L_MOD.start"}])
        self.assertEqual(entry["targets"], ["deltoidHelper_00_L_MOD.start"])

    def test_the_entry_text_is_json_that_reads_back(self):
        entry = self.build()
        self.assertEqual(json.loads(posesolvers.entry_text(entry)), entry)

    def test_names_follow_the_naming_convention(self):
        for good in ("a_00_M_CON", "shoulderFix_00_L_CON", "spine1_07_R_CON", "x_100_M_CON"):
            self.assertEqual(posesolvers.validate_solver_name(f" {good} "), good)
        for bad in ("", "Shoulder_00_L_CON", "shoulder_0_L_CON", "shoulder_000_L_CON", "shoulder_00_X_CON", "shoulder_00_L_MOD",
                    "shoulder_fix_00_L_CON", "shoulder_00_L", "1shoulder_00_L_CON", "shoulderFix_00_L_CON_"):
            with self.assertRaises(posesolvers.PoseSolverError, msg=bad):
                posesolvers.validate_solver_name(bad)

    def test_a_taken_name_is_refused(self):
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "already"):
            self.build(taken_names=["shoulderFix_00_L_CON"])

    def test_the_default_name_is_valid_and_counts_past_taken_ones(self):
        self.assertEqual(posesolvers.default_solver_name(), "poseFix_00_M_CON")
        self.assertEqual(posesolvers.default_solver_name(["poseFix_00_M_CON", "poseFix_01_M_CON"]), "poseFix_02_M_CON")
        posesolvers.validate_solver_name(posesolvers.default_solver_name())

    def test_a_name_is_suggested_from_the_first_target(self):
        name = posesolvers.suggest_solver_name("deltoidHelper_00_L_MOD.start")
        self.assertEqual(name, "deltoidHelperFix_00_L_CON")
        posesolvers.validate_solver_name(name)
        self.assertEqual(posesolvers.suggest_solver_name("nonsense"), "poseFix_00_M_CON")
        self.assertEqual(posesolvers.suggest_solver_name("a_00_L_MOD.start", ["aFix_00_L_CON"]), "aFix_01_L_CON")

    def test_a_bad_mode_and_missing_drivers_or_targets_are_refused(self):
        with self.assertRaises(posesolvers.PoseSolverError):
            self.build(mode="rbf")
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "driver"):
            self.build(drivers=[])
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "target"):
            self.build(targets=[])

    def test_ids_must_have_the_shape_the_template_reads(self):
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "socket"):
            self.build(drivers=[self.D("armFk.start")])
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "space"):
            self.build(drivers=[self.D("armFk_00_L_MOD.start", "spine")])
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "child plug"):
            self.build(targets=["deltoidHelper_00_L_MOD"])
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "channel"):
            self.build(mode="float", drivers=[self.D("armFk_00_L_MOD.start")])

    def test_a_float_driver_has_no_space(self):
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "space"):
            self.build(mode="float", drivers=[self.D("armFk_00_L_CTRL.rotateZ", "spine_00_M_MOD.end")])

    def test_a_module_cannot_drive_its_own_child_plug(self):
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "own child plug"):
            self.build(drivers=[self.D("deltoidHelper_00_L_MOD.end")])

    def test_repeats_and_plugs_another_solver_has_are_refused(self):
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "twice"):
            self.build(targets=["a_00_L_MOD.start", "a_00_L_MOD.start"])
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "twice"):
            self.build(drivers=[self.D("armFk_00_L_MOD.start"), self.D("armFk_00_L_MOD.start", "spine_00_M_MOD.end")])
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "another solver"):
            self.build(taken_targets=["deltoidHelper_00_L_MOD.start"])

    def test_candidates_are_read_from_the_json(self):
        text = json.dumps({"targets": [{"id": "a_00_L_MOD.start", "control": "hero:a_00_L_CTRL", "solver": "s_00_L_CON", "loopsWith": ["x_00_M_MOD.end"]},
                                       {"id": "b_00_L_MOD.start", "control": "hero:b_00_L_CTRL", "solver": "", "loopsWith": []}],
                           "drivers": ["c_00_M_MOD.end"]})
        targets, drivers = posesolvers.parse_candidates(text)
        self.assertEqual(targets[0], posesolvers.TargetCandidate("a_00_L_MOD.start", "hero:a_00_L_CTRL", "s_00_L_CON", ("x_00_M_MOD.end",)))
        self.assertEqual((targets[1].solver, targets[1].loops_with, drivers), ("", (), ("c_00_M_MOD.end",)))
        self.assertIsNone(posesolvers.parse_candidates('{"targets": []}')[1])   # no target asked: no drivers key
        for bad in ("nope", "[]", '{"targets": [{}]}'):
            with self.assertRaises(posesolvers.PoseSolverError):
                posesolvers.parse_candidates(bad)

    def test_choices_split_free_and_taken_plugs(self):
        choices = posesolvers.RigChoices(targets=(posesolvers.TargetCandidate("a.start"), posesolvers.TargetCandidate("b.start", solver="hero:s_00_L_CON")))
        self.assertEqual((choices.child_plugs, choices.free_plugs, choices.taken_plugs), (("a.start", "b.start"), ("a.start",), {"b.start": "hero:s_00_L_CON"}))


class Candidates(unittest.TestCase):
    """getRigPoseSolverCandidates: the pickers' targets and drivers, the cycle and no-control refusals, selecting the controls."""

    DRIVER = [posesolvers.DriverSpec("armFk_00_L_MOD.start")]

    def setUp(self):
        self.commands, self.session = scene(active_namespace=lambda: "hero")

    def test_choices_ask_the_rig_for_its_targets_and_mark_the_taken_ones(self):
        choices = self.session.choices("hero")
        self.assertEqual(self.commands.called("getRigPoseSolverCandidates")[0][1]["namespace"], "hero")
        self.assertIn("deltoidHelper_00_L_MOD.start", choices.free_plugs)
        self.assertEqual(choices.taken_plugs["deltoid_00_L_MOD.start"], "shoulderFix_00_L_CON")   # a solver has it already
        self.assertNotIn("deltoid_00_L_MOD.start", choices.free_plugs)
        self.assertEqual(choices.targets[0].control, "hero:a_00_L_CTRL")

    def test_a_plug_with_no_control_is_not_offered(self):
        self.commands.plugs = ["deltoidHelper_00_L_MOD.start"]
        self.assertNotIn("elbowHelper_00_L_MOD.start", self.session.choices("hero").child_plugs)

    def test_choices_survive_a_query_that_fails(self):
        self.commands.candidates_fail = "no such command"
        self.assertEqual(self.session.choices("hero").targets, ())

    def test_drivers_that_would_make_a_cycle_are_left_out(self):
        self.commands.downstream = {"deltoidHelper_00_L_MOD.start": ["spine_00_M_MOD.end"]}
        self.assertEqual(self.session.driver_candidates(["deltoidHelper_00_L_MOD.start"]), ("armFk_00_L_MOD.start", "spine_00_M_MOD.spine_00_M"))
        self.assertEqual(self.commands.called("getRigPoseSolverCandidates")[-1][1]["target"], ["deltoidHelper_00_L_MOD.start"])
        self.assertIsNone(self.session.driver_candidates([]))   # no target: no filter, no call
        self.commands.candidates_fail = "x"
        self.assertIsNone(self.session.driver_candidates(["deltoidHelper_00_L_MOD.start"]))

    def test_a_cycle_is_refused_before_anything_is_created(self):
        self.commands.downstream = {"deltoidHelper_00_L_MOD.start": ["armFk_00_L_MOD.start"]}
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "dependency cycle"):
            self.session.create_solver("deltoidFix_00_L_CON", "matrix", self.DRIVER, ["deltoidHelper_00_L_MOD.start"])
        self.assertEqual(self.commands.called("createRigPoseSolvers"), [])
        self.assertEqual(self.commands.called("getRigPoseSolverCandidates")[-1][1]["driver"], ["armFk_00_L_MOD.start"])
        report = self.session.check_entry("deltoidFix_00_L_CON", "matrix", self.DRIVER, ["deltoidHelper_00_L_MOD.start"])
        self.assertFalse(report.ok)
        self.assertIn("dependency cycle", report.text)

    def test_a_target_with_no_control_is_refused_before_anything_is_created(self):
        self.commands.plugs = []
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "no control"):
            self.session.create_solver("deltoidFix_00_L_CON", "matrix", self.DRIVER, ["deltoidHelper_00_L_MOD.start"])
        self.assertEqual(self.commands.called("createRigPoseSolvers"), [])

    def test_a_float_solver_asks_with_its_channels_and_the_float_mode(self):
        self.session.create_solver("deltoidFix_00_L_CON", "float", [posesolvers.DriverSpec("armFk_00_L_CTRL.rotateZ")],
                                   ["deltoidHelper_00_L_MOD.start"])
        flags = self.commands.called("getRigPoseSolverCandidates")[-1][1]
        self.assertEqual((flags["driver"], flags["mode"]), (["armFk_00_L_CTRL.rotateZ"], "float"))

    def test_a_matrix_drivers_space_is_asked_about_too(self):
        self.session.create_solver("deltoidFix_00_L_CON", "matrix", [posesolvers.DriverSpec("armFk_00_L_MOD.start", "spine_00_M_MOD.end")],
                                   ["deltoidHelper_00_L_MOD.start"])
        self.assertEqual(self.commands.called("getRigPoseSolverCandidates")[-1][1]["space"], ["spine_00_M_MOD.end"])

    def test_a_space_that_would_make_a_cycle_is_refused_with_the_plugins_reason(self):
        self.commands.downstream = {"deltoidHelper_00_L_MOD.start": ["spine_00_M_MOD.end"]}
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "driver spine_00_M_MOD.end depends on deltoidHelper_00_L_MOD.start"):
            self.session.create_solver("deltoidFix_00_L_CON", "matrix", [posesolvers.DriverSpec("armFk_00_L_MOD.start", "spine_00_M_MOD.end")],
                                       ["deltoidHelper_00_L_MOD.start"])
        self.assertEqual(self.commands.called("createRigPoseSolvers"), [])

    def test_blocked_drivers_come_with_their_reasons(self):
        self.commands.downstream = {"deltoidHelper_00_L_MOD.start": ["spine_00_M_MOD.end"]}
        self.assertEqual(self.session.blocked_drivers(["deltoidHelper_00_L_MOD.start"]),
                         {"spine_00_M_MOD.end": fake_posesolver_commands.reason("spine_00_M_MOD.end", "deltoidHelper_00_L_MOD.start")})
        self.assertEqual(self.session.blocked_drivers([]), {})
        self.commands.candidates_fail = "x"
        self.assertEqual(self.session.blocked_drivers(["deltoidHelper_00_L_MOD.start"]), {})

    def test_a_query_that_fails_leaves_the_decision_to_create(self):
        self.commands.candidates_fail = "no such command"
        node = self.session.create_solver("deltoidFix_00_L_CON", "matrix", self.DRIVER, ["deltoidHelper_00_L_MOD.start"])
        self.assertTrue(node.node.endswith("deltoidFix_00_L_CON"))

    def test_the_controls_of_the_selected_solver_are_selected(self):
        self.session.select_solver(LEFT)
        self.assertEqual(self.session.select_target_controls(), ["hero:deltoid_00_L_CTRL"])
        self.assertEqual(self.commands.selection, ["hero:deltoid_00_L_CTRL"])
        self.assertEqual(self.commands.called("select")[-1][1], {"replace": True})

    def test_selecting_controls_with_none_found_is_an_error(self):
        self.session.select_solver(LEFT)
        self.commands.plugs = []
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "no target with a control"):
            self.session.select_target_controls()
        self.assertEqual(self.commands.selection, [])


class NewSolverSession(unittest.TestCase):
    ENTRY = dict(name="deltoidFix_00_L_CON", mode="matrix", drivers=[posesolvers.DriverSpec("armFk_00_L_MOD.start")],
                 targets=["deltoidHelper_00_L_MOD.start"])

    def test_an_empty_scene_makes_a_solver_on_the_active_rig_and_selects_it(self):
        commands = FakeCommands()
        session = posesolvers.PoseSolverSession(commands, active_namespace=lambda: "hero")
        self.assertIsNone(session.solver)
        changes = []
        session.changed.connect(lambda: changes.append(1))
        created = session.create_solver(**self.ENTRY)
        self.assertEqual(created.node, "hero:deltoidFix_00_L_CON")
        self.assertEqual(session.solver.node, created.node)
        self.assertEqual(session.namespace, "hero")
        self.assertTrue(changes)
        (_, flags), = commands.called("createRigPoseSolvers")
        self.assertEqual(flags["namespace"], "hero")
        self.assertEqual(json.loads(flags["solvers"]), [created.entry])
        self.assertIsNone(flags["templateFile"])
        self.assertEqual(session.created, created)

    def test_it_is_one_undo_chunk_and_redraws_the_ghosts_when_they_show(self):
        commands = FakeCommands()
        commands.add_solver(LEFT)
        session = posesolvers.PoseSolverSession(commands, active_namespace=lambda: "hero")
        session.show_ghosts()
        commands.calls.clear()
        commands.chunks.clear()
        session.create_solver(**self.ENTRY)
        self.assertEqual(commands.chunks, [("open", "New solver"), ("close",)])
        self.assertEqual([call for call, _, _ in commands.calls],
                         ["getRigPoseSolverCandidates", "createRigPoseSolvers", "showRigPoseSolvers"])   # the read is before the chunk

    def test_a_shared_create_function_is_used_when_given(self):
        commands = FakeCommands()
        seen = []

        def create(solvers, namespace):
            seen.append((solvers, namespace))
            return commands.createRigPoseSolvers(solvers=json.dumps(solvers), namespace=namespace)

        session = posesolvers.PoseSolverSession(commands, active_namespace=lambda: "hero", create_solvers=create)
        session.create_solver(**self.ENTRY)
        self.assertEqual(seen[0][1], "hero")
        self.assertEqual(seen[0][0][0]["name"], "deltoidFix_00_L_CON")

    def test_a_bad_entry_sends_nothing(self):
        commands = FakeCommands()
        session = posesolvers.PoseSolverSession(commands, active_namespace=lambda: "hero")
        with self.assertRaises(posesolvers.PoseSolverError):
            session.create_solver(**{**self.ENTRY, "name": "bad"})
        self.assertEqual(commands.called("createRigPoseSolvers"), [])

    def test_no_rig_is_refused(self):
        session = posesolvers.PoseSolverSession(FakeCommands())
        self.assertIsNone(session.create_namespace())
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "no RigModules rig"):
            session.create_solver(**self.ENTRY)

    def test_the_rigs_taken_names_and_targets_are_checked_but_another_rigs_are_not(self):
        commands, session = scene(active_namespace=lambda: "hero")
        self.assertIn("shoulderFix_00_L_CON", session.taken_names())
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "already"):
            session.create_solver(**{**self.ENTRY, "name": "shoulderFix_00_L_CON"})
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "another solver"):
            session.create_solver(**{**self.ENTRY, "targets": ["deltoid_00_L_MOD.start"]})
        commands.add_solver("other2:thing_00_M_CON", targets=["deltoidHelper_00_L_MOD.start"])
        session.refresh()
        session.create_solver(**self.ENTRY)   # the other rig has that plug: it is not this rig's

    def test_a_picked_namespace_is_where_it_goes(self):
        commands, session = scene(active_namespace=lambda: "hero")
        session.select_namespace("other")
        self.assertEqual(session.create_namespace(), "other")

    def test_the_created_note_goes_when_the_solver_does(self):
        commands = FakeCommands()
        session = posesolvers.PoseSolverSession(commands, active_namespace=lambda: "hero")
        created = session.create_solver(**self.ENTRY)
        del commands.solvers[created.node]   # an undo
        session.poll()
        self.assertIsNone(session.created)

    def test_the_pickers_come_from_the_injected_reader(self):
        choices = posesolvers.RigChoices(sockets=("a_00_L_MOD.start",))
        session = posesolvers.PoseSolverSession(FakeCommands(), rig_choices=lambda namespace: choices)
        self.assertEqual(session.rig_choices("hero"), choices)


class Round2(unittest.TestCase):
    """Zero, the reports, creating from a file and the weight rounding."""

    def test_a_capture_at_rest_says_which_drivers_to_move(self):
        commands, session = scene()
        session.add_pose("a")
        commands.fail_with = "setRigPose: pose 'a' is at rest, so it would change nothing and the solve has no answer"
        with self.assertRaises(posesolvers.PoseSolverError) as caught:
            session.capture("a")
        self.assertIn("armFk_00_L_MOD.start", str(caught.exception))
        self.assertIn("at rest", str(caught.exception))
        self.assertIn(("close",), commands.chunks[-1:])   # the undo chunk was closed

    def test_shown_ghosts_are_drawn_as_a_half_opaque_pivot(self):
        commands, session = scene()
        commands.ghost_names = ["deltoidStartFixup_00_L_CON"]
        session.show_ghosts()
        ghost = "hero:deltoidStartFixup_00_L_CON_ghost"
        self.assertEqual((commands.attrs[ghost + ".shapeType"], commands.attrs[ghost + ".wireframeAlpha"], commands.attrs[ghost + ".filled"]), (2, 0.5, False))
        commands.calls.clear()
        session.show_ghosts()
        self.assertEqual(commands.called("setAttr"), [])   # already styled: left alone, so a change of the user's stays

    def test_ghost_styling_follows_an_edit_and_never_fails_it(self):
        commands, session = scene()
        commands.ghost_names = ["g"]
        session.show_ghosts()
        commands.attrs["hero:g_ghost.shapeType"] = 1   # the user changed it
        session.add_pose("a")
        self.assertEqual(commands.attrs["hero:g_ghost.shapeType"], 2)
        commands.getAttr = lambda plug: (_ for _ in ()).throw(RuntimeError("gone"))
        session.add_pose("b")   # an unreadable ghost does not undo the edit
        self.assertIsNotNone(session.solver.pose("b"))

    def test_zero_goes_to_the_injected_rig_in_the_create_namespace(self):
        zeroed = []
        commands, session = scene(active_namespace=lambda: "hero", zero_rig=lambda namespace: zeroed.append(namespace) or 3)
        self.assertEqual(session.zero(), 3)
        self.assertEqual(zeroed, ["hero"])

    def test_zero_needs_a_way_and_a_rig(self):
        commands, session = scene(active_namespace=lambda: "hero")
        with self.assertRaises(posesolvers.PoseSolverError):
            session.zero()
        empty = posesolvers.PoseSolverSession(FakeCommands(), zero_rig=lambda namespace: 0)
        with self.assertRaises(posesolvers.PoseSolverError):
            empty.zero()

    def test_report_names_mode_drivers_targets_status_and_weights(self):
        commands, session = scene()
        session.add_pose("a")
        session.capture("a")
        self.assertEqual(session.report(), "shoulderFix_00_L_CON: mode matrix, drivers ['armFk_00_L_MOD.start'], "
                                           "targets ['deltoid_00_L_MOD.start'], status ok, weights: a=1.000")

    def test_remaps_of_the_namespace_and_their_report(self):
        commands, session = scene()
        commands.remaps = {"hero:lidRemap_00_M_CON": [{"name": "blink"}], "other:x_00_M_CON": []}
        self.assertEqual(session.remap_nodes(), ["hero:lidRemap_00_M_CON"])
        self.assertEqual(session.remap_report("hero:lidRemap_00_M_CON"), 'lidRemap_00_M_CON: [{"name": "blink"}]')

    def write(self, data):
        import tempfile
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        path = os.path.join(folder, "t.json")
        with open(path, "w") as handle:
            json.dump(data, handle)
        return path

    ENTRY = {"name": "newFix_00_L_CON", "drivers": [{"source": "armFk_00_L_MOD.start"}], "targets": ["x_00_L_MOD.start"]}

    def test_create_from_a_bare_list_passes_no_template_file(self):
        commands, session = scene(active_namespace=lambda: "hero")
        nodes = session.create_from_file(self.write([self.ENTRY]))
        self.assertEqual(nodes, ["hero:newFix_00_L_CON"])
        self.assertIsNone(commands.called("createRigPoseSolvers")[-1][1]["templateFile"])
        self.assertEqual(session.solver.node, "hero:newFix_00_L_CON")
        self.assertIn(("open", "Create solvers"), commands.chunks)

    def test_create_from_a_template_passes_its_path(self):
        commands, session = scene(active_namespace=lambda: "hero")
        path = self.write({"poseSolvers": [self.ENTRY]})
        session.create_from_file(path)
        self.assertEqual(commands.called("createRigPoseSolvers")[-1][1]["templateFile"], path.replace("\\", "/"))

    def test_create_from_a_file_refuses_what_is_wrong_before_sending(self):
        commands, session = scene(active_namespace=lambda: "hero")
        for data in ({"nothing": 1}, [], [5], [dict(self.ENTRY, name="shoulderFix_00_L_CON")]):
            with self.assertRaises(posesolvers.PoseSolverError):
                session.create_from_file(self.write(data))
        with self.assertRaises(posesolvers.PoseSolverError):
            session.create_from_file(os.path.join(os.path.dirname(__file__), "no_such_file.json"))
        self.assertEqual(commands.called("createRigPoseSolvers"), [])

    POSE_FILE = {"version": 1, "idHash": "a", "poses": [{"name": "legUp_R", "drivers": {"leg_00_R_MOD.start": {"rotate": [1, 0, 0]}},
                                                         "fixups": {"horn_00_R_MOD.start": {"translate": [0, 1, 0]}}}]}

    def test_a_pose_file_is_told_apart_from_a_solver_list_in_plain_words(self):
        commands, session = scene(active_namespace=lambda: "hero")
        with self.assertRaises(posesolvers.PoseSolverError) as raised:
            session.create_from_file(self.write(self.POSE_FILE))
        text = str(raised.exception)
        self.assertIn("is a pose file", text)
        self.assertIn("leg_00_R_MOD.start", text)
        self.assertIn("horn_00_R_MOD.start", text)
        self.assertIn("Create the solver first", text)
        self.assertEqual(commands.called("createRigPoseSolvers"), [])

    def test_a_pose_file_with_its_solver_list_beside_it_builds_that_solver(self):
        commands, session = scene(active_namespace=lambda: "hero")
        pose_file = self.write(self.POSE_FILE)
        with open(posesolvers.sidecar_path(pose_file), "w") as handle:
            json.dump([self.ENTRY], handle)
        self.assertEqual(session.create_from_file(pose_file), ["hero:newFix_00_L_CON"])

    def test_the_sidecar_path_is_the_pose_files_name_with_rigsolver(self):
        self.assertEqual(posesolvers.sidecar_path("C:/a/poses/x.rigposes.json"), "C:/a/poses/x.rigsolver.json")
        self.assertEqual(posesolvers.sidecar_path("C:/a/y.json"), "C:/a/y.rigsolver.json")

    def test_saving_poses_writes_the_solver_list_beside_them_that_create_reads_back(self):
        import tempfile
        commands, session = scene(active_namespace=lambda: "hero")
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        pose_file = os.path.join(folder, "p.rigposes.json")
        session.save(pose_file)
        with open(os.path.join(folder, "p.rigsolver.json"), encoding="utf-8") as handle:
            written = json.load(handle)
        self.assertEqual([entry["name"] for entry in written], ["shoulderFix_00_L_CON"])
        self.assertEqual(written[0]["drivers"], [{"source": "armFk_00_L_MOD.start"}])
        self.assertEqual(written[0]["targets"], ["deltoid_00_L_MOD.start"])
        self.assertNotIn("poseFile", written[0])

    def test_a_solver_list_that_cannot_be_written_warns_and_leaves_the_poses_saved(self):
        import tempfile
        from unittest import mock
        commands, session = scene(active_namespace=lambda: "hero")
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        with mock.patch("bmaya.core.log.warning") as warning, \
                mock.patch("bmaya.core.posesolvers.write_sidecar", side_effect=OSError("read-only")):
            saved = session.save(os.path.join(folder, "p.rigposes.json"))
            self.assertIsNone(posesolvers.save_solver_list(commands, LEFT, saved))
        self.assertEqual(warning.call_count, 2)
        self.assertIn("read-only", warning.call_args[0][0])
        self.assertEqual(len(commands.called("saveRigSolverPoses")), 1)

    def test_the_one_writer_reads_the_kernel_and_radius_of_the_node(self):
        import tempfile
        commands, session = scene(active_namespace=lambda: "hero")
        commands.attrs[LEFT + ".kernel"] = 2
        commands.attrs[LEFT + ".radius"] = 2.5
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        path = posesolvers.save_solver_list(commands, LEFT, os.path.join(folder, "p.rigposes.json"))
        with open(path, encoding="utf-8") as handle:
            entry = json.load(handle)[0]
        self.assertEqual((entry["kernel"], entry["radius"]), ("linear", 2.5))

    def test_solver_entry_keeps_the_space_weight_mode_kernel_and_radius(self):
        info = posesolvers.SolverInfo(node="hero:a_00_L_CON", mode="float", status="", drivers=("c.rotateZ",), targets=("t_00_L_MOD.start",),
                                      poses=(), driver_specs=(posesolvers.DriverSpec("c.rotateZ", "", 2.0),))
        self.assertEqual(posesolvers.solver_entry(info, "linear", 3.5),
                         {"name": "a_00_L_CON", "mode": "float", "drivers": [{"source": "c.rotateZ", "weight": 2.0}],
                          "targets": ["t_00_L_MOD.start"], "kernel": "linear", "radius": 3.5})

    def test_a_weight_moving_under_the_shown_precision_is_not_a_change(self):
        commands, session = scene()
        session.add_pose("a")
        session.capture("a")
        events = []
        session.weights_changed.connect(lambda: events.append(1))
        commands.solvers[LEFT].weights["a"] = 0.996
        session.poll()
        self.assertEqual(events, [])
        commands.solvers[LEFT].weights["a"] = 0.9
        session.poll()
        self.assertEqual(events, [1])


class Round3(unittest.TestCase):
    """The dry-run check, mirroring and copying poses, and the kernel and radius settings."""

    CHOICES = posesolvers.RigChoices(sockets=("armFk_00_L_MOD.start", "spine_00_M_MOD.end"),
                                     channels=("armFk_00_L_CTRL.rotateZ",))

    def checking(self):
        commands, session = scene(rig_choices=lambda namespace: self.CHOICES, active_namespace=lambda: "hero")
        return commands, session

    def test_a_check_of_good_choices_has_no_problems_and_changes_nothing(self):
        commands, session = self.checking()
        calls = len(commands.calls)
        report = session.check_entry("poseFix_00_M_CON", "matrix", [posesolvers.DriverSpec("armFk_00_L_MOD.start")], ["elbowHelper_00_L_MOD.start"])
        self.assertTrue(report.ok)
        self.assertEqual((report.errors, report.notes, report.text), ((), (), "No problems found."))
        self.assertEqual({call for call, _, _ in commands.calls[calls:]}, {"getRigPoseSolverCandidates"})   # reads only
        self.assertEqual(commands.chunks, [])

    def test_a_check_reports_what_creating_would_refuse(self):
        _, session = self.checking()
        report = session.check_entry("bad", "matrix", [posesolvers.DriverSpec("armFk_00_L_MOD.start")], ["elbowHelper_00_L_MOD.start"])
        self.assertFalse(report.ok)
        self.assertIn("not a solver name", report.text)
        taken = session.check_entry("shoulderFix_00_L_CON", "matrix", [posesolvers.DriverSpec("armFk_00_L_MOD.start")], ["elbowHelper_00_L_MOD.start"])
        self.assertIn("already a solver", taken.text.replace("There is already a solver", "already a solver"))

    def test_ids_the_rig_does_not_list_are_notes_not_errors(self):
        _, session = self.checking()
        report = session.check_entry("poseFix_00_M_CON", "matrix", [posesolvers.DriverSpec("legFk_00_L_MOD.start", "hips_00_M_MOD.end")],
                                     ["elbowHelper_00_L_MOD.start"])
        self.assertTrue(report.ok)
        self.assertEqual(len(report.notes), 2)
        self.assertIn("legFk_00_L_MOD.start", report.text)

    def test_a_float_check_reads_the_channel_list(self):
        _, session = self.checking()
        report = session.check_entry("poseFix_00_M_CON", "float", [posesolvers.DriverSpec("armFk_00_L_CTRL.rotateX")], ["elbowHelper_00_L_MOD.start"])
        self.assertEqual(len(report.notes), 1)

    def test_checking_the_selected_solver_reports_its_status_and_unlisted_ids(self):
        commands, session = self.checking()
        session.select_solver(SPINE)   # idMismatch
        report = session.check_solver()
        self.assertFalse(report.ok)
        self.assertIn("idMismatch", report.text)
        session.select_solver(LEFT)
        self.assertTrue(session.check_solver().ok)

    def seeded(self):
        commands, session = scene()
        session.select_solver(LEFT)
        session.add_pose("a")
        session.capture("a")
        session.add_pose("b")
        session.capture("b")
        session.select_poses(["a", "b"])
        session.add_pose("ab", ["a", "b"])
        return commands, session

    def test_mirror_solver_copies_every_pose_base_first_in_one_undo_step(self):
        commands, session = self.seeded()
        commands.calls.clear()
        commands.chunks.clear()
        self.assertEqual(session.mirror_solver(), ["a", "b", "ab"])
        self.assertEqual([flags["pose"] for _, flags in commands.called("mirrorRigSolverPose")], ["a", "b", "ab"])
        self.assertEqual({flags["toSolver"] for _, flags in commands.called("mirrorRigSolverPose")}, {RIGHT})
        self.assertEqual([c for c in commands.chunks if c[0] == "open"], [("open", "Mirror poses")])
        self.assertEqual((session.solver.node, session.selected), (RIGHT, ["a", "b", "ab"]))

    def test_copying_a_combo_needs_its_parents_on_the_other_solver(self):
        commands, session = self.seeded()
        with self.assertRaises(posesolvers.PoseSolverError) as caught:
            session.mirror_poses(["ab"])
        self.assertIn("a, b", str(caught.exception))
        self.assertEqual(commands.called("mirrorRigSolverPose"), [])
        session.mirror_poses(["a", "b"])
        session.select_solver(LEFT)
        self.assertEqual(session.mirror_poses(["ab"]), ["ab"])

    def test_copy_needs_a_compatible_other_solver(self):
        commands, session = self.seeded()
        commands.add_solver("hero:wide_00_L_CON", drivers=("a.start", "b.start"))
        session.refresh()
        self.assertNotIn("hero:wide_00_L_CON", session.compatible_solvers())
        with self.assertRaises(posesolvers.PoseSolverError):
            session.mirror_poses(["a"], to="hero:wide_00_L_CON")
        with self.assertRaises(posesolvers.PoseSolverError):
            session.mirror_poses(["a"], to=LEFT)
        self.assertEqual(session.mirror_poses(["a"], to=SPINE), ["a"])   # a center solver is a fine copy target

    def test_mirroring_with_no_twin_or_poses_says_so(self):
        _, session = scene()
        session.select_solver(SPINE)
        with self.assertRaises(posesolvers.PoseSolverError):
            session.mirror_solver()
        session.select_solver(LEFT)
        with self.assertRaises(posesolvers.PoseSolverError) as caught:
            session.mirror_solver()
        self.assertIn("no poses", str(caught.exception))

    def test_settings_are_read_and_set_in_one_undo_step(self):
        commands, session = scene()
        session.select_solver(LEFT)
        self.assertEqual(session.settings(), posesolvers.SolverSettings("gaussian", 0.0, ("gaussian", "inverseQuadratic", "linear")))
        commands.chunks.clear()
        new = session.set_settings("linear", 2.5)
        self.assertEqual((commands.attrs[LEFT + ".kernel"], commands.attrs[LEFT + ".radius"]), (2, 2.5))
        self.assertEqual((new.kernel, new.radius), ("linear", 2.5))
        self.assertEqual(session.settings().kernel, "linear")
        self.assertEqual([c for c in commands.chunks if c[0] == "open"], [("open", "Solver settings")])

    def test_settings_refuse_a_bad_kernel_or_radius_before_setting(self):
        commands, session = scene()
        session.select_solver(LEFT)
        for kernel, radius in (("cubic", 1.0), ("linear", -1.0), ("linear", 2e6)):
            with self.assertRaises(posesolvers.PoseSolverError):
                session.set_settings(kernel, radius)
        self.assertEqual(commands.called("setAttr"), [])


class DeleteAndEdit(unittest.TestCase):
    """deleteRigPoseSolver and editRigPoseSolver through the session: one undo chunk each, the checks made before the command, the
    parsed report, and the entry kept for the template."""

    NODE = "hero:armFix_00_L_CON"

    def setUp(self):
        self.commands = FakeCommands()
        self.solver = self.commands.add_solver(self.NODE, drivers=["armFk_00_L_MOD.start"], targets=["deltoid_00_L_MOD.start"])
        self.commands.add_solver("hero:other_00_L_CON", drivers=["armFk_00_L_MOD.start"], targets=["elbowHelper_00_L_MOD.start"])
        self.session = posesolvers.PoseSolverSession(self.commands, active_namespace=lambda: "hero")
        self.session.select_solver(self.NODE)

    def test_delete_removes_the_solver_in_one_chunk_and_selects_another(self):
        before = len(self.commands.chunks)
        self.session.delete_solver()
        self.assertEqual(self.commands.chunks[before:], [("open", "Delete solver"), ("close",)])
        self.assertEqual(self.commands.called("deleteRigPoseSolver")[0][0], (self.NODE,))
        self.assertNotIn(self.NODE, self.session.nodes)
        self.assertEqual(self.session.solver.node, "hero:other_00_L_CON")

    def test_delete_forgets_the_entry_kept_for_a_solver_made_here(self):
        self.session.created = posesolvers.CreatedSolver(self.NODE, {})
        self.session.delete_solver()
        self.assertIsNone(self.session.created)

    def test_delete_with_no_solver_selected_is_refused(self):
        self.session.solver = None
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "no pose solver selected"):
            self.session.delete_solver()

    def test_edit_sends_both_lists_and_reports_what_to_capture_again(self):
        self.solver.poses = [{"name": "raised", "drivers": {"armFk_00_L_MOD.start": {"rotate": [0, 0, 90]}}}]
        result = self.session.edit_solver(drivers=[posesolvers.DriverSpec("armFk_00_L_MOD.start"), posesolvers.DriverSpec("spine_00_M_MOD.end")])
        flags = self.commands.called("editRigPoseSolver")[0][1]
        self.assertEqual(json.loads(flags["drivers"]), [{"source": "armFk_00_L_MOD.start"}, {"source": "spine_00_M_MOD.end"}])
        self.assertEqual(flags["target"], ["deltoid_00_L_MOD.start"])
        self.assertEqual(result.recapture, ("raised",))
        self.assertIn("capture again: raised", result.text)
        self.assertEqual(self.session.solver.drivers, ("armFk_00_L_MOD.start", "spine_00_M_MOD.end"))
        self.assertEqual(self.session.created.entry["targets"], ["deltoid_00_L_MOD.start"])

    def test_an_edit_that_changes_nothing_sends_the_lists_it_has(self):
        self.session.edit_solver()
        flags = self.commands.called("editRigPoseSolver")[0][1]
        self.assertEqual(json.loads(flags["drivers"]), [{"source": "armFk_00_L_MOD.start"}])
        self.assertEqual(flags["target"], ["deltoid_00_L_MOD.start"])

    def test_an_edit_keeps_a_drivers_space_and_weight(self):
        self.solver.driver_specs = [{"source": "armFk_00_L_MOD.start", "space": "spine_00_M_MOD.end", "weight": 2.0}]
        self.session.refresh()
        self.session.edit_solver(targets=["deltoid_00_L_MOD.start", "deltoidHelper_00_L_MOD.start"])
        sent = json.loads(self.commands.called("editRigPoseSolver")[0][1]["drivers"])
        self.assertEqual(sent, [{"source": "armFk_00_L_MOD.start", "space": "spine_00_M_MOD.end", "weight": 2.0}])

    def test_a_target_another_solver_has_is_refused_before_the_command(self):
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "another solver"):
            self.session.edit_solver(targets=["deltoid_00_L_MOD.start", "elbowHelper_00_L_MOD.start"])
        self.assertEqual(self.commands.called("editRigPoseSolver"), [])

    def test_its_own_targets_are_not_taken(self):
        self.session.edit_solver(targets=["deltoid_00_L_MOD.start"])
        self.assertEqual(len(self.commands.called("editRigPoseSolver")), 1)
        self.assertEqual(self.commands.called("getRigPoseSolverCandidates")[-1][1]["solver"], self.NODE)

    def test_a_cycle_is_refused_before_the_command_with_the_plugins_reason(self):
        self.commands.downstream = {"deltoidHelper_00_L_MOD.start": ["armFk_00_L_MOD.start"]}
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "driver armFk_00_L_MOD.start depends on deltoidHelper_00_L_MOD.start"):
            self.session.edit_solver(targets=["deltoid_00_L_MOD.start", "deltoidHelper_00_L_MOD.start"])
        self.assertEqual(self.commands.called("editRigPoseSolver"), [])

    def test_no_driver_and_no_target_and_repeats_are_refused(self):
        for drivers, targets, text in (([], None, "driver"), (None, [], "target"),
                                       ([posesolvers.DriverSpec("a_00_L_MOD.start")] * 2, None, "twice")):
            with self.assertRaisesRegex(posesolvers.PoseSolverError, text):
                self.session.edit_solver(drivers=drivers, targets=targets)

    def test_a_float_solvers_driver_cannot_take_a_space(self):
        self.commands.add_solver("hero:floaty_00_L_CON", mode="float", drivers=["armFk_00_L_CTRL.rotateZ"], targets=["a_00_L_MOD.start"])
        self.session.refresh()
        self.session.select_solver("hero:floaty_00_L_CON")
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "no space"):
            self.session.edit_solver(drivers=[posesolvers.DriverSpec("armFk_00_L_CTRL.rotateZ", "spine_00_M_MOD.end")])

    def test_a_command_refusal_comes_through_and_the_chunk_closes(self):
        self.commands.fail_with = "the poses could not be solved"
        with self.assertRaisesRegex(RuntimeError, "could not be solved"):
            self.session.edit_solver()
        self.assertEqual(self.commands.chunks[-1], ("close",))

    def test_the_edit_report_text_names_what_dropped(self):
        result = posesolvers.parse_edit_result(json.dumps({"name": "x_00_L_CON", "recapture": ["a"], "droppedDrivers": ["d"], "droppedTargets": ["t"]}))
        self.assertEqual(result.text.count(";"), 2)
        self.assertRaises(posesolvers.PoseSolverError, posesolvers.parse_edit_result, "not json")

    def test_driver_specs_are_read_with_their_space_and_weight(self):
        text = json.dumps({"mode": "matrix", "drivers": [{"source": "a_00_L_MOD.start"}], "targets": [],
                           "driverSpecs": [{"source": "a_00_L_MOD.start", "space": "b_00_L_MOD.end", "weight": 0.5}]})
        info = posesolvers.parse_solver("n", text)
        self.assertEqual(info.driver_specs, (posesolvers.DriverSpec("a_00_L_MOD.start", "b_00_L_MOD.end", 0.5),))

    def test_a_driver_weight_other_than_one_goes_into_the_entry(self):
        entry = posesolvers.build_solver_entry("armFix_00_L_CON", "matrix", [posesolvers.DriverSpec("a_00_L_MOD.start", weight=2.0)], ["b_00_L_MOD.start"])
        self.assertEqual(entry["drivers"], [{"source": "a_00_L_MOD.start", "weight": 2.0}])
        with self.assertRaisesRegex(posesolvers.PoseSolverError, "weight"):
            posesolvers.build_solver_entry("armFix_00_L_CON", "matrix", [posesolvers.DriverSpec("a_00_L_MOD.start", weight=0.0)], ["b_00_L_MOD.start"])


if __name__ == "__main__":
    unittest.main()
