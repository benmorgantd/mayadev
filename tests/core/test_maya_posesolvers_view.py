"""The Pose Solvers window offscreen in mayapy over a fake `cmds` (no plugin, no Maya scene): the lists and their
columns, the weight bars following polls, the buttons' enabled states, each button sending its command, the prompts
answered by a ScriptedPrompter, errors to the status line, the ghosts shown on the button and hidden on close, and the
timer running only while shown. The real commands, the dock and the draw are checked by hand in a GUI Maya.

Run with tests/core/run.bat (the Maya half), or: mayapy -m unittest discover -s tests/core -p "test_maya_*.py"
"""

import json
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from PySide6 import QtCore, QtWidgets
except ImportError:
    QtCore = QtWidgets = None


def setUpModule():
    if QtWidgets is None:
        raise unittest.SkipTest("needs PySide6 (mayapy)")
    global _APP
    _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


LEFT, RIGHT, SPINE = "hero:shoulderFix_00_L_CON", "hero:shoulderFix_00_R_CON", "hero:spineFix_00_M_CON"


class WindowTest(unittest.TestCase):

    def setUp(self):
        import bmaya.core.posesolvers as posesolvers
        import bmaya.core.prompts as prompts
        import bmaya.maya_ui.posesolvers as view
        from fake_posesolver_commands import FakeCommands
        self.view, self.prompts, self.posesolvers = view, prompts, posesolvers
        self.commands = FakeCommands()
        self.commands.add_solver(LEFT)
        self.commands.add_solver(RIGHT)
        self.commands.add_solver(SPINE, status="idMismatch")
        self.session = posesolvers.PoseSolverSession(self.commands, poses_folder=lambda namespace: "C:/assets/hero/poses")
        self.prompter = prompts.ScriptedPrompter()
        self.window = view.PoseSolversWindow(self.session, prompter=self.prompter)
        self.addCleanup(self.discard, self.window)

    @staticmethod
    def discard(window):
        try:
            window.deleteLater()
        except RuntimeError:
            pass   # a test already destroyed it

    def answers(self, *answers):
        self.prompter.__init__(answers)

    def pose_names(self):
        tree = self.window.pose_tree
        return [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]

    def select_pose(self, *names):
        tree = self.window.pose_tree
        tree.clearSelection()
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            if item.text(0) in names:
                item.setSelected(True)

    def add_captured(self, *names):
        for name in names:
            self.session.add_pose(name)
            self.session.capture(name)


class Showing(WindowTest):

    def test_lists_the_namespace_and_solvers_with_mode_and_status(self):
        tree = self.window.solver_tree
        self.assertEqual([self.window.namespace_combo.itemText(i) for i in range(self.window.namespace_combo.count())], ["hero"])
        rows = [[tree.topLevelItem(i).text(c) for c in range(3)] for i in range(tree.topLevelItemCount())]
        self.assertEqual(rows, [["shoulderFix_00_L_CON", "matrix", "ok"], ["shoulderFix_00_R_CON", "matrix", "ok"],
                                ["spineFix_00_M_CON", "matrix", "idMismatch"]])
        self.assertEqual(tree.currentItem().text(0), "shoulderFix_00_L_CON")

    def test_a_problem_status_is_drawn_in_the_error_colour(self):
        item = self.window.solver_tree.topLevelItem(2)
        self.assertEqual(item.foreground(2).color().name(), self.view.theme.DARK.error)
        self.assertNotEqual(self.window.solver_tree.topLevelItem(0).foreground(2).color().name(), self.view.theme.DARK.error)

    def test_the_poses_show_kind_and_a_weight_bar_that_follows_a_poll(self):
        self.add_captured("a", "b")
        self.session.add_pose("slot")
        tree = self.window.pose_tree
        self.assertEqual([[tree.topLevelItem(i).text(c) for c in (0, 1)] for i in range(3)],
                         [["a", "Base"], ["b", "Base"], ["slot", "Undefined"]])
        self.assertEqual(self.window.bars["a"].value(), 1000)
        self.assertEqual(self.window.bars["slot"].value(), 0)
        bar = self.window.bars["a"]
        self.commands.solvers[LEFT].weights["a"] = 0.25
        self.session.poll()
        self.assertIs(self.window.bars["a"], bar)    # only the value moved: the rows were not rebuilt
        self.assertEqual(bar.value(), 250)
        self.assertEqual(bar.format(), "0.25")

    def test_the_detail_shows_drivers_fixups_and_combo_parents(self):
        self.add_captured("a", "b")
        self.session.add_pose("ab", combo=["a", "b"])
        tree = self.window.detail_tree
        texts = lambda: [(tree.topLevelItem(i).text(0), [tree.topLevelItem(i).child(j).text(0) + "|" + tree.topLevelItem(i).child(j).text(1)
                                                         for j in range(tree.topLevelItem(i).childCount())]) for i in range(tree.topLevelItemCount())]
        self.assertEqual(texts(), [("Combo parents", ["a|", "b|"]), ("Fixups", ["deltoid_00_L_MOD.start|translate 0, 0.1, 0"])])
        self.session.select_poses(["a"])
        self.assertEqual(texts(), [("Drivers", ["armFk_00_L_MOD.start|rotate 0, 0, 90"])])
        self.assertIn("a", self.window.detail_title.text())

    def test_no_solver_scene_is_empty_and_disabled(self):
        from fake_posesolver_commands import FakeCommands
        window = self.view.PoseSolversWindow(self.posesolvers.PoseSolverSession(FakeCommands()), prompter=self.prompter)
        self.addCleanup(window.deleteLater)
        self.assertEqual(window.solver_tree.topLevelItemCount(), 0)
        for button in (window.add_button, window.save_action, window.load_action, window.print_solver_action, window.ghosts_button,
                       window.capture_button, window.zero_button):
            self.assertFalse(button.isEnabled())

    def test_picking_a_solver_loads_its_poses(self):
        self.commands.solvers[RIGHT].poses = [{"name": "rightOnly", "drivers": {"d": 1.0}}]
        self.window.solver_tree.setCurrentItem(self.window.solver_tree.topLevelItem(1))
        self.assertEqual(self.session.solver.node, RIGHT)
        self.assertEqual(self.pose_names(), ["rightOnly"])

    def test_the_timer_runs_only_while_shown(self):
        self.assertFalse(self.window.timer.isActive())
        self.window.show()
        self.assertTrue(self.window.timer.isActive())
        self.window.hide()
        self.assertFalse(self.window.timer.isActive())


