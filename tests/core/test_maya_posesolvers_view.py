"""The Pose Solvers window offscreen in mayapy over a fake `cmds` (no plugin, no Maya scene): the lists and their
columns, the weight bars following polls, the buttons' enabled states, each button sending its command, the prompts
answered by a ScriptedPrompter, errors to the status line, the ghosts shown on the button and hidden on close, and the
timer running only while shown. The real commands, the dock and the draw are checked by hand in a GUI Maya.

Run with tests/core/run.bat (the Maya half), or: mayapy -m unittest discover -s tests/core -p "test_maya_*.py"
"""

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
        for button in (window.add_button, window.save_button, window.load_button, window.ghosts_button, window.capture_button):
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

    def test_a_maya_error_goes_to_the_status_line(self):
        self.commands.fail_with = "setRigPose failed"
        self.answers("x")
        self.window.add_button.click()
        self.assertEqual(self.window.status_label.text(), "setRigPose failed")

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
        self.window.save_button.click()
        self.assertEqual(self.commands.called("saveRigSolverPoses"), [((LEFT,), {"file": "C:/assets/hero/poses/x.rigposes.json"})])
        self.assertEqual(self.prompter.asked[0].default, "C:/assets/hero/poses")
        self.assertIn("Saved", self.window.status_label.text())

    def test_load_reports_an_id_mismatch_as_an_error(self):
        self.answers("C:/a/other.rigposes.json")
        self.window.load_button.click()
        self.assertTrue(self.window.status_label.property("error"))
        self.assertIn("idMismatch", self.window.status_label.text())

    def test_load_ok(self):
        self.answers("C:/a/x.rigposes.json")
        self.window.load_button.click()
        self.assertEqual(self.window.status_label.text(), "Loaded.")

    def test_a_cancelled_file_dialog_sends_nothing(self):
        self.answers(None, None)
        self.window.save_button.click()
        self.window.load_button.click()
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


if __name__ == "__main__":
    unittest.main()
