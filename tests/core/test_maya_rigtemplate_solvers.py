"""Pose solvers in the Rig Template Editor: the edit functions, what the graph says about one, and the sidebar form with the Add menu,
offscreen in mayapy. The look is checked by hand in a GUI Maya.

Run with tests/core/run.bat, or: mayapy -m unittest discover -s tests/core -p "test_maya_rigtemplate_solvers.py"
"""

import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_maya_rigtemplate_editor_view as base
from test_maya_rigtemplate_editor_view import setUpModule  # noqa: F401  (unittest runs it)

from bmaya.core.rigtemplate import edit, graph as rig_graph

try:
    from PySide6 import QtWidgets
except ImportError:
    QtWidgets = None


def solver(template, name="pose_00_M_CON"):
    return next(entry for entry in template["poseSolvers"] if entry["name"] == name)


def complete(template, name="pose_00_M_CON"):
    edit.set_solver_targets(template, name, ["neck_00_M_MOD.start"])
    edit.set_solver_drivers(template, name, [{"source": "arm_00_L_MOD.end"}])


class SolverEditTest(unittest.TestCase):
    def template(self):
        return copy.deepcopy(base.TEMPLATE)

    def test_a_new_solver_has_no_targets_and_no_drivers(self):
        template = self.template()
        name = edit.add_solver(template)
        self.assertEqual(solver(template, name), {"name": "pose_00_M_CON", "targets": [], "drivers": []})
        self.assertNotEqual(edit.add_solver(template), name)

    def test_targets_drop_blanks_and_repeats_and_need_a_plug(self):
        template = self.template()
        name = edit.add_solver(template)
        edit.set_solver_targets(template, name, ["neck_00_M_MOD.start", "", " neck_00_M_MOD.start ", "arm_00_L_MOD.start"])
        self.assertEqual(solver(template, name)["targets"], ["neck_00_M_MOD.start", "arm_00_L_MOD.start"])
        with self.assertRaises(edit.EditError):
            edit.set_solver_targets(template, name, ["neck_00_M_MOD"])
        self.assertEqual(solver(template, name)["targets"], ["neck_00_M_MOD.start", "arm_00_L_MOD.start"])

    def test_drivers_keep_only_what_the_user_set(self):
        template = self.template()
        name = edit.add_solver(template)
        edit.set_solver_drivers(template, name, [{"source": "arm_00_L_MOD.end", "weight": 2, "space": "spine_00_M_MOD.end"},
                                                 {"source": "neck_00_M_MOD.end", "weight": None, "space": ""}, {"source": "", "weight": 1}, "root_00_M_MOD.end"])
        self.assertEqual(solver(template, name)["drivers"], [
            {"source": "arm_00_L_MOD.end", "weight": 2.0, "space": "spine_00_M_MOD.end"}, {"source": "neck_00_M_MOD.end"}, {"source": "root_00_M_MOD.end"}])

    def test_settings_go_through_the_generic_field_edit_and_the_default_leaves_the_key_out(self):
        template = self.template()
        name = edit.add_solver(template)
        edit.set_entry_field(template, "poseSolvers", name, "kernel", "linear")
        edit.set_entry_field(template, "poseSolvers", name, "radius", 0.75)
        self.assertEqual((solver(template, name)["kernel"], solver(template, name)["radius"]), ("linear", 0.75))
        edit.set_entry_field(template, "poseSolvers", name, "kernel", None)
        self.assertNotIn("kernel", solver(template, name))

    def test_removing_a_driver_s_module_leaves_the_solver_and_marks_it(self):
        template = self.template()
        name = edit.add_solver(template)
        complete(template, name)
        before = copy.deepcopy(solver(template, name))
        edit.remove_module(template, "arm_00_L_MOD")
        self.assertEqual(solver(template, name), before)   # the solver is not touched
        graph = rig_graph.build_graph(template)
        self.assertIn(name, graph.nodes)
        self.assertTrue(any(problem.node_id == name and "names no module" in problem.message for problem in graph.problems))

    def test_a_solver_whose_target_is_gone_sits_on_the_layout(self):
        template = self.template()
        name = edit.add_solver(template)
        complete(template, name)
        edit.set_solver_targets(template, name, ["arm_00_L_MOD.start"])
        edit.remove_module(template, "arm_00_L_MOD")
        graph = rig_graph.build_graph(template)
        self.assertIn(name, [pill.id for pill in graph.pills_for(rig_graph.LAYOUT_ID)])
        self.assertTrue(any(problem.node_id == name and "names no module" in problem.message for problem in graph.problems))

    def test_a_solver_is_renamed(self):
        template = self.template()
        name = edit.add_solver(template)
        edit.rename_entry(template, "poseSolvers", name, "shoulderFix_00_L_CON")
        self.assertEqual(template["poseSolvers"][0]["name"], "shoulderFix_00_L_CON")
        with self.assertRaises(edit.EditError):
            edit.rename_entry(template, "poseSolvers", "shoulderFix_00_L_CON", "shoulderSpace_00_L_CON")