class Buttons(WindowTest):

    def test_enabled_states_follow_the_selection(self):
        w = self.window
        self.add_captured("a", "b")
        self.session.add_pose("slot")
        self.select_pose()
        for button in (w.rename_button, w.remove_button, w.capture_button, w.go_button, w.combo_button, w.mirror_button):
            self.assertFalse(button.isEnabled(), button.text())
        self.select_pose("a")
        self.assertTrue(w.rename_button.isEnabled() and w.remove_button.isEnabled() and w.capture_button.isEnabled() and w.go_button.isEnabled())
        self.assertFalse(w.combo_button.isEnabled())      # one pose is not a combo
        self.assertTrue(w.mirror_button.isEnabled())
        self.assertEqual(w.mirror_button.text(), "Mirror to shoulderFix_00_R_CON")
        self.select_pose("a", "b")
        self.assertTrue(w.combo_button.isEnabled())
        self.assertFalse(w.rename_button.isEnabled() or w.capture_button.isEnabled() or w.mirror_button.isEnabled())
        self.select_pose("a", "slot")
        self.assertFalse(w.combo_button.isEnabled())      # an undefined pose is not a combo parent
        self.select_pose("slot")
        self.assertFalse(w.go_button.isEnabled())         # nothing stored to go to

    def test_a_center_solver_has_no_mirror(self):
        self.session.select_solver(SPINE)
        self.session.add_pose("a")
        self.select_pose("a")
        self.assertFalse(self.window.mirror_button.isEnabled())
        self.assertEqual(self.window.mirror_button.text(), "Mirror to")

    def test_add_asks_a_name_and_sends_setRigPose(self):
        self.answers("raise90")
        self.window.add_button.click()
        self.assertEqual(self.pose_names(), ["raise90"])
        self.assertEqual(self.prompter.remaining, 0)
        self.assertEqual(self.commands.called("setRigPose")[0][1]["capture"], False)

    def test_a_cancelled_prompt_sends_nothing(self):
        self.answers(None)
        self.window.add_button.click()
        self.assertEqual(self.commands.called("setRigPose"), [])

    def test_a_refusal_goes_to_the_status_line(self):
        self.add_captured("a")
        self.answers("a")
        self.window.add_button.click()
        self.assertIn("already has a pose a", self.window.status_label.text())
        self.assertTrue(self.window.status_label.property("error"))

    def test_a_file_error_goes_to_the_status_line_too(self):
        def unreadable():
            raise PermissionError("no access to the poses folder")

        self.assertIsNone(self.window.run(unreadable))
        self.assertIn("no access", self.window.status_label.text())
        self.assertTrue(self.window.status_label.property("error"))

    def test_a_maya_error_goes_to_the_status_line(self):
        self.commands.fail_with = "setRigPose failed"
        self.answers("x")
        self.window.add_button.click()
        self.assertEqual(self.window.status_label.text(), "setRigPose failed")

    def test_the_status_line_is_red_for_an_error_and_not_after_a_success(self):
        import bmaya.maya_ui.theme as theme
        theme.apply(self.window)   # host.show does this for a real window
        self.window.show()
        label = self.window.status_label
        self.window.show_error("broken")
        self.assertEqual(label.palette().windowText().color().name(), theme.DARK.error_text)
        self.window.say("fine")
        self.assertNotEqual(label.palette().windowText().color().name(), theme.DARK.error_text)
        self.window.show_error("broken again")
        self.window.run(lambda: None)   # a later success clears the line and the colour
        self.assertEqual(label.text(), "")
        self.assertNotEqual(label.palette().windowText().color().name(), theme.DARK.error_text)

    def test_combo_uses_the_selected_base_poses(self):
        self.add_captured("a", "b")
        self.select_pose("a", "b")
        self.answers("ab")
        self.window.combo_button.click()
        flags = self.commands.called("setRigPose")[-1][1]
        self.assertEqual((flags["pose"], flags["combo"], flags["capture"]), ("ab", ["a", "b"], True))
        self.assertEqual(self.session.selected, ["ab"])

    def test_capture_rename_mirror_go(self):
        self.session.add_pose("a")
        self.select_pose("a")
        self.window.capture_button.click()
        self.assertEqual(self.session.pose.kind, "base")
        self.commands.attrs["hero:armFk_00_L_CTRL.rotateZ"] = 0
        self.select_pose("a")
        self.window.go_button.click()
        self.assertEqual(self.commands.attrs["hero:armFk_00_L_CTRL.rotateZ"], 90)
        self.window.mirror_button.click()
        self.assertEqual([p["name"] for p in self.commands.solvers[RIGHT].poses], ["a"])
        self.assertIn(RIGHT.split(":")[1], self.window.status_label.text())
        self.select_pose("a")
        self.answers("armUp")
        self.window.rename_button.click()
        self.assertEqual(self.pose_names(), ["armUp"])

    def test_remove_confirms_first(self):
        self.add_captured("a")
        self.select_pose("a")
        self.answers(False)
        self.window.remove_button.click()
        self.assertEqual(self.pose_names(), ["a"])
        self.select_pose("a")
        self.answers(True)
        self.window.remove_button.click()
        self.assertEqual(self.pose_names(), [])


class Files(WindowTest):

    def test_save_asks_a_file_starting_in_the_assets_poses_folder(self):
        self.answers("C:/assets/hero/poses/x.rigposes.json")
        self.window.save_action.trigger()
        self.assertEqual(self.commands.called("saveRigSolverPoses"), [((LEFT,), {"file": "C:/assets/hero/poses/x.rigposes.json"})])
        self.assertEqual(self.prompter.asked[0].default, "C:/assets/hero/poses")
        self.assertIn("Saved", self.window.status_label.text())

    def test_load_reports_an_id_mismatch_as_an_error(self):
        self.answers("C:/a/other.rigposes.json")
        self.window.load_action.trigger()
        self.assertTrue(self.window.status_label.property("error"))
        self.assertIn("idMismatch", self.window.status_label.text())

    def test_load_ok(self):
        self.answers("C:/a/x.rigposes.json")
        self.window.load_action.trigger()
        self.assertEqual(self.window.status_label.text(), "Loaded.")

    def test_a_cancelled_file_dialog_sends_nothing(self):
        self.answers(None, None)
        self.window.save_action.trigger()
        self.window.load_action.trigger()
        self.assertEqual(self.commands.called("saveRigSolverPoses") + self.commands.called("loadRigSolverPoses"), [])


class Ghosts(WindowTest):

    def test_the_button_shows_and_hides_the_ghosts(self):
        self.window.ghosts_button.click()
        self.assertEqual(self.commands.ghosts, ["hero"])
        self.assertTrue(self.window.ghosts_button.isChecked())
        self.window.ghosts_button.click()
        self.assertEqual(self.commands.ghosts, [])

    def test_an_edit_shows_them_again_and_closing_hides_them(self):
        self.window.ghosts_button.click()
        self.commands.calls.clear()
        self.answers("a")
        self.window.add_button.click()
        self.assertEqual([c[0] for c in self.commands.calls], ["setRigPose", "showRigPoseSolvers"])
        self.window.close()
        self.assertEqual(self.commands.ghosts, [])

    def test_destroying_the_window_hides_them(self):
        self.window.ghosts_button.click()
        self.window.deleteLater()
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete.value)
        self.assertEqual(self.commands.ghosts, [])


CHOICES_SOCKETS = ("armFk_00_L_MOD.start", "spine_00_M_MOD.end")
CHOICES_CHANNELS = ("armFk_00_L_CTRL.rotateZ",)


class NewSolverTest(unittest.TestCase):
    """The New Solver dialog and the note and clipboard after it, on an empty rig (the case it exists for)."""

    def setUp(self):
        import bmaya.core.posesolvers as posesolvers
        import bmaya.maya_ui.posesolvers as view
        from fake_posesolver_commands import FakeCommands
        self.view, self.posesolvers = view, posesolvers
        self.commands = FakeCommands()
        choices = posesolvers.RigChoices(CHOICES_SOCKETS, (), CHOICES_CHANNELS)
        self.session = posesolvers.PoseSolverSession(self.commands, active_namespace=lambda: "hero",
                                                     rig_choices=lambda namespace: choices)
        self.window = view.PoseSolversWindow(self.session)
        self.addCleanup(self.window.deleteLater)

    def fill(self, dialog, name=None, sources=(("armFk_00_L_MOD.start", ""),), targets=("deltoidHelper_00_L_MOD.start",)):
        for source, space in sources:
            dialog.source_combo.setCurrentText(source)
            dialog.space_combo.setCurrentText(space)
            dialog.add_driver_button.click()
        for target in targets:
            dialog.target_combo.setCurrentText(target)
            dialog.add_target_button.click()
        if name is not None:
            dialog.name_edit.setText(name)
            dialog.name_edit.textEdited.emit(name)

    def test_an_empty_rig_says_so_and_new_solver_is_on(self):
        self.assertTrue(self.window.empty_label.isVisibleTo(self.window))
        self.assertTrue(self.window.new_button.isEnabled())
        self.assertFalse(self.window.note_row.isVisibleTo(self.window))

    def test_no_rig_turns_the_button_off(self):
        window = self.view.PoseSolversWindow(self.posesolvers.PoseSolverSession(self.commands))
        self.addCleanup(window.deleteLater)
        self.assertFalse(window.new_button.isEnabled())

    def test_the_dialog_starts_with_a_valid_default_name_and_the_rigs_pickers(self):
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.name_edit.text(), "poseFix_00_M_CON")
        self.posesolvers.validate_solver_name(dialog.name_edit.text())
        self.assertEqual([dialog.source_combo.itemText(i) for i in range(dialog.source_combo.count())], list(CHOICES_SOCKETS))
        self.assertEqual([dialog.target_combo.itemText(i) for i in range(dialog.target_combo.count())], 
                         sorted(self.commands.plugs))   # only the plugs that have a control, none taken on an empty rig
        self.assertFalse(dialog.notice.isVisibleTo(dialog))
        self.assertTrue(dialog.space_combo.isEnabled())

    def test_the_dialog_opens_no_smaller_than_its_rows_need(self):
        # An explicit setMinimumWidth stopped the layout from setting the dialog's minimum, so the dialog opened too short and clipped the combos.
        for dialog in (self.window.make_new_solver_dialog(), self.window.make_edit_solver_dialog()):
            self.addCleanup(dialog.deleteLater)
            needed = dialog.layout().minimumSize()
            self.assertGreaterEqual(dialog.width(), needed.width())
            self.assertGreaterEqual(dialog.height(), needed.height())
            dialog.show()
            self.addCleanup(dialog.close)
            dialog.resize(50, 50)   # the layout must hold the dialog at its minimum once it is shown
            self.assertGreaterEqual(dialog.height(), needed.height())
            self.assertGreaterEqual(dialog.width(), needed.width())

    def test_float_mode_offers_channels_and_no_space(self):
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        dialog.mode_combo.setCurrentText("float")
        self.assertEqual([dialog.source_combo.itemText(i) for i in range(dialog.source_combo.count())], list(CHOICES_CHANNELS))
        self.assertFalse(dialog.space_combo.isEnabled())

    def test_the_first_target_suggests_a_name_until_the_user_types_one(self):
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        self.fill(dialog)
        self.assertEqual(dialog.name_edit.text(), "deltoidHelperFix_00_L_CON")
        other = self.window.make_new_solver_dialog()
        self.addCleanup(other.deleteLater)
        self.fill(other, name="mine_00_M_CON")
        self.assertEqual(other.name_edit.text(), "mine_00_M_CON")

    def test_a_bad_name_stays_open_with_the_reason_and_calls_nothing(self):
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        self.fill(dialog, name="Shoulder_0_L")
        dialog.create_button.click()
        self.assertEqual(dialog.result(), 0)
        self.assertIn("not a solver name", dialog.error_label.text())
        self.assertEqual(self.commands.called("createRigPoseSolvers"), [])

    def test_a_missing_target_stays_open(self):
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        self.fill(dialog, targets=())
        dialog.create_button.click()
        self.assertIn("target", dialog.error_label.text())

    def test_a_typed_but_not_added_id_counts(self):
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        dialog.source_combo.setCurrentText("armFk_00_L_MOD.start")
        dialog.target_combo.setCurrentText("deltoidHelper_00_L_MOD.start")
        dialog.create_button.click()
        self.assertEqual(dialog.result(), 1)

    def test_creating_makes_the_solver_selects_it_and_shows_the_note(self):
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        self.fill(dialog, sources=(("armFk_00_L_MOD.start", "spine_00_M_MOD.end"),))
        dialog.create_button.click()
        self.assertEqual(dialog.result(), 1)
        self.window.create_solver_from(dialog)
        (_, flags), = self.commands.called("createRigPoseSolvers")
        self.assertEqual(flags["namespace"], "hero")
        self.assertEqual(json.loads(flags["solvers"]), [{"name": "deltoidHelperFix_00_L_CON", "drivers": [
            {"source": "armFk_00_L_MOD.start", "space": "spine_00_M_MOD.end"}], "targets": ["deltoidHelper_00_L_MOD.start"]}])
        tree = self.window.solver_tree
        self.assertEqual([tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())], ["deltoidHelperFix_00_L_CON"])
        self.assertEqual(self.session.solver.node, "hero:deltoidHelperFix_00_L_CON")
        self.assertFalse(self.window.empty_label.isVisibleTo(self.window))
        self.assertTrue(self.window.note_row.isVisibleTo(self.window))
        self.assertIn("scene only", self.window.note_label.text())

    def test_copy_template_entry_puts_the_exact_json_on_the_clipboard(self):
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        self.fill(dialog)
        self.window.create_solver_from(dialog)
        self.window.copy_entry_button.click()
        text = QtWidgets.QApplication.clipboard().text()
        self.assertEqual(json.loads(text), self.session.created.entry)
        self.assertEqual(text, self.session.created.text)

    def test_the_button_opens_the_dialog_and_accepting_creates(self):
        self.window.new_button.click()
        dialog = self.window.new_dialog
        self.addCleanup(dialog.deleteLater)
        self.fill(dialog)
        dialog.create_button.click()
        self.assertEqual(self.session.solver.node, "hero:deltoidHelperFix_00_L_CON")

    def test_a_refusal_from_the_command_goes_to_the_status_line(self):
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        self.fill(dialog)
        self.commands.fail_with = "bad plug"
        self.window.create_solver_from(dialog)
        self.assertEqual(self.window.status_label.text(), "bad plug")
        self.assertFalse(self.window.note_row.isVisibleTo(self.window))