class SolverGraphTest(unittest.TestCase):
    def build(self, finish=True, **changes):
        template = copy.deepcopy(base.TEMPLATE)
        name = edit.add_solver(template)
        if finish:
            complete(template, name)
        solver(template, name).update(changes)
        return rig_graph.build_graph(template), name, template

    def test_a_new_solver_sits_on_the_layout_and_says_what_it_lacks(self):
        graph, name, _template = self.build(finish=False)
        self.assertEqual([pill.id for pill in graph.pills_for(rig_graph.LAYOUT_ID)], [name])
        self.assertIn("It has no target.", graph.nodes[name].errors)
        self.assertIn("It has no drivers.", graph.nodes[name].errors)

    def test_a_finished_solver_sits_on_its_target_and_its_source_is_an_edge(self):
        graph, name, _template = self.build()
        self.assertEqual(graph.nodes[name].errors, [])
        self.assertEqual([pill.id for pill in graph.pills_for("neck_00_M_MOD")], [name])
        edges = [edge for edge in graph.edges if edge.target == name]
        self.assertEqual([(edge.source, edge.source_port) for edge in edges], [("arm_00_L_MOD", "end")])

    def test_the_reading_of_a_driver_uses_source_and_keeps_its_space(self):
        template = copy.deepcopy(base.TEMPLATE)
        template["poseSolvers"] = [{"name": "p_00_M_CON", "targets": ["neck_00_M_MOD.start"],
                                    "drivers": [{"source": "arm_00_L_MOD.end", "weight": 2, "space": "spine_00_M_MOD.end"}]}]
        driver = rig_graph.build_graph(template).nodes["p_00_M_CON"].drivers[0]
        self.assertEqual((driver.ref, driver.weight, driver.space), ("arm_00_L_MOD.end", 2, "spine_00_M_MOD.end"))

    def test_float_drivers_are_control_channels_and_draw_no_edge(self):
        graph, name, _template = self.build(finish=False, mode="float", targets=["neck_00_M_MOD.start"],
                                            drivers=[{"source": "a_00_M_CTRL.rotateX"}])
        self.assertEqual(graph.nodes[name].errors, [])
        self.assertEqual([edge for edge in graph.edges if edge.target == name], [])
        graph, name, _template = self.build(finish=False, mode="float", targets=["neck_00_M_MOD.start"], drivers=[{"source": "a_00_M_CTRL"}])
        self.assertTrue(any("control.channel" in error for error in graph.nodes[name].errors))

    def test_settings_are_checked(self):
        graph, name, _template = self.build(mode="spin", kernel="cubic", metric="far", radius=-1, translationScale=0)
        errors = " ".join(graph.nodes[name].errors)
        for word in ("mode must be", "kernel must be", "metric must be", "radius must be", "translationScale must be"):
            self.assertIn(word, errors)

    def test_a_module_cannot_drive_its_own_plug_and_a_plug_has_one_solver(self):
        graph, name, template = self.build(drivers=[{"source": "neck_00_M_MOD.end"}])
        self.assertTrue(any("own child plug" in error for error in graph.nodes[name].errors))
        second = edit.add_solver(template)
        complete(template, second)
        graph = rig_graph.build_graph(template)
        self.assertTrue(any("one solver at most" in error for error in graph.nodes[second].errors))