class EditSolverTest(unittest.TestCase):
    """The Edit Solver dialog (the New Solver dialog on an existing solver), Delete Solver, the actions that follow the selection and
    the muted line about what the pickers leave out."""

    NODE = "hero:armFix_00_L_CON"

    def setUp(self):
        import bmaya.core.posesolvers as posesolvers
        import bmaya.core.prompts as prompts
        import bmaya.maya_ui.posesolvers as view
        from fake_posesolver_commands import FakeCommands
        self.view, self.posesolvers = view, posesolvers
        self.commands = FakeCommands()
        self.solver = self.commands.add_solver(self.NODE, drivers=["armFk_00_L_MOD.start"], targets=["deltoid_00_L_MOD.start"])
        self.solver.driver_specs = [{"source": "armFk_00_L_MOD.start", "space": "spine_00_M_MOD.end", "weight": 1.0}]
        self.commands.add_solver("hero:other_00_L_CON", drivers=["armFk_00_L_MOD.start"], targets=["elbowHelper_00_L_MOD.start"])
        choices = posesolvers.RigChoices(CHOICES_SOCKETS, (), CHOICES_CHANNELS)
        self.session = posesolvers.PoseSolverSession(self.commands, active_namespace=lambda: "hero", rig_choices=lambda namespace: choices)
        self.session.select_solver(self.NODE)
        self.prompter = prompts.ScriptedPrompter()
        self.window = view.PoseSolversWindow(self.session, prompter=self.prompter)
        self.addCleanup(self.window.deleteLater)

    def dialog(self):
        dialog = self.window.make_edit_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        return dialog

    @staticmethod
    def items(combo):
        return [combo.itemText(i) for i in range(combo.count())]

    def test_the_dialog_starts_as_the_solver_with_its_name_and_mode_fixed(self):
        dialog = self.dialog()
        self.assertEqual(dialog.windowTitle(), "Edit Pose Solver: armFix_00_L_CON")
        self.assertEqual(dialog.name_edit.text(), "armFix_00_L_CON")
        self.assertFalse(dialog.name_edit.isEnabled())
        self.assertFalse(dialog.mode_combo.isEnabled())
        self.assertEqual(dialog.drivers, [self.posesolvers.DriverSpec("armFk_00_L_MOD.start", "spine_00_M_MOD.end")])
        self.assertEqual(dialog.targets, ["deltoid_00_L_MOD.start"])
        self.assertIn("relative to spine_00_M_MOD.end", dialog.driver_list.item(0).text())
        self.assertEqual(dialog.create_button.text(), "Apply")

    def test_another_solvers_target_is_not_offered_and_this_ones_is_free(self):
        offered = self.items(self.dialog().target_combo)
        self.assertNotIn("elbowHelper_00_L_MOD.start", offered)
        self.assertIn("deltoidHelper_00_L_MOD.start", offered)

    def test_values_are_what_edit_solver_takes_and_apply_sends_them(self):
        dialog = self.dialog()
        dialog.target_combo.setCurrentText("deltoidHelper_00_L_MOD.start")
        dialog.add_target_button.click()
        self.assertEqual(set(dialog.values()), {"drivers", "targets"})
        dialog.create_button.click()
        self.assertEqual(dialog.result(), 1)
        self.window.edit_solver_from(dialog)
        flags = self.commands.called("editRigPoseSolver")[0][1]
        self.assertEqual(flags["target"], ["deltoid_00_L_MOD.start", "deltoidHelper_00_L_MOD.start"])
        self.assertEqual(json.loads(flags["drivers"]), [{"source": "armFk_00_L_MOD.start", "space": "spine_00_M_MOD.end"}])
        self.assertIn("Edited hero:armFix_00_L_CON", self.window.status_label.text())

    def test_a_target_the_drivers_depend_on_is_left_out_and_the_muted_line_says_why(self):
        self.commands.downstream = {"deltoidHelper_00_L_MOD.start": ["spine_00_M_MOD.end"]}   # the space counts as a driver
        dialog = self.dialog()
        self.assertNotIn("deltoidHelper_00_L_MOD.start", self.items(dialog.target_combo))
        self.assertTrue(dialog.notice.isVisibleTo(dialog))
        self.assertIn("deltoidHelper_00_L_MOD.start", dialog.notice.details)
        self.assertIn("dependency cycle", dialog.notice.details)
        self.assertNotIn("deltoidHelper_00_L_MOD.start", dialog.notice.label.text())   # the line is a summary: the ids are in the details

    def test_removing_the_driver_lets_the_target_back_in(self):
        self.commands.downstream = {"deltoidHelper_00_L_MOD.start": ["spine_00_M_MOD.end"]}
        dialog = self.dialog()
        dialog.driver_list.setCurrentRow(0)
        dialog.remove_driver_button.click()
        self.assertIn("deltoidHelper_00_L_MOD.start", self.items(dialog.target_combo))
        self.assertNotIn("dependency cycle", dialog.notice.details)   # what another solver has is still listed, the cycle is not

    def test_the_driver_picker_leaves_out_what_a_target_would_make_a_cycle_with(self):
        self.commands.downstream = {"deltoid_00_L_MOD.start": ["spine_00_M_MOD.end"]}
        dialog = self.dialog()
        self.assertNotIn("spine_00_M_MOD.end", self.items(dialog.source_combo))
        self.assertIn("spine_00_M_MOD.end", dialog.notice.details)

    def test_a_refusal_stays_in_the_dialog(self):
        self.commands.downstream = {"deltoidHelper_00_L_MOD.start": ["armFk_00_L_MOD.start"]}
        dialog = self.dialog()
        dialog.target_combo.setCurrentText("deltoidHelper_00_L_MOD.start")   # typed: the picker no longer offers it
        dialog.create_button.click()
        self.assertEqual(dialog.result(), 0)
        self.assertIn("dependency cycle", dialog.error_label.text())
        self.assertEqual(self.commands.called("editRigPoseSolver"), [])

    def test_check_changes_nothing_and_says_what_is_wrong(self):
        dialog = self.dialog()
        dialog.target_combo.setCurrentText("elbowHelper_00_L_MOD.start")
        self.assertFalse(dialog.check().ok)
        self.assertIn("another solver", dialog.error_label.text())
        self.assertEqual(self.commands.called("editRigPoseSolver"), [])

    def test_the_new_solver_dialog_also_leaves_out_what_the_drivers_depend_on(self):
        self.commands.downstream = {"deltoidHelper_00_L_MOD.start": ["armFk_00_L_MOD.start"]}
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        self.assertIn("deltoidHelper_00_L_MOD.start", self.items(dialog.target_combo))
        dialog.source_combo.setCurrentText("armFk_00_L_MOD.start")
        dialog.add_driver_button.click()
        self.assertNotIn("deltoidHelper_00_L_MOD.start", self.items(dialog.target_combo))
        self.assertIn("deltoidHelper_00_L_MOD.start", dialog.notice.details)

    def test_a_long_left_out_list_stays_one_line_and_opens_in_a_dialog(self):
        # The text used to be a wrapped label under the lists: dozens of lines took over the dialog and pushed the rows out of view.
        self.commands.downstream = {plug: ["spine_00_M_MOD.end"] for plug in self.commands.plugs}
        dialog = self.dialog()
        dialog.show()
        self.addCleanup(dialog.close)
        _APP.processEvents()
        bar = dialog.notice
        self.assertTrue(bar.isVisibleTo(dialog))
        self.assertFalse(bar.label.wordWrap())
        self.assertLess(bar.height(), 60)
        self.assertLess(dialog.height(), 900)
        self.assertIsNone(bar.details_dialog)
        bar.button.click()   # the icon opens the whole text
        self.assertIsNotNone(bar.details_dialog)
        text = bar.details_dialog.findChild(QtWidgets.QPlainTextEdit)
        self.assertTrue(text.isReadOnly())
        self.assertEqual(text.toPlainText(), bar.details)
        self.addCleanup(bar.details_dialog.close)

    def test_the_notice_icon_fills_its_whole_button(self):
        from bmaya.maya_ui import widgets
        for kind in ("info", "warning"):
            bar = widgets.NoticeBar("Title", kind)
            self.addCleanup(bar.deleteLater)
            button = bar.button
            size = widgets.ICON_BUTTON_SIZE
            self.assertGreaterEqual(size, 32)
            self.assertEqual((button.width(), button.height()), (size, size))
            self.assertEqual(button.iconSize().width(), size)   # the icon is drawn at the button's own size
            image = button.icon().pixmap(size, size).toImage()
            xs =[x for x in range(image.width()) for y in range(image.height()) if image.pixelColor(x, y).alpha() > 40]
            ys = [y for x in range(image.width()) for y in range(image.height()) if image.pixelColor(x, y).alpha() > 40]
            covered = (max(xs) - min(xs) + 1) / image.width()
            self.assertGreater(covered, 0.85, kind)   # the glyph spans almost the whole icon
            self.assertGreater((max(ys) - min(ys) + 1) / image.height(), 0.8, kind)

    def test_the_actions_follow_the_selection(self):
        self.assertTrue(self.window.edit_solver_action.isEnabled())
        self.assertTrue(self.window.delete_solver_action.isEnabled())
        self.session.solver = None
        self.window.reload_selection()
        self.assertFalse(self.window.edit_solver_action.isEnabled())
        self.assertFalse(self.window.delete_solver_action.isEnabled())

    def test_delete_asks_first(self):
        self.prompter.__init__([False])
        self.window._on_delete_solver()
        self.assertEqual(self.commands.called("deleteRigPoseSolver"), [])
        self.prompter.__init__([True])
        self.window._on_delete_solver()
        self.assertEqual(self.commands.called("deleteRigPoseSolver")[0][0], (self.NODE,))
        self.assertIn("Deleted armFix_00_L_CON", self.window.status_label.text())
        self.assertEqual(self.session.solver.node, "hero:other_00_L_CON")


class Round3(WindowTest):
    """The dry-run Check, Mirror All and Copy Poses, and the kernel and radius dialog."""

    def setUp(self):
        super().setUp()
        choices = self.posesolvers.RigChoices(CHOICES_SOCKETS, (), CHOICES_CHANNELS)
        self.session.active_namespace = lambda: "hero"
        self.session.rig_choices = lambda namespace: choices
        self.session.select_solver(LEFT)

    def action(self, text):
        return next(a for a in self.window.tools_menu.actions() if a.text() == text)

    def test_the_dialog_check_button_is_a_dry_run(self):
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        dialog.source_combo.setCurrentText("armFk_00_L_MOD.start")
        dialog.add_driver_button.click()
        dialog.target_combo.setCurrentText("deltoidHelper_00_L_MOD.start")
        dialog.add_target_button.click()
        before = len(self.commands.calls)
        dialog.check_button.click()
        self.assertEqual({call for call, _, _ in self.commands.calls[before:]}, {"getRigPoseSolverCandidates"})   # reads only
        self.assertEqual((dialog.check_label.text(), dialog.error_label.text()), ("No problems found.", ""))
        self.assertEqual(self.session.nodes.count("hero:poseFix_00_M_CON"), 0)   # nothing was made
        dialog.name_edit.setText("bad")
        dialog.check_button.click()
        self.assertIn("not a solver name", dialog.error_label.text())
        self.assertEqual(dialog.check_label.text(), "")
        self.assertTrue(dialog.result() != dialog.DialogCode.Accepted)

    def test_a_check_note_names_an_id_the_rig_lacks(self):
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        dialog.source_combo.setCurrentText("legFk_00_L_MOD.start")
        dialog.add_driver_button.click()
        dialog.target_combo.setCurrentText("deltoidHelper_00_L_MOD.start")
        dialog.add_target_button.click()
        dialog.check_button.click()
        self.assertIn("Note: legFk_00_L_MOD.start", dialog.check_label.text())

    def test_a_plug_a_solver_has_is_not_offered_and_is_named(self):
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        offered = [dialog.target_combo.itemText(i) for i in range(dialog.target_combo.count())]
        self.assertNotIn("deltoid_00_L_MOD.start", offered)
        self.assertIn("deltoidHelper_00_L_MOD.start", offered)
        self.assertIn("deltoid_00_L_MOD.start (", dialog.notice.details)
        self.assertFalse(dialog.notice.isHidden())

    def test_the_driver_picker_hides_a_driver_that_would_make_a_cycle(self):
        self.commands.downstream = {"deltoidHelper_00_L_MOD.start": ["spine_00_M_MOD.end"]}
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        listed = lambda: [dialog.source_combo.itemText(i) for i in range(dialog.source_combo.count())]
        self.assertIn("spine_00_M_MOD.end", listed())   # no target yet: nothing to filter by
        dialog.target_combo.setCurrentText("deltoidHelper_00_L_MOD.start")
        dialog.add_target_button.click()
        self.assertNotIn("spine_00_M_MOD.end", listed())
        self.assertIn("armFk_00_L_MOD.start", listed())
        dialog.target_list.setCurrentRow(0)
        dialog.remove_target_button.click()
        self.assertIn("spine_00_M_MOD.end", listed())

    def test_the_dialog_shows_a_cycle_the_picker_could_not_hide(self):
        self.commands.downstream = {"deltoidHelper_00_L_MOD.start": ["armFk_00_L_MOD.start"]}
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        dialog.source_combo.setCurrentText("armFk_00_L_MOD.start")   # typed: the picker is editable
        dialog.add_driver_button.click()
        dialog.target_combo.setCurrentText("deltoidHelper_00_L_MOD.start")
        dialog.add_target_button.click()
        dialog.buttons.accepted.emit()
        self.assertIn("dependency cycle", dialog.error_label.text())
        self.assertNotEqual(dialog.result(), dialog.DialogCode.Accepted)
        self.assertEqual(self.commands.called("createRigPoseSolvers"), [])

    def test_check_solver_reports_in_the_status_line(self):
        listed = self.posesolvers.RigChoices(("armFk_00_L_MOD.start",), (), ())
        self.session.rig_choices = lambda namespace: listed
        self.action("Check Solver").trigger()
        self.assertIn("No problems found", self.window.status_label.text())
        self.session.select_solver(SPINE)
        self.window.reload()
        self.action("Check Solver").trigger()
        self.assertIn("idMismatch", self.window.status_label.text())
        self.assertTrue(self.window.status_label.property("error"))

    def test_mirror_all_poses_goes_to_the_twin(self):
        self.add_captured("a", "b")
        self.window.reload()
        self.assertTrue(self.action("Mirror All Poses to Twin").isEnabled())
        self.action("Mirror All Poses to Twin").trigger()
        self.assertEqual(self.session.solver.node, RIGHT)
        self.assertEqual(self.pose_names(), ["a", "b"])
        self.assertIn("Mirrored 2", self.window.status_label.text())

    def test_mirror_all_is_off_without_a_twin_or_poses(self):
        self.assertFalse(self.action("Mirror All Poses to Twin").isEnabled())   # no poses
        self.session.select_solver(SPINE)
        self.window.reload()
        self.assertFalse(self.action("Mirror All Poses to Twin").isEnabled())

    def test_copy_poses_copies_the_selection_to_the_chosen_solver(self):
        self.add_captured("a", "b")
        self.window.reload()
        self.select_pose("b")
        self.answers("spineFix_00_M_CON")
        self.action("Copy Poses to Solver...").trigger()
        self.assertEqual([flags["pose"] for _, flags in self.commands.called("mirrorRigSolverPose")], ["b"])
        self.assertEqual(self.session.solver.node, SPINE)
        self.assertIn("Copied b to spineFix_00_M_CON", self.window.status_label.text())

    def test_the_settings_dialog_shows_and_applies_kernel_and_radius(self):
        dialog = self.window.make_settings_dialog()
        self.addCleanup(dialog.deleteLater)
        self.assertEqual([dialog.kernel_combo.itemText(i) for i in range(dialog.kernel_combo.count())], ["gaussian", "inverseQuadratic", "linear"])
        self.assertEqual((dialog.kernel_combo.currentText(), dialog.radius_spin.value(), dialog.radius_spin.specialValueText()), ("gaussian", 0.0, "auto"))
        dialog.kernel_combo.setCurrentText("linear")
        dialog.radius_spin.setValue(2.5)
        self.window.apply_settings_from(dialog)
        self.assertEqual((self.commands.attrs[LEFT + ".kernel"], self.commands.attrs[LEFT + ".radius"]), (2, 2.5))
        self.assertIn("linear", self.window.status_label.text())

    def test_the_settings_action_opens_the_dialog(self):
        opened = []
        self.window.make_settings_dialog = lambda: opened.append(1) or self.view.SolverSettingsDialog(self.session, self.window)
        self.action("Solver Settings...").trigger()
        self.assertEqual(opened, [1])
        self.window.settings_dialog.close()
        self.window.settings_dialog.deleteLater()