@unittest.skipIf(QtWidgets is None, "PySide6 is not installed")
class SolverFormTest(unittest.TestCase):
    setUp = base.EditorTest.setUp
    discard = base.EditorTest.discard
    write = base.EditorTest.write
    shown_edges = base.EditorTest.shown_edges

    def pose(self):
        return solver(self.window.template)

    def test_add_solver_selects_it_and_the_menu_entry_is_enabled(self):
        add = next(a for a in self.window.menu_bar.actions() if a.text() == "Add").menu()
        menu = next(a for a in add.actions() if a.text() == "Solvers").menu()
        self.assertTrue(menu.actions()[0].isEnabled())
        self.window.add_solver()
        self.assertEqual(self.window.inspector.shown_id, "pose_00_M_CON")
        self.assertTrue(self.scene.pill_for["pose_00_M_CON"].isSelected())
        self.window.undo_stack.undo()
        self.assertNotIn("poseSolvers", self.window.template)

    def test_targets_and_drivers_are_written_from_the_form(self):
        from bmaya.maya_ui import templatefields
        self.window.add_solver()
        inspector = self.window.inspector
        targets = inspector.widget().findChildren(templatefields.RefList)[0]
        targets.add_button.click()
        row = targets.findChildren(templatefields.RefField)[0]
        row.set_value("neck_00_M_MOD.start")
        row.combo.committed.emit("neck_00_M_MOD.start")
        self.assertEqual(self.pose()["targets"], ["neck_00_M_MOD.start"])
        self.assertEqual([pill.node.id for pill in self.scene.nodes["neck_00_M_MOD"].pill_items], ["pose_00_M_CON"])
        drivers = inspector.widget().findChildren(templatefields.SolverDriverList)[0]
        drivers.add_button.click()
        driver = drivers.findChildren(templatefields.SolverDriverRow)[0]
        driver.source.set_value("arm_00_L_MOD.end")
        driver.source.committed.emit("arm_00_L_MOD.end")
        driver.weight.spin.setValue(2.0)
        self.assertEqual(self.pose()["drivers"], [{"source": "arm_00_L_MOD.end", "weight": 2.0}])

    def test_the_settings_combos_leave_the_default_out_and_float_mode_hides_the_space(self):
        from bmaya.maya_ui import templatefields
        self.window.add_solver()
        inspector = self.window.inspector
        combos = {combo.itemText(0): combo for combo in inspector.widget().findChildren(QtWidgets.QComboBox) if not combo.isEditable()}
        combos["gaussian"].setCurrentText("linear")
        combos["gaussian"].activated.emit(combos["gaussian"].currentIndex())
        self.assertEqual(self.pose()["kernel"], "linear")
        combos["gaussian"].setCurrentText("gaussian")
        combos["gaussian"].activated.emit(combos["gaussian"].currentIndex())
        self.assertNotIn("kernel", self.pose())
        drivers = inspector.widget().findChildren(templatefields.SolverDriverList)[0]
        drivers.add_button.click()
        row = drivers.findChildren(templatefields.SolverDriverRow)[0]
        self.assertFalse(row.space.isHidden())
        combos["matrix"].setCurrentText("float")
        combos["matrix"].activated.emit(combos["matrix"].currentIndex())
        self.assertEqual(self.pose()["mode"], "float")
        self.assertTrue(row.space.isHidden())

    def test_the_radius_shows_auto_until_it_is_set(self):
        from bmaya.maya_ui import templatefields
        self.window.add_solver()
        radius = next(field for field in self.window.inspector.widget().findChildren(templatefields.NumberField) if field.spin.specialValueText() == "auto")
        self.assertIsNone(radius.value())
        radius.spin.setValue(1.5)
        self.assertEqual(self.pose()["radius"], 1.5)
        radius.reset_button.click()
        self.assertNotIn("radius", self.pose())

    def test_a_solver_is_deleted_like_any_pill(self):
        self.window.add_solver()
        self.window.delete_selected()
        self.assertEqual(self.window.template.get("poseSolvers"), [])


if __name__ == "__main__":
    unittest.main()