class Round2(WindowTest):
    """The feedback round: Tools and Help menus, double click, Zero, the capture guidance, the filtering pickers."""

    def asset_session(self, state="matches", writes=True, file=None, answers=()):
        """The window over a session whose rig has an asset: its file is the one given, its save recorded."""
        import bmaya.core.asset.posefiles as posefiles
        found = file or posefiles.SolverFile(LEFT, "shoulderFix_00_L_CON", "poses/shoulderFix_00_L_CON.rigposes.json",
                                             "C:/assets/hero/poses/shoulderFix_00_L_CON.rigposes.json", "default", state,
                                             poses=2 if state != posefiles.NO_FILE else None)
        if not writes:
            found = type(found)(**{**found.__dict__, "state": posefiles.MIRRORED})
        saved = []
        self.prompter = self.prompts.ScriptedPrompter(answers)
        self.session = self.posesolvers.PoseSolverSession(self.commands, asset_file=lambda node: found,
                                                          save_to_asset=lambda node: saved.append(node) or found.path)
        self.window = self.view.PoseSolversWindow(self.session, prompter=self.prompter)
        self.addCleanup(self.window.deleteLater)
        return saved

    def test_the_selected_solvers_pose_file_is_shown_and_red_when_it_is_stale(self):
        self.asset_session("matches")
        self.assertIn("poses/shoulderFix_00_L_CON.rigposes.json (saved, 2 poses)", self.window.file_label.text())
        self.assertFalse(self.window.file_label.property("error"))
        self.asset_session("stale")
        self.assertTrue(self.window.file_label.property("error"))
        self.assertIn("file is stale", self.window.file_label.text())

    def test_a_rig_with_no_asset_shows_no_pose_file_and_its_asset_items_are_off(self):
        self.assertTrue(self.window.file_label.isHidden())
        self.assertFalse(self.window.save_asset_action.isEnabled())
        self.assertFalse(self.window.load_asset_action.isEnabled())

    def test_save_poses_to_asset_asks_before_replacing_and_saves_with_no_dialog(self):
        saved = self.asset_session("differs", answers=[False, True])
        self.session.add_pose("a")
        self.window.save_asset_action.trigger()
        self.assertEqual(saved, [], "declined")
        self.window.save_asset_action.trigger()
        self.assertEqual(saved, [LEFT])
        self.assertEqual(self.prompter.asked[-1].kind, "confirm")
        self.assertIn("Saved C:/assets/hero/poses/shoulderFix_00_L_CON.rigposes.json", self.window.status_label.text())

    def test_a_first_save_asks_nothing(self):
        import bmaya.core.asset.posefiles as posefiles
        saved = self.asset_session(posefiles.NO_FILE)
        self.session.add_pose("a")
        self.window.reload()
        self.window.save_asset_action.trigger()
        self.assertEqual(saved, [LEFT])
        self.assertEqual(self.prompter.asked, [])

    def test_a_mirror_copy_cannot_be_saved_and_says_whose_file_it_uses(self):
        self.asset_session("matches", writes=False)
        self.session.add_pose("a")
        self.window.reload()
        self.assertFalse(self.window.save_asset_action.isEnabled())
        with self.assertRaises(self.posesolvers.PoseSolverError):
            self.session.save_to_asset()

    def test_load_poses_from_asset_loads_the_file_and_warns_about_an_unsaved_scene(self):
        self.asset_session("differs", answers=[False, True])
        self.window.load_asset_action.trigger()
        self.assertEqual(self.commands.called("loadRigSolverPoses"), [], "declined")
        self.window.load_asset_action.trigger()
        self.assertEqual(self.commands.called("loadRigSolverPoses")[0][1]["file"], "C:/assets/hero/poses/shoulderFix_00_L_CON.rigposes.json")

    def test_a_file_that_is_not_there_cannot_be_loaded(self):
        import bmaya.core.asset.posefiles as posefiles
        self.asset_session(posefiles.NO_FILE)
        self.assertFalse(self.window.load_asset_action.isEnabled())
        with self.assertRaises(self.posesolvers.PoseSolverError):
            self.session.load_from_asset()

    def test_copy_template_entry_names_the_pose_file_once_there_is_one(self):
        import json
        self.asset_session("matches")
        self.session.created = self.posesolvers.CreatedSolver(LEFT, {"name": "shoulderFix_00_L_CON", "drivers": [{"source": "a_00_L_MOD.start"}],
                                                                    "targets": ["b_00_L_MOD.start"]})
        entry = json.loads(self.session.created_text())
        self.assertEqual(entry["poseFile"], "poses/shoulderFix_00_L_CON.rigposes.json")
        self.assertEqual(list(entry)[-1], "poseFile")
        import bmaya.core.asset.posefiles as posefiles
        self.asset_session(posefiles.NO_FILE)
        self.session.created = self.posesolvers.CreatedSolver(LEFT, {"name": "shoulderFix_00_L_CON"})
        self.assertNotIn("poseFile", json.loads(self.session.created_text()), "no file yet: the entry is as made")

    def test_the_menu_bar_has_tools_and_help(self):
        titles = [action.text() for action in self.window.menu_bar.actions()]
        self.assertEqual(titles, ["Tools", "Help"])
        tools = [action.text() for action in self.window.tools_menu.actions() if not action.isSeparator()]
        self.assertEqual(tools, ["Select Target Controls", "Edit Solver Drivers and Targets...", "Delete Solver...", "Save Poses to Asset", "Load Poses from Asset", "Save Poses As...", "Load Poses From...", "Mirror All Poses to Twin", "Copy Poses to Solver...", "Solver Settings...",
                                "Copy Template Entry", "Create Solvers from File...", "Check Solver", "Print Solver", "Print Remap"])
        helps = self.window.help_menu.actions()
        self.assertEqual(helps[0].text(), "Pose Solvers editor")
        self.assertTrue(helps[0].isEnabled())   # docs/pose-solvers.md is in this repo

    def test_double_clicking_a_pose_goes_to_it(self):
        self.add_captured("a")
        self.commands.attrs["hero:armFk_00_L_CTRL.rotateZ"] = 0
        self.window.pose_tree.itemDoubleClicked.emit(self.window.pose_tree.topLevelItem(0), 0)
        self.assertEqual(self.commands.attrs["hero:armFk_00_L_CTRL.rotateZ"], 90)
        self.assertEqual(self.prompter.asked if hasattr(self.prompter, "asked") else [], [])   # not a rename prompt

    def test_f2_renames(self):
        self.add_captured("a")
        self.select_pose("a")
        self.answers("b")
        self.window.rename_shortcut.activated.emit()
        self.assertEqual(self.pose_names(), ["b"])

    def test_zero_calls_the_session_and_reports(self):
        zeroed = []
        self.session._zero_rig = lambda namespace: zeroed.append(namespace) or 7
        self.session.active_namespace = lambda: "hero"
        self.window.reload()
        self.assertTrue(self.window.zero_button.isEnabled())
        self.window.zero_button.click()
        self.assertEqual(zeroed, ["hero"])
        self.assertIn("Zeroed 7", self.window.status_label.text())

    def test_zero_without_a_rig_is_off(self):
        self.assertFalse(self.window.zero_button.isEnabled() and self.session.create_namespace() is None)

    def test_the_capture_button_and_hint_follow_the_pose(self):
        self.assertEqual(self.window.capture_button.text(), "Capture")
        self.session.add_pose("slot")
        self.select_pose("slot")
        self.assertEqual(self.window.capture_button.text(), "Capture location")
        self.assertIn("Pose the rig", self.window.capture_hint.text())
        self.assertIn("target's control", self.window.capture_hint.text())   # no ghost needed, so no "turn Ghosts on"
        self.assertNotIn("Ghosts", self.window.capture_hint.text())
        self.session.capture("slot")
        self.select_pose("slot")
        self.assertEqual(self.window.capture_button.text(), "Capture again")
        self.assertIn("Go to Pose", self.window.capture_hint.text())

    def test_capture_reads_the_control_with_no_ghost_shown(self):
        self.session.add_pose("slot")
        self.select_pose("slot")
        self.window.capture_button.click()
        self.assertTrue(self.commands.called("setRigPose")[-1][1]["fromControls"])
        self.assertEqual(self.commands.ghosts, [])
        self.assertIn("Captured slot", self.window.status_label.text())

    def test_a_refused_capture_tells_the_user_how_to_fix_it(self):
        self.session.add_pose("slot")
        self.select_pose("slot")
        self.commands.fail_with = "'x_00_L_MOD.start': both its control and its ghost are moved. Put one of them back first."
        self.window.capture_button.click()
        self.assertIn("Put one back", self.window.status_label.text())
        self.assertTrue(self.window.status_label.property("error"))
        self.commands.fail_with = "moved on hero:x_00_L_CTRL.translateY, which is locked, keyed or driven, so it cannot go back to rest"
        self.window.capture_button.click()
        self.assertIn("Unkey or unlock", self.window.status_label.text())

    def test_select_target_controls_is_in_the_tools_menu(self):
        action = next(a for a in self.window.tools_menu.actions() if a.text() == "Select Target Controls")
        self.assertTrue(action.isEnabled())
        action.trigger()
        self.assertEqual(self.commands.selection, ["hero:deltoid_00_L_CTRL"])
        self.assertIn("Selected 1 target control", self.window.status_label.text())

    def test_print_solver_reports_to_the_status_line(self):
        self.add_captured("a")
        self.window.print_solver_action.trigger()
        self.assertIn("shoulderFix_00_L_CON: mode matrix", self.window.status_label.text())
        self.assertIn("a=1.000", self.window.status_label.text())

    def test_print_remap_picks_the_only_remap_and_errors_with_none(self):
        self.window.print_remap_action.trigger()
        self.assertIn("no remap", self.window.status_label.text())
        self.commands.remaps["hero:lidRemap_00_M_CON"] = [{"name": "blink"}]
        self.window.print_remap_action.trigger()
        self.assertIn('lidRemap_00_M_CON: [{"name": "blink"}]', self.window.status_label.text())

    def test_create_from_file_makes_the_solvers_and_says_so(self):
        import tempfile
        self.session.active_namespace = lambda: "hero"
        entry = {"name": "newFix_00_L_CON", "drivers": [{"source": "armFk_00_L_MOD.start"}], "targets": ["x_00_L_MOD.start"]}
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "t.json")
            with open(path, "w") as handle:
                json.dump({"poseSolvers": [entry]}, handle)
            self.answers(path)
            self.window.create_file_action.trigger()
        self.assertEqual(self.session.solver.node, "hero:newFix_00_L_CON")
        self.assertEqual(self.commands.called("createRigPoseSolvers")[-1][1]["templateFile"], path.replace("\\", "/"))
        self.assertIn("newFix_00_L_CON", self.window.status_label.text())

    def test_the_new_solver_dialog_uses_filtering_combos(self):
        self.session.active_namespace = lambda: "hero"
        self.session.rig_choices = lambda namespace: self.posesolvers.RigChoices(("armFk_00_L_MOD.start", "spine_00_M_MOD.spine_00_M"), (), ())
        dialog = self.window.make_new_solver_dialog()
        self.addCleanup(dialog.deleteLater)
        for combo in (dialog.source_combo, dialog.space_combo, dialog.target_combo):
            self.assertTrue(hasattr(combo, "matching_items"))
        dialog.source_combo.lineEdit().setText("spine")
        dialog.source_combo.lineEdit().textEdited.emit("spine")
        self.assertEqual(dialog.source_combo.matching_items(), ["spine_00_M_MOD.spine_00_M"])   # a control, not only sockets


if __name__ == "__main__":
    unittest.main()
